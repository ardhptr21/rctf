import { timingSafeEqual } from 'node:crypto'
import { config } from '@rctf/config'
import { challengeDownloads, type DatabaseClient } from '@rctf/db'
import { getChallenge } from './challenges'

export type DownloadResult = 'recorded' | 'unknownChallenge' | 'unknownFile'

// Records a team's first download of one of a challenge's attachments.
// Only URLs listed on the challenge are kept, so the table can't be filled
// with arbitrary links.
export const recordChallengeDownload = async (
  db: DatabaseClient,
  params: { teamId: string; challengeId: string; url: string }
): Promise<DownloadResult> => {
  const challenge = await getChallenge(db, params.challengeId)
  if (!challenge) return 'unknownChallenge'
  // the attachment's own URL, or the team's link to it
  const file = challenge.data.files.find(
    (file, index) =>
      file.url === params.url ||
      teamDownloadUrl(params.teamId, challenge.id, index, file) === params.url
  )
  if (!file) return 'unknownFile'

  await db
    .insert(challengeDownloads)
    .values({
      teamId: params.teamId,
      challengeId: params.challengeId,
      fileUrl: file.url,
    })
    .onConflictDoNothing()
  return 'recorded'
}

// Per-team download links. A signed-in team sees each attachment as
// /api/v2/challs/:id/files/:index/:key/:name, where the key names the team
// and is signed with the server's token key. Whoever opens the link, from the
// browser or with wget or curl, is recorded as that team's download before
// the file is served, so downloads outside the browser count too.

const downloadSigner = (message: string) =>
  new Bun.CryptoHasher('sha256', `rctf-download:${config.tokenKey}`)
    .update(message)
    .digest('base64url')
    .slice(0, 22)

const signedMessage = (
  teamId: string,
  challengeId: string,
  index: number,
  url: string
) => `${teamId}\n${challengeId}\n${index}\n${url}`

export const downloadKey = (
  teamId: string,
  challengeId: string,
  index: number,
  url: string
): string =>
  `${teamId}.${downloadSigner(signedMessage(teamId, challengeId, index, url))}`

// The team a link's key was made for, or null if it wasn't signed by this
// server for this exact file.
export const teamFromDownloadKey = (
  key: string,
  challengeId: string,
  index: number,
  url: string
): string | null => {
  const dot = key.lastIndexOf('.')
  if (dot <= 0) return null
  const teamId = key.slice(0, dot)
  const expected = Buffer.from(
    downloadSigner(signedMessage(teamId, challengeId, index, url))
  )
  const given = Buffer.from(key.slice(dot + 1))
  return given.length === expected.length && timingSafeEqual(given, expected)
    ? teamId
    : null
}

export const teamDownloadUrl = (
  teamId: string,
  challengeId: string,
  index: number,
  file: { name: string; url: string }
): string =>
  `/api/v2/challs/${encodeURIComponent(challengeId)}/files/${index}/${downloadKey(teamId, challengeId, index, file.url)}/${encodeURIComponent(file.name)}`

// A challenge's attachments as one team should see them: each behind a link
// that records the team's download.
export const filesForTeam = <File extends { name: string; url: string }>(
  teamId: string | undefined,
  challengeId: string,
  files: readonly File[]
): File[] =>
  teamId
    ? files.map((file, index) => ({
        ...file,
        url: teamDownloadUrl(teamId, challengeId, index, file),
      }))
    : [...files]
