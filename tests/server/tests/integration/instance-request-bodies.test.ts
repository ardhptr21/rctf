import { config } from '@rctf/config'
import {
  createDatabase,
  instanceHistory,
  instanceRequestBodies,
} from '@rctf/db'
import {
  BadPerms,
  BadToken,
  BadUnknownInstance,
  ExposeKind,
  GoodAdminInstanceRequestBody,
  GoodAdminInstanceRequests,
  GoodInstanceRequestBodiesIngest,
  InstanceStatus,
  Permissions,
} from '@rctf/types'
import {
  afterAll,
  beforeAll,
  beforeEach,
  describe,
  expect,
  test,
} from 'bun:test'
import { eq } from 'drizzle-orm'
import type { Hono } from 'hono'
import { recordInstanceStart } from '../../../../apps/api/src/services/instance-history'
import { ingestInstanceRequestBodies } from '../../../../apps/api/src/services/instance-request-bodies'
import { ingestInstanceRequests } from '../../../../apps/api/src/services/instance-requests'
import { getApp, request } from '../../app'
import {
  clearDatabase,
  expectResponse,
  generateAuthToken,
  generateChallenge,
  generateRealTestUser,
} from '../../util'

const getDb = () => createDatabase(config.database.sql).db
const TOKEN = 'request-logs-token-123'
const HOUR = 60 * 60 * 1000
const originalSetting = config.instanceRequestLogs

let app: Hono<any>

beforeAll(async () => {
  app = await getApp()
  config.instanceRequestLogs = { token: TOKEN, maxRequestsPerInstance: 2000 }
})

afterAll(() => {
  config.instanceRequestLogs = originalSetting
})

beforeEach(async () => {
  await clearDatabase()
})

const startInstance = async (host: string) => {
  const team = await generateRealTestUser()
  const { challenge } = await generateChallenge()
  await recordInstanceStart(
    getDb(),
    { playerId: null, ip: '198.51.100.7', log: { error: () => {} } as any },
    { teamId: team.user.id, challengeId: challenge.id },
    {
      kind: 'instancerInstanceDetails',
      status: InstanceStatus.RUNNING,
      timeLeftMilliseconds: HOUR,
      endpoints: [{ kind: ExposeKind.HTTPS, host, port: 443 }],
    }
  )
  const [entry] = await getDb()
    .select()
    .from(instanceHistory)
    .where(eq(instanceHistory.teamId, team.user.id))
  return entry!.id
}

const accessLog = (
  host: string,
  at: number,
  overrides: Record<string, unknown> = {}
): Record<string, unknown> => ({
  StartUTC: new Date(at).toISOString(),
  ClientHost: '203.0.113.42',
  RequestHost: host,
  RequestMethod: 'POST',
  RequestPath: '/login',
  DownstreamStatus: 200,
  DownstreamContentSize: 512,
  Duration: 12_500_000,
  RouterName: 'ti-1-web-0@docker',
  ...overrides,
})

// a record printed by the instancer's logging proxy
const bodyRecord = (
  host: string,
  at: number,
  body: string,
  overrides: Record<string, unknown> = {}
): Record<string, unknown> => ({
  kind: 'http-request',
  host,
  clientIp: '203.0.113.42',
  at: new Date(at).toISOString(),
  method: 'POST',
  path: '/login',
  contentType: 'application/x-www-form-urlencoded',
  bodyBytes: body.length,
  truncated: false,
  body: btoa(body),
  ...overrides,
})

const ingest = (entries: unknown[], token: string | null = TOKEN) =>
  request(app, '/api/v2/integrations/instance-request-bodies', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify({ entries }),
  })

const adminGet = (path: string, token: string) =>
  request(app, path, {
    method: 'GET',
    headers: { Authorization: `Bearer ${token}` },
  })

const adminToken = async () =>
  generateAuthToken(
    (
      await generateRealTestUser(
        Permissions.usersWrite | Permissions.challsRead
      )
    ).user.id
  )

const listRequests = async (instanceId: string, token: string) =>
  (
    await expectResponse(
      await adminGet(
        `/api/v2/admin/instances/${instanceId}/requests?limit=50&offset=0`,
        token
      ),
      GoodAdminInstanceRequests
    )
  ).data.requests

const getBody = async (instanceId: string, requestId: string, token: string) =>
  (
    await expectResponse(
      await adminGet(
        `/api/v2/admin/instances/${instanceId}/requests/${requestId}/body`,
        token
      ),
      GoodAdminInstanceRequestBody
    )
  ).data

describe('request body ingest', () => {
  test('refuses a missing or wrong token', async () => {
    await expectResponse(await ingest([], null), BadToken)
    await expectResponse(await ingest([], 'not-the-token-123'), BadToken)
  })

  test('stores bodies on the instance they reached', async () => {
    const instanceId = await startInstance('web-1.inst.example.com')
    const now = Date.now()

    const result = await expectResponse(
      await ingest([
        bodyRecord('web-1.inst.example.com', now, 'user=a&pass=b'),
        bodyRecord('unknown.inst.example.com', now, 'x'),
        // not base64
        bodyRecord('web-1.inst.example.com', now, 'x', { body: '%%%' }),
        { kind: 'tcp-session', id: 'abc' },
      ]),
      GoodInstanceRequestBodiesIngest
    )
    expect(result.data).toEqual({ stored: 1, unmatched: 1, invalid: 2 })
    const rows = await getDb()
      .select()
      .from(instanceRequestBodies)
      .where(eq(instanceRequestBodies.instanceId, instanceId))
    expect(rows).toMatchObject([
      { method: 'POST', path: '/login', bodyBytes: 13 },
    ])
  })

  test('keeps only the newest bodies', async () => {
    const instanceId = await startInstance('web-2.inst.example.com')
    const now = Date.now()
    await ingestInstanceRequestBodies(
      getDb(),
      Array.from({ length: 4 }, (_, i) =>
        bodyRecord('web-2.inst.example.com', now - (4 - i) * 1000, `n=${i}`)
      ),
      2
    )
    const rows = await getDb()
      .select({ body: instanceRequestBodies.body })
      .from(instanceRequestBodies)
      .where(eq(instanceRequestBodies.instanceId, instanceId))
    expect(rows.map(row => atob(row.body)).sort()).toEqual(['n=2', 'n=3'])
  })
})

describe('request bodies in the admin requests list', () => {
  test('each request shows the body sent with it', async () => {
    const host = 'web-3.inst.example.com'
    const instanceId = await startInstance(host)
    const now = Date.now()
    await ingestInstanceRequests(getDb(), [
      // two logins from different players at the same moment
      accessLog(host, now),
      accessLog(host, now, { ClientHost: '192.0.2.10' }),
      // a request with no body
      accessLog(host, now + 1000, { RequestMethod: 'GET', RequestPath: '/' }),
      // the same player again a minute later
      accessLog(host, now + 60_000),
    ])
    // bodies arrive separately, a moment after Traefik saw each request
    await ingestInstanceRequestBodies(getDb(), [
      bodyRecord(host, now + 40, 'user=alice'),
      bodyRecord(host, now + 30, 'user=bob', { clientIp: '192.0.2.10' }),
      bodyRecord(host, now + 60_020, 'user=alice&again=1'),
    ])

    const token = await adminToken()
    const requests = await listRequests(instanceId, token)
    const byKey = Object.fromEntries(
      requests.map((row: any) => [
        `${new Date(row.at).toISOString()} ${row.clientIp}`,
        row,
      ])
    )
    const at = (ms: number) => new Date(ms).toISOString()
    expect(byKey[`${at(now)} 203.0.113.42`].bodyBytes).toBe(10)
    expect(byKey[`${at(now)} 192.0.2.10`].bodyBytes).toBe(8)
    expect(byKey[`${at(now + 1000)} 203.0.113.42`].bodyBytes).toBeNull()
    expect(byKey[`${at(now + 60_000)} 203.0.113.42`].bodyBytes).toBe(18)

    const alice = await getBody(
      instanceId,
      byKey[`${at(now)} 203.0.113.42`].id,
      token
    )
    expect(alice).toMatchObject({
      contentType: 'application/x-www-form-urlencoded',
      bytes: 10,
      truncated: false,
    })
    expect(atob(alice!.data)).toBe('user=alice')
    expect(
      await getBody(
        instanceId,
        byKey[`${at(now + 1000)} 203.0.113.42`].id,
        token
      )
    ).toBeNull()
  })

  test('a body from another instance or out of range is not shown', async () => {
    const host = 'web-4.inst.example.com'
    const instanceId = await startInstance(host)
    const now = Date.now()
    await ingestInstanceRequests(getDb(), [accessLog(host, now)])
    await ingestInstanceRequestBodies(getDb(), [
      // too long after the request
      bodyRecord(host, now + 30_000, 'late'),
    ])
    const token = await adminToken()
    const [row] = await listRequests(instanceId, token)
    expect(row.bodyBytes).toBeNull()
    expect(await getBody(instanceId, row.id, token)).toBeNull()
    await expectResponse(
      await adminGet(
        `/api/v2/admin/instances/someone-else/requests/${row.id}/body`,
        token
      ),
      BadUnknownInstance
    )
  })

  test('the body route requires admin permissions', async () => {
    const instanceId = await startInstance('web-5.inst.example.com')
    const token = await generateAuthToken(
      (await generateRealTestUser(Permissions.challsRead)).user.id
    )
    await expectResponse(
      await adminGet(
        `/api/v2/admin/instances/${instanceId}/requests/1/body`,
        token
      ),
      BadPerms
    )
  })
})
