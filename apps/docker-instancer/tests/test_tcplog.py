import asyncio
import base64
import contextlib
import json
import socket
import struct

import pytest

from tcplog import tcplog


def proxy_v2_header(ip: str, port: int) -> bytes:
    body = socket.inet_aton(ip) + socket.inet_aton('10.0.0.2') + struct.pack('!HH', port, 1337)
    return tcplog.PROXY_V2_SIGNATURE + bytes([0x21, 0x11]) + struct.pack('!H', len(body)) + body


async def start_echo() -> tuple[asyncio.Server, int]:
    async def echo(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        writer.write(b'hello\n')
        await writer.drain()
        while data := await reader.read(1024):
            writer.write(data.upper())
            await writer.drain()
        writer.close()

    server = await asyncio.start_server(echo, '127.0.0.1', 0)
    return server, server.sockets[0].getsockname()[1]


async def start_proxy(
    target_port: int, max_bytes: int = 16384, *, proxy_protocol: bool = True
) -> tuple[asyncio.Server, int]:
    proxy = tcplog.Proxy(max_bytes=max_bytes, flush_seconds=60)
    route = tcplog.Route(
        listen=0,
        target_host='127.0.0.1',
        target_port=target_port,
        host='chall-abc.example.com',
        proxy_protocol=proxy_protocol,
    )

    async def handler(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        await proxy.handle(route, r, w)

    server = await asyncio.start_server(handler, '127.0.0.1', 0)
    return server, server.sockets[0].getsockname()[1]


@pytest.fixture
def lines(monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    captured: list[dict] = []
    monkeypatch.setattr(tcplog, 'emit', lambda line: captured.append(json.loads(line)))
    return captured


def transcript(entry: dict) -> list[tuple[str, bytes]]:
    return [(chunk['dir'], base64.b64decode(chunk['data'])) for chunk in entry['transcript']]


def kept(entry: dict, direction: str) -> bytes:
    return b''.join(data for d, data in transcript(entry) if d == direction)


async def converse(port: int, prefix: bytes, payload: bytes) -> bytes:
    reader, writer = await asyncio.open_connection('127.0.0.1', port)
    writer.write(prefix)
    assert await reader.readline() == b'hello\n'
    writer.write(payload)
    await writer.drain()
    reply = await reader.readexactly(len(payload))
    writer.close()
    await writer.wait_closed()
    return reply


async def wait_for_lines(lines: list[dict], count: int) -> None:
    for _ in range(200):
        if len(lines) >= count:
            return
        await asyncio.sleep(0.01)


def test_forwards_bytes_and_records_the_player(lines: list[dict]) -> None:
    async def run() -> None:
        echo, echo_port = await start_echo()
        server, port = await start_proxy(echo_port)
        assert await converse(port, proxy_v2_header('203.0.113.7', 40000), b'flag\n') == b'FLAG\n'
        await wait_for_lines(lines, 1)
        server.close()
        echo.close()

    asyncio.run(run())

    assert len(lines) == 1
    entry = lines[0]
    assert entry['kind'] == 'tcp-session'
    assert entry['host'] == 'chall-abc.example.com'
    assert entry['clientIp'] == '203.0.113.7'
    assert entry['clientPort'] == 40000
    assert entry['open'] is False
    assert entry['error'] is None
    assert entry['bytesIn'] == 5
    assert entry['bytesOut'] == 11
    assert entry['truncated'] is False
    assert transcript(entry) == [('out', b'hello\n'), ('in', b'flag\n'), ('out', b'FLAG\n')]


def test_without_a_proxy_header_the_data_is_still_forwarded(lines: list[dict]) -> None:
    async def run() -> None:
        echo, echo_port = await start_echo()
        server, port = await start_proxy(echo_port)
        # 12+ bytes that are not a PROXY header must reach the challenge as data
        reader, writer = await asyncio.open_connection('127.0.0.1', port)
        writer.write(b'not a proxy header\n')
        assert await reader.readline() == b'hello\n'
        assert await reader.readexactly(19) == b'NOT A PROXY HEADER\n'
        writer.close()
        await wait_for_lines(lines, 1)
        server.close()
        echo.close()

    asyncio.run(run())
    assert lines[0]['clientIp'] == '127.0.0.1'
    assert kept(lines[0], 'in') == b'not a proxy header\n'


def test_plain_route_connects_without_waiting_for_a_header(lines: list[dict]) -> None:
    async def run() -> None:
        echo, echo_port = await start_echo()
        server, port = await start_proxy(echo_port, proxy_protocol=False)
        reader, writer = await asyncio.open_connection('127.0.0.1', port)
        # the banner comes before the player sends anything, well inside
        # HEADER_TIMEOUT_SECONDS, which a proxied route would wait out
        assert await asyncio.wait_for(reader.readline(), 1) == b'hello\n'
        # bytes that look like a PROXY header are data on a plain route
        writer.write(proxy_v2_header('203.0.113.7', 4444))
        assert await reader.readexactly(4) == b'\r\n\r\n'
        writer.close()
        await wait_for_lines(lines, 1)
        server.close()
        echo.close()

    asyncio.run(run())
    assert lines[0]['clientIp'] == '127.0.0.1'
    assert kept(lines[0], 'in').startswith(tcplog.PROXY_V2_SIGNATURE)


def test_transcript_is_capped_per_direction(lines: list[dict]) -> None:
    async def run() -> None:
        echo, echo_port = await start_echo()
        server, port = await start_proxy(echo_port, max_bytes=8)
        assert await converse(port, proxy_v2_header('198.51.100.1', 1), b'abcdefghijkl') == b'ABCDEFGHIJKL'
        await wait_for_lines(lines, 1)
        server.close()
        echo.close()

    asyncio.run(run())
    entry = lines[0]
    assert entry['truncated'] is True
    assert entry['bytesIn'] == 12
    assert entry['bytesOut'] == 18
    assert kept(entry, 'in') == b'abcdefgh'
    assert kept(entry, 'out') == b'hello\nAB'


def test_transcript_stops_at_the_chunk_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tcplog, 'MAX_CHUNKS', 3)
    session = tcplog.Session(host='h', client_ip='198.51.100.1', client_port=1, max_bytes=1024)
    for direction in ('in', 'out', 'in', 'out', 'in'):
        session.record(direction, b'x')
    # the third chunk can still grow, but no fourth one starts
    session.record('in', b'y')
    assert session.truncated is True
    assert [chunk[0] for chunk in session.chunks] == ['in', 'out', 'in']
    assert bytes(session.chunks[-1][2]) == b'xxy'
    assert session.kept == {'in': 4, 'out': 1}
    assert session.bytes_in == 4
    assert session.bytes_out == 2


def test_unreachable_challenge_is_logged(lines: list[dict]) -> None:
    async def run() -> None:
        probe = socket.socket()
        probe.bind(('127.0.0.1', 0))
        dead_port = probe.getsockname()[1]
        probe.close()
        server, port = await start_proxy(dead_port)
        reader, writer = await asyncio.open_connection('127.0.0.1', port)
        writer.write(proxy_v2_header('192.0.2.5', 2))
        await writer.drain()
        assert await reader.read() == b''
        writer.close()
        await wait_for_lines(lines, 1)
        server.close()

    asyncio.run(run())
    assert lines[0]['clientIp'] == '192.0.2.5'
    assert lines[0]['error'].startswith('could not reach the challenge')


def test_open_connections_are_flushed_while_open_and_on_stop(lines: list[dict]) -> None:
    session = tcplog.Session(host='h', client_ip='1.2.3.4', client_port=5, max_bytes=100)
    proxy = tcplog.Proxy(max_bytes=100, flush_seconds=60)
    proxy.open[session.id] = session
    session.record('in', b'id\n')

    proxy.flush_changed()
    proxy.flush_changed()  # nothing changed since: no second line
    assert [entry['open'] for entry in lines] == [True]

    proxy.flush_all_open()
    assert [entry['open'] for entry in lines] == [True, False]
    assert lines[1]['error'] == 'instance stopped'
    assert lines[0]['id'] == lines[1]['id']


def test_parse_proxy_v1_and_routes() -> None:
    assert tcplog.parse_proxy_v1(b'PROXY TCP4 203.0.113.9 10.0.0.1 5555 1337\r\n') == ('203.0.113.9', 5555)
    assert tcplog.parse_proxy_v1(b'PROXY UNKNOWN\r\n') is None
    routes = tcplog.parse_routes('[{"listen": 10000, "target": "svc:1337", "host": "a.example.com"}]')
    assert routes == [tcplog.Route(listen=10000, target_host='svc', target_port=1337, host='a.example.com')]
    plain = tcplog.parse_routes(
        '[{"listen": 10000, "target": "svc:1337", "host": "a.example.com", "proxyProtocol": false}]'
    )
    assert plain[0].proxy_protocol is False


def body_of(entry: dict) -> bytes:
    return base64.b64decode(entry['body'])


def test_http_recorder_logs_bodies_of_keep_alive_requests(lines: list[dict]) -> None:
    recorder = tcplog.HttpRecorder('web.example.com', '172.18.0.2', max_body=1024)
    stream = (
        b'GET / HTTP/1.1\r\nHost: web\r\nX-Real-Ip: 203.0.113.7\r\n\r\n'
        b'POST /login?next=/ HTTP/1.1\r\nHost: web\r\nX-Real-Ip: 203.0.113.7\r\n'
        b'Content-Type: application/x-www-form-urlencoded\r\nContent-Length: 19\r\n\r\n'
        b'user=a&pass=hunter2'
        b'POST /api HTTP/1.1\r\nHost: web\r\nTransfer-Encoding: chunked\r\n\r\n'
        b'4\r\n{"a"\r\n3;ext=1\r\n:1}\r\n0\r\nTrailer: x\r\n\r\n'
    )
    # arrives in awkward pieces, as it can over TCP
    for i in range(0, len(stream), 7):
        recorder.feed(stream[i : i + 7])

    assert [(entry['method'], entry['path']) for entry in lines] == [('POST', '/login?next=/'), ('POST', '/api')]
    login, api = lines
    assert login['kind'] == 'http-request'
    assert login['host'] == 'web.example.com'
    assert login['clientIp'] == '203.0.113.7'
    assert login['contentType'] == 'application/x-www-form-urlencoded'
    assert body_of(login) == b'user=a&pass=hunter2'
    assert login['bodyBytes'] == 19
    assert login['truncated'] is False
    # no X-Real-Ip: the connection's peer
    assert api['clientIp'] == '172.18.0.2'
    assert body_of(api) == b'{"a":1}'
    assert api['bodyBytes'] == 7


def test_http_recorder_caps_the_body(lines: list[dict]) -> None:
    recorder = tcplog.HttpRecorder('web', '10.0.0.1', max_body=4)
    recorder.feed(b'PUT /f HTTP/1.1\r\nContent-Length: 10\r\n\r\n0123456789')
    assert body_of(lines[0]) == b'0123'
    assert lines[0]['bodyBytes'] == 10
    assert lines[0]['truncated'] is True


def test_http_recorder_logs_a_body_cut_short(lines: list[dict]) -> None:
    recorder = tcplog.HttpRecorder('web', '10.0.0.1', max_body=1024)
    recorder.feed(b'POST / HTTP/1.1\r\nContent-Length: 10\r\n\r\nabc')
    assert lines == []
    recorder.close()
    assert body_of(lines[0]) == b'abc'
    assert lines[0]['truncated'] is True


def test_http_recorder_stops_at_an_upgrade_or_garbage(lines: list[dict]) -> None:
    upgrade = tcplog.HttpRecorder('web', '10.0.0.1', max_body=1024)
    upgrade.feed(b'GET /ws HTTP/1.1\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n\r\n')
    upgrade.feed(b'POST / HTTP/1.1\r\nContent-Length: 1\r\n\r\nx')
    garbage = tcplog.HttpRecorder('web', '10.0.0.1', max_body=1024)
    garbage.feed(b'\x16\x03\x01 not http\r\n\r\nPOST / HTTP/1.1\r\nContent-Length: 1\r\n\r\nx')
    assert lines == []
    assert upgrade.state == garbage.state == 'done'


async def start_http_echo() -> tuple[asyncio.Server, int]:
    """Answers each request with its body, keeping the connection open."""

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        while head := await reader.readuntil(b'\r\n\r\n'):
            length = 0
            for line in head.split(b'\r\n'):
                if line.lower().startswith(b'content-length:'):
                    length = int(line.split(b':')[1])
            body = await reader.readexactly(length)
            writer.write(b'HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n%s' % (len(body), body))
            await writer.drain()

    async def handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        with contextlib.suppress(asyncio.IncompleteReadError, ConnectionError):
            await serve(reader, writer)
        writer.close()

    server = await asyncio.start_server(handler, '127.0.0.1', 0)
    return server, server.sockets[0].getsockname()[1]


def test_http_route_forwards_unchanged_and_logs_bodies(lines: list[dict]) -> None:
    async def run() -> list[bytes]:
        echo, echo_port = await start_http_echo()
        proxy = tcplog.Proxy(max_bytes=16384, flush_seconds=60, max_body_bytes=1024)
        route = tcplog.parse_routes(
            json.dumps([{'listen': 0, 'target': f'127.0.0.1:{echo_port}', 'host': 'web.example.com', 'mode': 'http'}])
        )[0]

        async def handler(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
            await proxy.handle(route, r, w)

        server = await asyncio.start_server(handler, '127.0.0.1', 0)
        reader, writer = await asyncio.open_connection('127.0.0.1', server.sockets[0].getsockname()[1])
        replies = []
        for body in (b'first', b'second body'):
            writer.write(
                b'POST /echo HTTP/1.1\r\nHost: web\r\nX-Real-Ip: 198.51.100.4\r\nContent-Length: %d\r\n\r\n%s'
                % (len(body), body)
            )
            await writer.drain()
            await reader.readuntil(b'\r\n\r\n')
            replies.append(await reader.readexactly(len(body)))
        writer.close()
        await wait_for_lines(lines, 2)
        server.close()
        echo.close()
        return replies

    assert asyncio.run(run()) == [b'first', b'second body']
    assert [body_of(entry) for entry in lines] == [b'first', b'second body']
    assert {entry['clientIp'] for entry in lines} == {'198.51.100.4'}
    # nothing else is printed for HTTP routes
    assert {entry['kind'] for entry in lines} == {'http-request'}
