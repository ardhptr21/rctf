import { BadEndpoint } from '@rctf/types'
import type { Handler } from 'hono'
import type { ContentfulStatusCode } from 'hono/utils/http-status'
import type { AppEnv } from '../../../lib/app-env'
import { uploadProvider } from '../../../providers/instances/uploads'
import {
  recordChallengeDownload,
  teamFromDownloadKey,
} from '../../../services/challenge-downloads'
import { getChallenge, isChallengePublic } from '../../../services/challenges'

export const DOWNLOAD_FILE_PATH = '/api/v2/challs/:id/files/:index/:key/:name'

// Serves an attachment through a team's signed link (see
// services/challenge-downloads.ts), recording the download first. Files this
// server stores itself are streamed from it, so `curl -O` works without -L;
// files elsewhere (S3, GCS, any URL) are redirected to.
export const downloadFileHandler: Handler<AppEnv> = async c => {
  const notFound = () =>
    c.json(
      { kind: BadEndpoint.kind, message: BadEndpoint.message },
      BadEndpoint.status as ContentfulStatusCode
    )
  const { id, index, key } = c.req.param()
  if (!id || !key || !/^\d{1,4}$/.test(index ?? '')) return notFound()
  const challenge = await getChallenge(c.var.db, id)
  if (!challenge || !isChallengePublic(challenge)) return notFound()
  const fileIndex = Number(index)
  const file = challenge.data.files[fileIndex]
  if (!file) return notFound()
  const teamId = teamFromDownloadKey(key, challenge.id, fileIndex, file.url)
  if (!teamId) return notFound()

  if (c.req.method === 'GET') {
    try {
      await recordChallengeDownload(c.var.db, {
        teamId,
        challengeId: challenge.id,
        url: file.url,
      })
    } catch (error) {
      // a deleted team, say; the download itself still goes ahead
      c.var.logger.error({ err: error, teamId }, 'failed to record download')
    }
  }

  const served = await uploadProvider.serveFile(file.url)
  if (served) {
    if (c.req.method !== 'HEAD') return served
    await served.body?.cancel()
    return new Response(null, { headers: served.headers })
  }
  return c.redirect(file.url, 302)
}
