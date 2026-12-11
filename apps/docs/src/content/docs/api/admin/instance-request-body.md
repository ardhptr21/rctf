---
title: "`<route>GET</route>` Instance request body"
description: "`<route>GET /api/v2/admin/instances/:id/requests/:requestId/body</route>`"
order: 43.5
---

:::aside

::::route-example{def="GetAdminInstanceRequestBodyRouteV2"}

```json params
{
  "id": "instance-id",
  "requestId": "981"
}
```

::::

:::

::route-meta{def="GetAdminInstanceRequestBodyRouteV2"}

The body sent with one of an instance's HTTP requests, as the Docker instancer's [logging proxy](/integrations/instancer/request-logs/#request-bodies) recorded it. Requests in the [requests list](/api/admin/instance-requests/) with a `bodyBytes` have one. The data is `null` when no body was recorded: the request had none, or the proxy wasn't in front of the endpoint.

Bodies are paired with requests by instance, method, client IP and time, preferring the same path. Two identical requests from one IP at the same moment can show each other's body.

::request-body{def="GetAdminInstanceRequestBodyRouteV2" source="params" title="Path parameters"}

::response-body{def="GetAdminInstanceRequestBodyRouteV2" response="goodAdminInstanceRequestBody" title="Response fields"}
