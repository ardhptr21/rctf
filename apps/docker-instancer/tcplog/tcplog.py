"""Logging TCP proxy that sits between Traefik and a challenge's TCP port.

Traefik terminates the player's TLS and connects here with a PROXY protocol
header carrying the player's address. Each connection is piped to the
challenge unchanged, and one JSON line describing it is printed to stdout:
who connected, when, for how long, how many bytes went each way and the first
TCPLOG_MAX_BYTES of each direction. Vector ships those lines to rCTF.

Lines are printed while a connection is open (at most every
TCPLOG_FLUSH_SECONDS, when something changed) and once more when it closes;
all lines for a connection share its `id`, and the last one has `open: false`.

Routes with `"mode": "http"` sit between Traefik and an HTTP expose instead.
Their bytes are piped unchanged too, while the requests in them are parsed:
for each request with a body, one `http-request` JSON line gives the method,
path, the player's address (Traefik's X-Real-Ip header) and the first
HTTPLOG_MAX_BODY_BYTES of the body. Traefik's access log already has the rest
of the request, so requests without a body print nothing.

Configured from the environment:
  TCPLOG_ROUTES       JSON list of {"listen": port, "target": "host:port", "host": public hostname,
                      "proxyProtocol": false for routes players reach directly (default true),
                      "mode": "http" for HTTP exposes (default "tcp")}
  TCPLOG_MAX_BYTES    bytes kept per direction, default 16384
  TCPLOG_FLUSH_SECONDS  default 30
  HTTPLOG_MAX_BODY_BYTES  bytes kept of each request body, default 16384
"""

import asyncio
import base64
import contextlib
import ipaddress
import json
import os
import signal
import struct
import sys
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime


PROXY_V2_SIGNATURE = b'\r\n\r\n\x00\r\nQUIT\n'
PROXY_V1_PREFIX = b'PROXY '
PROXY_V1_MAX = 107
PROXY_V1_END = bytes([13, 10])
HEADER_TIMEOUT_SECONDS = 5
CONNECT_TIMEOUT_SECONDS = 5
READ_SIZE = 65536
PROXY_CMD_PROXY = 0x01
PROXY_TCP4 = 0x11
PROXY_TCP6 = 0x21
PROXY_TCP4_LEN = 12
PROXY_TCP6_LEN = 36
IN = 'in'
OUT = 'out'
HTTP = 'http'
# turns of a conversation kept per connection, as rCTF keeps
MAX_CHUNKS = 20_000
# a request head longer than this stops the parsing (the bytes still flow)
MAX_HEAD_BYTES = 65536
MAX_CHUNK_LINE = 1024
HEAD_END = b'\r\n\r\n'
CRLF = b'\r\n'
MAX_METHOD = 16
MAX_PATH = 2048
MAX_CONTENT_TYPE = 200


@dataclass
class Route:
    listen: int
    target_host: str
    target_port: int
    host: str
    # Traefik sends a PROXY header first; plain tcp routes get players directly
    proxy_protocol: bool = True
    # 'http': an HTTP expose; its requests' bodies are logged, not the stream
    mode: str = 'tcp'


@dataclass
class Session:
    host: str
    client_ip: str
    client_port: int | None
    max_bytes: int
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    started: float = field(default_factory=time.time)
    started_mono: float = field(default_factory=time.monotonic)
    bytes_in: int = 0
    bytes_out: int = 0
    kept: dict[str, int] = field(default_factory=lambda: {IN: 0, OUT: 0})
    truncated: bool = False
    error: str | None = None
    # [direction, ms offset, bytes]; consecutive data in one direction is merged
    chunks: list[list] = field(default_factory=list)
    changed: bool = True

    def record(self, direction: str, data: bytes) -> None:
        if direction == IN:
            self.bytes_in += len(data)
        else:
            self.bytes_out += len(data)
        self.changed = True

        room = self.max_bytes - self.kept[direction]
        merges = bool(self.chunks) and self.chunks[-1][0] == direction
        # past MAX_CHUNKS, a long back-and-forth of tiny messages, rCTF keeps
        # no more
        if room <= 0 or (not merges and len(self.chunks) >= MAX_CHUNKS):
            self.truncated = True
            return
        if len(data) > room:
            data = data[:room]
            self.truncated = True
        self.kept[direction] += len(data)

        if merges:
            self.chunks[-1][2] += data
            return
        offset = round((time.monotonic() - self.started_mono) * 1000)
        self.chunks.append([direction, offset, bytearray(data)])

    def to_line(self, *, is_open: bool) -> str:
        return json.dumps(
            {
                'kind': 'tcp-session',
                'id': self.id,
                'host': self.host,
                'clientIp': self.client_ip,
                'clientPort': self.client_port,
                'startedAt': datetime.fromtimestamp(self.started, UTC).isoformat(timespec='milliseconds'),
                'durationMs': round((time.monotonic() - self.started_mono) * 1000),
                'bytesIn': self.bytes_in,
                'bytesOut': self.bytes_out,
                'truncated': self.truncated,
                'open': is_open,
                'error': self.error,
                'transcript': [
                    {'dir': direction, 't': offset, 'data': base64.b64encode(bytes(data)).decode()}
                    for direction, offset, data in self.chunks
                ],
            },
            separators=(',', ':'),
        )


class NotHttpError(ValueError):
    """The connection's bytes stopped looking like HTTP/1.1 requests."""

    def __init__(self) -> None:
        super().__init__('not an HTTP/1.1 request stream')


def parse_head(head: str) -> tuple[str, str, dict[str, str]]:
    """Method, request target and lowercased headers of a request head."""
    request_line, *header_lines = head.split('\r\n')
    parts = request_line.split(' ')
    if len(parts) != 3 or not parts[2].startswith('HTTP/'):  # noqa: PLR2004
        raise NotHttpError
    headers: dict[str, str] = {}
    for line in header_lines:
        name, sep, value = line.partition(':')
        if not sep:
            raise NotHttpError
        headers[name.strip().lower()] = value.strip()
    return parts[0], parts[1], headers


@dataclass
class HttpRequest:
    method: str
    path: str
    client_ip: str
    content_type: str | None
    started: float = field(default_factory=time.time)
    body: bytearray = field(default_factory=bytearray)
    body_bytes: int = 0
    truncated: bool = False


class HttpRecorder:
    """Follows the requests in one HTTP/1.1 connection from Traefik.

    `feed` gets a copy of every byte Traefik sends; the bytes themselves are
    forwarded elsewhere, unchanged. Each request's head is parsed for its
    method, path and body framing (Content-Length or chunked), and the body
    is collected up to `max_body` bytes. Requests with a body are printed as
    `http-request` lines. On anything it can't follow (a huge head, a
    malformed chunk, an upgrade to WebSocket) it stops parsing for the rest
    of the connection.
    """

    def __init__(self, host: str, peer_ip: str, max_body: int) -> None:
        self.host = host
        self.peer_ip = peer_ip
        self.max_body = max_body
        self.buffer = bytearray()
        self.state = 'head'
        self.request: HttpRequest | None = None
        self.remaining = 0
        # after this request the connection stops being HTTP (an upgrade)
        self.last = False

    def feed(self, data: bytes) -> None:
        if self.state == 'done':
            return
        self.buffer += data
        try:
            while self.state != 'done' and self.step():
                pass
        except NotHttpError:
            self.give_up()

    def give_up(self) -> None:
        self.state = 'done'
        self.buffer.clear()

    def close(self) -> None:
        # the connection ended partway through a body: print what arrived
        if self.request is not None and self.state in {'body', 'chunk-size', 'chunk-data', 'chunk-end'}:
            self.request.truncated = True
            self.finish()
        self.give_up()

    def step(self) -> bool:
        """Consumes what it can of the buffer; False when it needs more bytes."""
        handler = {
            'head': self.read_head,
            'body': self.read_body,
            'chunk-size': self.read_chunk_size,
            'chunk-data': self.read_chunk_data,
            'chunk-end': self.read_chunk_end,
            'trailers': self.read_trailers,
        }.get(self.state)
        return handler() if handler else False

    def read_chunk_size(self) -> bool:
        line = self.take_line()
        if line is None:
            return False
        size_text = line.split(b';', 1)[0].strip()
        try:
            size = int(size_text, 16)
        except ValueError:
            raise NotHttpError from None
        if size == 0:
            self.state = 'trailers'
        else:
            self.remaining = size
            self.state = 'chunk-data'
        return True

    def read_chunk_data(self) -> bool:
        if not self.read_body_bytes():
            return False
        if self.remaining == 0:
            self.state = 'chunk-end'
        return True

    def read_chunk_end(self) -> bool:
        line = self.take_line()
        if line is None:
            return False
        if line:
            raise NotHttpError
        self.state = 'chunk-size'
        return True

    def read_trailers(self) -> bool:
        line = self.take_line()
        if line is None:
            return False
        if not line:
            self.finish()
        return True

    def take_line(self) -> bytes | None:
        end = self.buffer.find(CRLF)
        if end < 0:
            if len(self.buffer) > MAX_CHUNK_LINE:
                raise NotHttpError
            return None
        line = bytes(self.buffer[:end])
        del self.buffer[: end + 2]
        return line

    def read_head(self) -> bool:
        # blank lines between requests are allowed (RFC 9112, section 2.2)
        while self.buffer.startswith(CRLF):
            del self.buffer[:2]
        end = self.buffer.find(HEAD_END)
        if end < 0:
            if len(self.buffer) > MAX_HEAD_BYTES:
                raise NotHttpError
            return False
        head = bytes(self.buffer[:end]).decode('latin-1')
        del self.buffer[: end + 4]

        method, path, headers = parse_head(head)
        content_type = headers.get('content-type')
        self.request = HttpRequest(
            method=method[:MAX_METHOD],
            path=path[:MAX_PATH],
            client_ip=headers.get('x-real-ip') or self.peer_ip,
            content_type=content_type[:MAX_CONTENT_TYPE] if content_type else None,
        )
        connection = headers.get('connection', '').lower()
        self.last = method == 'CONNECT' or ('upgrade' in headers and 'upgrade' in connection)

        if 'chunked' in headers.get('transfer-encoding', '').lower():
            self.state = 'chunk-size'
            return True
        length = headers.get('content-length', '').strip() or '0'
        if not length.isdigit():
            raise NotHttpError
        self.remaining = int(length)
        if self.remaining == 0:
            self.finish()
        else:
            self.state = 'body'
        return True

    def read_body_bytes(self) -> bool:
        take = min(self.remaining, len(self.buffer))
        if take == 0:
            return False
        request = self.request
        assert request is not None
        data = self.buffer[:take]
        del self.buffer[:take]
        self.remaining -= take
        request.body_bytes += take
        room = self.max_body - len(request.body)
        if room < take:
            request.truncated = True
        if room > 0:
            request.body += data[:room]
        return True

    def read_body(self) -> bool:
        if not self.read_body_bytes():
            return False
        if self.remaining == 0:
            self.finish()
        return True

    def finish(self) -> None:
        request = self.request
        self.request = None
        self.state = 'done' if self.last else 'head'
        if request is None or request.body_bytes == 0:
            return
        emit(
            json.dumps(
                {
                    'kind': 'http-request',
                    'host': self.host,
                    'clientIp': request.client_ip,
                    'at': datetime.fromtimestamp(request.started, UTC).isoformat(timespec='milliseconds'),
                    'method': request.method,
                    'path': request.path,
                    'contentType': request.content_type,
                    'bodyBytes': request.body_bytes,
                    'truncated': request.truncated,
                    'body': base64.b64encode(bytes(request.body)).decode(),
                },
                separators=(',', ':'),
            )
        )


def emit(line: str) -> None:
    sys.stdout.write(line + '\n')
    sys.stdout.flush()


def parse_routes(raw: str) -> list[Route]:
    routes: list[Route] = []
    for item in json.loads(raw):
        target_host, _, target_port = str(item['target']).rpartition(':')
        routes.append(
            Route(
                listen=int(item['listen']),
                target_host=target_host,
                target_port=int(target_port),
                host=str(item['host']),
                proxy_protocol=bool(item.get('proxyProtocol', True)) and item.get('mode') != HTTP,
                mode=HTTP if item.get('mode') == HTTP else 'tcp',
            )
        )
    if not routes:
        msg = 'TCPLOG_ROUTES is empty'
        raise ValueError(msg)
    return routes


def parse_proxy_v2(header: bytes, body: bytes) -> tuple[str, int] | None:
    """Source address from a PROXY v2 header; None for LOCAL or unknown families."""
    command = header[12] & 0x0F
    family = header[13]
    if command != PROXY_CMD_PROXY:  # LOCAL: health checks and the like
        return None
    if family == PROXY_TCP4 and len(body) >= PROXY_TCP4_LEN:  # TCP over IPv4
        src = ipaddress.IPv4Address(body[0:4])
        (port,) = struct.unpack('!H', body[8:10])
        return str(src), port
    if family == PROXY_TCP6 and len(body) >= PROXY_TCP6_LEN:  # TCP over IPv6
        src = ipaddress.IPv6Address(body[0:16])
        (port,) = struct.unpack('!H', body[32:34])
        return str(src.ipv4_mapped or src), port
    return None


def parse_proxy_v1(line: bytes) -> tuple[str, int] | None:
    parts = line.decode('ascii', 'replace').strip().split(' ')
    if len(parts) != 6 or parts[1] not in {'TCP4', 'TCP6'}:  # noqa: PLR2004
        return None
    try:
        return str(ipaddress.ip_address(parts[2])), int(parts[4])
    except ValueError:
        return None


async def read_proxy_header(reader: asyncio.StreamReader) -> tuple[tuple[str, int] | None, bytes]:
    """The player's address from Traefik's PROXY header, and any bytes read past it.

    Bytes that turn out not to be a header are returned, to be forwarded as
    data, so a missing header never corrupts the stream.
    """
    try:
        start = await asyncio.wait_for(reader.readexactly(12), HEADER_TIMEOUT_SECONDS)
    except TimeoutError:
        # nothing consumed: the reader keeps what arrived
        return None, b''
    except asyncio.IncompleteReadError as err:
        return None, err.partial

    if start == PROXY_V2_SIGNATURE:
        rest = await reader.readexactly(4)
        (length,) = struct.unpack('!H', rest[2:4])
        body = await reader.readexactly(length)
        return parse_proxy_v2(start + rest, body), b''

    if start.startswith(PROXY_V1_PREFIX):
        line = start
        while not line.endswith(PROXY_V1_END) and len(line) < PROXY_V1_MAX:
            line += await reader.readexactly(1)
        return parse_proxy_v1(line), b''

    return None, start


async def pipe(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    session: Session,
    direction: str,
) -> None:
    try:
        while data := await reader.read(READ_SIZE):
            session.record(direction, data)
            writer.write(data)
            await writer.drain()
    except (ConnectionError, OSError):
        pass
    finally:
        with contextlib.suppress(OSError, RuntimeError):
            if writer.can_write_eof():
                writer.write_eof()


async def pipe_http(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    recorder: HttpRecorder | None,
) -> None:
    try:
        while data := await reader.read(READ_SIZE):
            writer.write(data)
            if recorder is not None:
                recorder.feed(data)
            await writer.drain()
    except (ConnectionError, OSError):
        pass
    finally:
        if recorder is not None:
            recorder.close()
        with contextlib.suppress(OSError, RuntimeError):
            if writer.can_write_eof():
                writer.write_eof()


class Proxy:
    def __init__(self, max_bytes: int, flush_seconds: float, max_body_bytes: int = 16384) -> None:
        self.max_bytes = max_bytes
        self.flush_seconds = flush_seconds
        self.max_body_bytes = max_body_bytes
        self.open: dict[str, Session] = {}

    async def handle_http(self, route: Route, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """Pipes one connection from Traefik to an HTTP expose, logging request bodies."""
        peer = writer.get_extra_info('peername') or ('', None)
        recorder = HttpRecorder(route.host, str(peer[0]), self.max_body_bytes)
        upstream_writer: asyncio.StreamWriter | None = None
        try:
            upstream_reader, upstream_writer = await asyncio.wait_for(
                asyncio.open_connection(route.target_host, route.target_port), CONNECT_TIMEOUT_SECONDS
            )
            await asyncio.gather(
                pipe_http(reader, upstream_writer, recorder),
                pipe_http(upstream_reader, writer, None),
            )
        except (TimeoutError, OSError):
            # Traefik answers the player with a 502, as without the proxy
            pass
        finally:
            for w in (writer, upstream_writer):
                if w is not None:
                    with contextlib.suppress(OSError, RuntimeError):
                        w.close()

    async def handle(self, route: Route, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if route.mode == HTTP:
            await self.handle_http(route, reader, writer)
            return
        peer = writer.get_extra_info('peername') or ('', None)
        source: tuple[str, int] | None = None
        leftover = b''
        if route.proxy_protocol:
            try:
                source, leftover = await read_proxy_header(reader)
            except (asyncio.IncompleteReadError, ConnectionError, OSError):
                writer.close()
                return
        client_ip, client_port = source or (peer[0], peer[1])
        session = Session(host=route.host, client_ip=client_ip, client_port=client_port, max_bytes=self.max_bytes)
        self.open[session.id] = session

        upstream_writer: asyncio.StreamWriter | None = None
        try:
            upstream_reader, upstream_writer = await asyncio.wait_for(
                asyncio.open_connection(route.target_host, route.target_port), CONNECT_TIMEOUT_SECONDS
            )
            if leftover:
                session.record(IN, leftover)
                upstream_writer.write(leftover)
            await asyncio.gather(
                pipe(reader, upstream_writer, session, IN),
                pipe(upstream_reader, writer, session, OUT),
            )
        except (TimeoutError, OSError) as err:
            session.error = f'could not reach the challenge: {err.__class__.__name__}'
        finally:
            for w in (writer, upstream_writer):
                if w is not None:
                    with contextlib.suppress(OSError, RuntimeError):
                        w.close()
            self.open.pop(session.id, None)
            emit(session.to_line(is_open=False))

    async def flush_open(self) -> None:
        while True:
            await asyncio.sleep(self.flush_seconds)
            self.flush_changed()

    def flush_changed(self) -> None:
        for session in list(self.open.values()):
            if session.changed:
                session.changed = False
                emit(session.to_line(is_open=True))

    def flush_all_open(self) -> None:
        # the instance is stopping: record what the open connections did so far
        for session in list(self.open.values()):
            session.error = session.error or 'instance stopped'
            emit(session.to_line(is_open=False))
        self.open.clear()


async def main() -> None:
    routes = parse_routes(os.environ['TCPLOG_ROUTES'])
    proxy = Proxy(
        max_bytes=int(os.environ.get('TCPLOG_MAX_BYTES', '16384')),
        flush_seconds=float(os.environ.get('TCPLOG_FLUSH_SECONDS', '30')),
        max_body_bytes=int(os.environ.get('HTTPLOG_MAX_BODY_BYTES', '16384')),
    )

    servers = []
    for route in routes:

        async def handler(r: asyncio.StreamReader, w: asyncio.StreamWriter, route: Route = route) -> None:
            await proxy.handle(route, r, w)

        servers.append(await asyncio.start_server(handler, '0.0.0.0', route.listen))

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)

    flusher = asyncio.create_task(proxy.flush_open())
    await stop.wait()
    flusher.cancel()
    proxy.flush_all_open()
    for server in servers:
        server.close()


if __name__ == '__main__':
    asyncio.run(main())
