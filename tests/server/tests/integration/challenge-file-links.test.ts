import { challengeDownloads, challenges, createDatabase } from '@rctf/db'
import { config } from '@rctf/config'
import { GoodChallenges, GoodChallengesV2 } from '@rctf/types'
import { afterAll, beforeAll, describe, expect, test } from 'bun:test'
import { and, eq } from 'drizzle-orm'
import type { Hono } from 'hono'
import { uploadProvider } from '../../../../apps/api/src/providers/instances/uploads'
import { getApp, request } from '../../app'
import {
  expectResponse,
  generateAuthToken,
  generateChallenge,
  generateRealTestUser,
} from '../../util'

const getDb = () => createDatabase(config.database.sql).db

let app: Hono<any>
const cleanups: (() => Promise<void>)[] = []

beforeAll(async () => {
  app = await getApp()
})

afterAll(async () => {
  for (const cleanup of cleanups) await cleanup()
})

// a challenge with an attachment stored by rCTF and one stored elsewhere
const challengeWithFiles = async () => {
  const generated = await generateChallenge()
  cleanups.push(generated.cleanup)
  const content = `secret ${crypto.randomUUID()}`
  const stored = await uploadProvider.uploadAttachment(
    Buffer.from(content),
    'chall.txt'
  )
  const external = `https://files.example/${crypto.randomUUID()}/big.tar.gz`
  const { flag: _flag, id, ...data } = generated.challenge
  await getDb()
    .update(challenges)
    .set({
      data: {
        ...data,
        files: [
          { name: 'chall.txt', url: stored },
          { name: 'big.tar.gz', url: external },
        ],
      },
    })
    .where(eq(challenges.id, id))
  return { id, stored, external, content }
}

const listFiles = async (token?: string) => {
  const body = await expectResponse(
    await request(app, '/api/v2/challs', {
      method: 'GET',
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    }),
    GoodChallengesV2
  )
  return body.data
}

const downloadsOf = (teamId: string, challengeId: string) =>
  getDb()
    .select({ url: challengeDownloads.fileUrl })
    .from(challengeDownloads)
    .where(
      and(
        eq(challengeDownloads.teamId, teamId),
        eq(challengeDownloads.challengeId, challengeId)
      )
    )

const fetchLink = (url: string, method = 'GET') =>
  request(app, url, { method, redirect: 'manual' })

describe('per-team attachment links', () => {
  test('a team gets its own links, which record its downloads', async () => {
    const chall = await challengeWithFiles()
    const team = (await generateRealTestUser()).user.id
    const token = await generateAuthToken(team)

    // anonymous visitors see the stored URLs
    const anonymous = (await listFiles()).find((c: any) => c.id === chall.id)
    expect(anonymous.files.map((f: any) => f.url)).toEqual([
      chall.stored,
      chall.external,
    ])

    const mine = (await listFiles(token)).find((c: any) => c.id === chall.id)
    const [local, remote] = mine.files.map((f: any) => f.url)
    expect(local).toStartWith(`/api/v2/challs/${chall.id}/files/0/${team}.`)
    expect(local).toEndWith('/chall.txt')
    expect(remote).toEndWith('/big.tar.gz')
    expect(await downloadsOf(team, chall.id)).toEqual([])

    // like `curl -O`, no auth and no redirect following: the stored file
    // comes back directly
    const res = await fetchLink(local)
    expect(res.status).toBe(200)
    expect(await res.text()).toBe(chall.content)
    expect(res.headers.get('content-disposition')).toBe('attachment')

    // a file stored elsewhere is redirected to
    const redirected = await fetchLink(remote)
    expect(redirected.status).toBe(302)
    expect(redirected.headers.get('location')).toBe(chall.external)

    expect((await downloadsOf(team, chall.id)).map(r => r.url).sort()).toEqual(
      [chall.external, chall.stored].sort()
    )
  })

  test('a HEAD request serves headers but records nothing', async () => {
    const chall = await challengeWithFiles()
    const team = (await generateRealTestUser()).user.id
    const mine = (await listFiles(await generateAuthToken(team))).find(
      (c: any) => c.id === chall.id
    )
    const res = await fetchLink(mine.files[0].url, 'HEAD')
    expect(res.status).toBe(200)
    expect(await downloadsOf(team, chall.id)).toEqual([])
  })

  test('a tampered link is refused', async () => {
    const chall = await challengeWithFiles()
    const [team, other] = [
      (await generateRealTestUser()).user.id,
      (await generateRealTestUser()).user.id,
    ]
    const mine = (await listFiles(await generateAuthToken(team))).find(
      (c: any) => c.id === chall.id
    )
    const link: string = mine.files[0].url
    // another team's ID with this team's signature
    const forged = link.replace(`/${team}.`, `/${other}.`)
    expect((await fetchLink(forged)).status).toBe(404)
    // the signature of one file doesn't open another
    expect(
      (await fetchLink(link.replace('/files/0/', '/files/1/'))).status
    ).toBe(404)
    expect(await downloadsOf(other, chall.id)).toEqual([])
    expect(await downloadsOf(team, chall.id)).toEqual([])
  })

  test('the v1 challenge list gives the same links', async () => {
    const chall = await challengeWithFiles()
    const team = (await generateRealTestUser()).user.id
    const body = await expectResponse(
      await request(app, '/api/v1/challs', {
        method: 'GET',
        headers: { Authorization: `Bearer ${await generateAuthToken(team)}` },
      }),
      GoodChallenges
    )
    const mine = body.data.find((c: any) => c.id === chall.id)
    expect(mine.files[0].url).toStartWith(
      `/api/v2/challs/${chall.id}/files/0/${team}.`
    )
  })

  test('the record route also accepts a team link', async () => {
    const chall = await challengeWithFiles()
    const team = (await generateRealTestUser()).user.id
    const token = await generateAuthToken(team)
    const mine = (await listFiles(token)).find((c: any) => c.id === chall.id)
    const res = await request(app, `/api/v2/challs/${chall.id}/downloads`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify({ url: mine.files[1].url }),
    })
    expect(res.status).toBe(200)
    expect((await downloadsOf(team, chall.id)).map(r => r.url)).toEqual([
      chall.external,
    ])
  })
})
