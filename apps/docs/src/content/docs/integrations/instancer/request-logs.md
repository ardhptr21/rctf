---
title: Request logs
description: Recording the HTTP requests and TCP connections that reach challenge instances.
order: 3
---

rCTF can record every HTTP request that reaches a team's instance, and show the requests on each instance in [Admin → Instances](/admin/instances/#requests). The requests come from the instancer's Traefik, which already routes all instance traffic:

1. **Traefik** writes a JSON access log line for each HTTP request. Among the headers, only `User-Agent` is kept, so cookies and authorization headers are never logged.
2. **[Vector](https://vector.dev)** reads Traefik's logs and sends them to rCTF in batches, with a shared token.
3. **rCTF** matches each request to the instance it reached, by hostname and time, and stores it.

The Docker instancer can also record the [bodies of HTTP requests](#request-bodies), such as form posts and JSON payloads, and records [TCP connections](#tcp-connections) to `tcp-ssl` endpoints (and to plain `tcp` ones, when [set up](/integrations/instancer/docker/#plain-tcp-endpoints)), with the start of what was sent each way. The Kubernetes instancer records HTTP requests only.

## rCTF

Set a token of at least 16 characters, and use the same token in the Vector setup below:

```yaml
instanceRequestLogs:
  token: a-long-random-secret
  maxRequestsPerInstance: 2000
  maxSessionsPerInstance: 500
  maxCapturedBytes: 65536
```

| Field | Type | Default | Description |
| --- | --- | --- | --- |
| `<red>instanceRequestLogs.token</red>` | `string{:ts}` | | Bearer token Vector sends. Without it, the ingest routes don't exist |
| `<red>instanceRequestLogs.maxRequestsPerInstance</red>` | `number{:ts}` | `2000{:ts}` | Requests kept per instance. Older ones are dropped, but still counted in the instance's total |
| `<red>instanceRequestLogs.maxSessionsPerInstance</red>` | `number{:ts}` | `500{:ts}` | TCP connections kept per instance. Older ones are dropped, but still counted |
| `<red>instanceRequestLogs.maxCapturedBytes</red>` | `number{:ts}` | `65536{:ts}` | Bytes kept of each direction of a TCP connection, and of each HTTP request body, from 1 KB up to 1 MB (`1048576`). See [Keeping more](#keeping-more) |

## Docker instancer

`deploy/docker-instancer` already has everything:

- `conf/traefik.yml` turns on the JSON access log.
- `compose.yml` runs a `vector` service with `conf/vector.yaml`.

Add these to the instancer's `.env`:

```bash
RCTF_URL=https://ctf.example.com
RCTF_INSTANCE_REQUEST_LOGS_TOKEN=a-long-random-secret
```

`RCTF_URL` must be reachable from the instancer host. Vector is on the same `rctf_network` as rCTF, so an internal address works too.

## TCP connections

Traefik keeps no log for TCP routes, so the Docker instancer puts a small logging proxy, **tcplog**, in front of every `tcp-ssl` endpoint:

```
player --TLS--> Traefik :1337 --PROXY header + TCP--> tcplog --TCP--> challenge
```

- **Traefik still handles TLS**, so players connect exactly as before (`ncat --ssl host 1337`), and challenges need no changes.
- **Traefik passes on the player's address** in a PROXY protocol header, so connections show the player's IP rather than Traefik's. The challenge never sees the header.
- **One tcplog container runs per instance**, on that instance's own routing network, so it can only reach that instance. It starts and stops with the instance, has no capabilities and a read-only filesystem, and uses about 20 MB of memory.
- **For each connection, tcplog records** the client IP, when it opened, how long it lasted, the bytes each way, and the **first 16 KB in each direction**. It prints this as one JSON line, which Vector sends to rCTF. A long connection is also reported every 30 seconds while open, and once more when the instance stops.

Build the tcplog image once on the instancer host, and again after updates:

```bash
docker compose --profile build build tcplog
```

Without the image, the instancer logs a warning and routes TCP endpoints directly, as before.

Traefik sends the PROXY header through a TCP `serversTransport` named `tcplog`, defined in `conf/tcplog-transport.yml`. The compose file mounts it into Traefik's dynamic configuration. If you run your own Traefik, add the same file:

```yaml
tcp:
  serversTransports:
    tcplog:
      proxyProtocol:
        version: 2
```

Without that transport, Traefik can't route to the proxies and TCP endpoints stop working. These instancer settings change its behavior:

| Setting | Default | Description |
| --- | --- | --- |
| `TCPLOG_ENABLED` | `true` | `false` routes TCP endpoints directly, without logging |
| `TCPLOG_IMAGE` | `tiny-instancer-tcplog:latest` | The proxy's image |
| `TCPLOG_MAX_BYTES` | `16384` | Bytes of transcript kept per direction. rCTF keeps up to `maxCapturedBytes` |
| `TCPLOG_FLUSH_SECONDS` | `30` | How often an open connection is reported |
| `TCPLOG_MEM_LIMIT` | `32m` | The proxy's memory limit |
| `TCPLOG_SERVERS_TRANSPORT` | `tcplog@file` | The Traefik `serversTransport` that sends the PROXY header. Empty uses Traefik's older per-service setting, which Traefik 3 still accepts but marks deprecated |

The transcript is whatever players send, flags and exploits included. Like the rest of the admin panel, only admins can see it.

## Request bodies

Traefik's access log has no request bodies, so the Docker instancer can put the same tcplog proxy in front of each `http` and `https` endpoint too, in an HTTP mode:

```
player --HTTP(S)--> Traefik --HTTP--> tcplog --HTTP--> challenge
```

- **Traefik still handles TLS and routing**, and the proxy passes every byte on unchanged, both ways. Responses are never read or changed, so WebSockets and streaming keep working.
- **For each request with a body**, the proxy records the method, path, `Content-Type`, the body's size and its **first 16 KB**, with the player's IP from Traefik's `X-Real-Ip` header. Chunked bodies are decoded. It prints this as one JSON line, which Vector sends to rCTF. Requests without a body aren't recorded, since the access log already has them.
- **In Admin → Instances**, a request with a recorded body is tagged `body`. Open it to see the body as text or hex.

rCTF pairs each body with its request when you look: same instance, method and client IP, close in time, preferring the same path. Two identical requests from one IP at the same moment can show each other's body.

It is on by default once the tcplog image is built (see [TCP connections](#tcp-connections)), and uses one tcplog container per instance, shared with the TCP endpoints. These instancer settings change it:

| Setting | Default | Description |
| --- | --- | --- |
| `HTTPLOG_ENABLED` | `true` | `false` routes HTTP endpoints straight to the challenge, without recording bodies |
| `HTTPLOG_MAX_BODY_BYTES` | `16384` | Bytes kept of each body. rCTF keeps up to `maxCapturedBytes` |

Bodies hold whatever players send, passwords and flags included. Like the rest of the admin panel, only admins can see them. Each instance keeps as many bodies as requests, `maxRequestsPerInstance`.

Vector sends the bodies to their own endpoint, so an older `conf/vector.yaml` needs the `http_body` transform and the `rctf_bodies` sink from the current one. Without them the bodies are read and dropped.

## Keeping more

By default the proxy sends the first 16 KB of each direction and each body, and rCTF keeps up to 64 KB. To keep up to 1 MB, raise both sides to the same value. On rCTF:

```yaml
instanceRequestLogs:
  maxCapturedBytes: 1048576
```

On the instancer, in its `.env`:

```bash
TCPLOG_MAX_BYTES=1048576
HTTPLOG_MAX_BODY_BYTES=1048576
TCPLOG_MEM_LIMIT=256m
```

Then restart rCTF and the instancer (`docker compose up -d`). Instances started afterwards use the new limit.

- **Give the proxy more memory.** It holds what it keeps of every open connection, and briefly about three times that while reporting one. With 1 MB a direction, the default 32 MB runs out after a few busy connections. Docker then stops the proxy, and the instance's proxied endpoints stop answering until the instance is restarted.
- **The database grows with it.** At 1 MB a direction, an instance's 500 kept connections can take up to 1 GB, so consider a lower `maxSessionsPerInstance`.
- **Open connections are reported every 30 seconds** with everything kept so far, so long busy connections send the same data again. Raise `TCPLOG_FLUSH_SECONDS` to send less.
- **The admin page loads a transcript only when you open its connection**, so large transcripts don't slow the list.

rCTF's bundled nginx accepts batches of up to 32 MB on the ingest routes. If you put another proxy in front of rCTF, let it accept that much on `/api/v2/integrations/instance-*`.

## Kubernetes instancer

The Terraform module in `deploy/terraform/instancer` turns on Traefik's JSON access log. Given a token, it also installs Vector, one pod per node, to read the Traefik pods' logs. Set the two variables:

```hcl
rctf_url = "https://ctf.example.com"
instance_request_logs_token = "a-long-random-secret"
```

Vector isn't installed while `instance_request_logs_token` is empty.

## Checking it works

Open an HTTP instance from a challenge page, load it in a browser, and wait a few seconds: Vector sends a batch every 5 seconds. The instance's entry in **Admin → Instances** then counts the requests. For a TCP instance, connect with `ncat --ssl <host> 1337`, send something, and disconnect. If nothing shows up:

- Check Vector's logs (`docker logs ti-vector`, or the Vector pods' logs). A `401` from rCTF means the tokens don't match. A `404` means rCTF has no `instanceRequestLogs.token`.
- The ingest response says how many entries were stored, unmatched (a hostname of no recorded instance, such as an admin team's) or invalid.
- For TCP and request bodies, check that the instance has a `-tcplog` container (`docker ps | grep tcplog`). Without one, the image is missing, or `TCPLOG_ENABLED` and `HTTPLOG_ENABLED` are off; the instancer's log says which. If connections show Traefik's IP instead of the player's, the PROXY header isn't arriving. If TCP endpoints don't answer at all, check Traefik's log for a missing `tcplog@file` serversTransport.
