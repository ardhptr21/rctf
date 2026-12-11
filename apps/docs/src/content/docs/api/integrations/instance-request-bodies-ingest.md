---
title: "`<route>POST</route>` Ingest instance request bodies"
description: "`<route>POST /api/v2/integrations/instance-request-bodies</route>`"
order: 22
---

:::aside

::::route-example{def="IngestInstanceRequestBodiesRouteV2" extra="BadJson,BadBody"}

```json body
{
  "entries": [
    {
      "kind": "http-request",
      "host": "web-3f9c1a.inst.example.com",
      "clientIp": "203.0.113.42",
      "at": "2026-05-05T10:00:00.123+00:00",
      "method": "POST",
      "path": "/login?next=%2F",
      "contentType": "application/x-www-form-urlencoded",
      "bodyBytes": 19,
      "truncated": false,
      "body": "dXNlcj1hJnBhc3M9aHVudGVyMg=="
    }
  ]
}
```

::::

:::

::route-meta{def="IngestInstanceRequestBodiesRouteV2"}

Receives batches of request bodies from the Docker instancer's logging proxy, sent by Vector. See [Request bodies](/integrations/instancer/request-logs/#request-bodies). It needs `Authorization: Bearer <instanceRequestLogs.token>`, and doesn't exist while no token is configured.

Each body is matched to the instance it reached, by its hostname and time, and stored. The admin requests list then pairs it with its request from Traefik's access log: same instance, method and client IP, close in time, preferring the same path. Records that didn't reach a recorded instance are counted as unmatched, and anything that isn't a valid record as invalid. A body past 64 KB is cut there and marked truncated. Each instance keeps as many bodies as requests, `instanceRequestLogs.maxRequestsPerInstance`.

| Field | Description |
| --- | --- |
| `kind` | Always `http-request` |
| `host` | The `Host` header the player sent |
| `clientIp` | The player's IP address, from Traefik's `X-Real-Ip` header |
| `at` | When the proxy saw the request start, as an ISO 8601 time |
| `method`, `path` | The request line; the path includes the query string |
| `contentType` | The `Content-Type` header, or `null` |
| `bodyBytes` | Size of the whole body |
| `truncated` | Whether `body` holds only the start of it |
| `body` | The kept bytes, base64 |

::request-body{def="IngestInstanceRequestBodiesRouteV2" title="Request body"}

::response-body{def="IngestInstanceRequestBodiesRouteV2" response="goodInstanceRequestBodiesIngest" title="Response fields"}
