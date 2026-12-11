---
title: "`<route>GET</route>` Connection transcript"
description: "`<route>GET /api/v2/admin/instances/:id/sessions/:sessionId/transcript</route>`"
order: 44.5
---

:::aside

::::route-example{def="GetAdminInstanceSessionTranscriptRouteV2"}

```json params
{
  "id": "instance-id",
  "sessionId": "311"
}
```

::::

:::

::route-meta{def="GetAdminInstanceSessionTranscriptRouteV2"}

What one TCP connection sent each way, as the Docker instancer's [logging proxy](/integrations/instancer/request-logs/#tcp-connections) kept it: the start of each direction, up to `instanceRequestLogs.maxCapturedBytes`. Get connection IDs from the [connections list](/api/admin/instance-sessions/). The data is `null` when the connection is no longer kept.

::request-body{def="GetAdminInstanceSessionTranscriptRouteV2" source="params" title="Path parameters"}

::response-body{def="GetAdminInstanceSessionTranscriptRouteV2" response="goodAdminInstanceSessionTranscript" title="Response fields"}
