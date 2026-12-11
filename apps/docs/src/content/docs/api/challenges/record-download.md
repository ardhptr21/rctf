---
title: "`<route>POST</route>` Record a download"
description: "`<route>POST /api/v2/challs/:id/downloads</route>`"
order: 20
---

:::aside

::::route-example{def="RecordChallengeDownloadRouteV2"}

```json params
{
  "id": "challenge-id"
}
```

```json body
{
  "url": "https://files.example/chall.zip"
}
```

::::

:::

::route-meta{def="RecordChallengeDownloadRouteV2"}

Records that a team downloaded an attachment, for [cheat detection](/admin/integrity/). The challenge page no longer needs it: the challenge lists give a signed-in team its own link to each attachment, `<route>GET /api/v2/challs/:id/files/:index/:key/:name</route>`, which records the download on the server and then serves the file, or redirects to it when it's stored elsewhere. This route remains for clients that fetch files from their stored URLs. Only the challenge's attachments, by their stored URL or the team's link, are accepted, and each team's first download of each file is kept.

::request-body{def="RecordChallengeDownloadRouteV2" source="params" title="Path parameters"}

::request-body{def="RecordChallengeDownloadRouteV2" title="Request body"}

#### Response

A successful request returns `<response>200 goodChallengeDownload</response>` with no data.
