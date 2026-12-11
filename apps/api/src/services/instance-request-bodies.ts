import { config } from '@rctf/config'
import {
  instanceRequestBodies,
  instanceRequests,
  type DatabaseClient,
} from '@rctf/db'
import { and, desc, eq, inArray, sql } from 'drizzle-orm'
import {
  bareHost,
  candidatesFor,
  matchInstance,
  type IngestResult,
} from './instance-requests'

const MAX_HOST = 255
const MAX_IP = 64
const MAX_METHOD = 16
const MAX_PATH = 2048
const MAX_CONTENT_TYPE = 200
// what is kept of each body; the proxy keeps 16 KB by default
const MAX_BODY_BYTES = 64 * 1024
const BASE64_PATTERN = /^[A-Za-z0-9+/]*={0,2}$/
// Traefik logs a request with the time it arrived; the proxy sees it a
// moment later, and a slow upload's head before its body ends
export const BODY_MATCH_BEFORE_MS = 2000
export const BODY_MATCH_AFTER_MS = 5000

export type ParsedRequestBody = {
  at: string
  clientIp: string
  method: string
  host: string
  path: string
  contentType: string | null
  bodyBytes: number
  truncated: boolean
  body: string
}

const text = (value: unknown, max: number): string | null =>
  typeof value === 'string' && value !== '' && value.length <= max
    ? value
    : null

const count = (value: unknown): number | null =>
  typeof value === 'number' && Number.isFinite(value) && value >= 0
    ? Math.trunc(value)
    : null

const decodedLength = (data: string) =>
  (data.length / 4) * 3 - (data.endsWith('==') ? 2 : data.endsWith('=') ? 1 : 0)

// One request body record printed by the instancer's logging proxy, or null
// for anything else.
export const parseRequestBody = (
  entry: Record<string, unknown>
): ParsedRequestBody | null => {
  if (entry.kind !== 'http-request') return null
  const host = text(entry.host, MAX_HOST)
  const clientIp = text(entry.clientIp, MAX_IP)
  const started = text(entry.at, 64)
  const method = text(entry.method, MAX_METHOD)
  const path = typeof entry.path === 'string' ? entry.path : null
  const bodyBytes = count(entry.bodyBytes)
  const body = entry.body
  if (
    !host ||
    !clientIp ||
    !started ||
    !method ||
    !path ||
    bodyBytes === null ||
    typeof entry.truncated !== 'boolean' ||
    typeof body !== 'string' ||
    body.length % 4 !== 0 ||
    !BASE64_PATTERN.test(body)
  ) {
    return null
  }
  const at = Date.parse(started)
  if (Number.isNaN(at)) return null

  // a proxy with a larger limit than rCTF keeps is cut back, base64-aligned
  const cut = decodedLength(body) > MAX_BODY_BYTES
  const contentType = text(entry.contentType, 10_000)
  return {
    at: new Date(at).toISOString(),
    clientIp,
    method,
    host: bareHost(host),
    path: path.slice(0, MAX_PATH),
    contentType: contentType ? contentType.slice(0, MAX_CONTENT_TYPE) : null,
    bodyBytes,
    truncated: entry.truncated || cut,
    body: cut ? body.slice(0, (MAX_BODY_BYTES / 3) * 4) : body,
  }
}

// Stores a batch of request bodies against the instances they reached,
// matched by hostname and time like the requests themselves. Each instance
// keeps as many bodies as requests: its newest `maxRequestsPerInstance`.
export const ingestInstanceRequestBodies = async (
  db: DatabaseClient,
  entries: readonly Record<string, unknown>[],
  maxPerInstance = config.instanceRequestLogs?.maxRequestsPerInstance ?? 2000
): Promise<IngestResult> => {
  const parsed = entries.map(parseRequestBody)
  const valid = parsed.filter(body => body !== null)
  const invalid = parsed.length - valid.length
  if (valid.length === 0) return { stored: 0, unmatched: 0, invalid }

  const candidates = await candidatesFor(db, [
    ...new Set(valid.map(body => body.host)),
  ])
  const rows = valid.flatMap(body => {
    const instance = matchInstance(
      candidates.get(body.host),
      Date.parse(body.at)
    )
    return instance ? [{ ...body, instanceId: instance.id }] : []
  })
  const unmatched = valid.length - rows.length
  if (rows.length === 0) return { stored: 0, unmatched, invalid }

  await db.transaction(async tx => {
    await tx.insert(instanceRequestBodies).values(rows)
    for (const instanceId of new Set(rows.map(row => row.instanceId))) {
      await tx
        .delete(instanceRequestBodies)
        .where(
          inArray(
            instanceRequestBodies.id,
            tx
              .select({ id: instanceRequestBodies.id })
              .from(instanceRequestBodies)
              .where(eq(instanceRequestBodies.instanceId, instanceId))
              .orderBy(
                desc(instanceRequestBodies.at),
                desc(instanceRequestBodies.id)
              )
              .offset(maxPerInstance)
          )
        )
    }
  })

  return { stored: rows.length, unmatched, invalid }
}

// The ID of the body recorded for a request (a row of instance_requests):
// one from the same instance, method and client IP whose time falls in the
// request's window, preferring the same path and then the nearest time.
// Two identical requests at the same moment from one IP can swap bodies.
const matchedBodyId = () => sql`(
  SELECT ${instanceRequestBodies.id}
  FROM ${instanceRequestBodies}
  WHERE ${instanceRequestBodies.instanceId} = ${instanceRequests.instanceId}
    AND ${instanceRequestBodies.method} = ${instanceRequests.method}
    AND ${instanceRequestBodies.clientIp} = ${instanceRequests.clientIp}
    AND ${instanceRequestBodies.at} >= ${instanceRequests.at} - make_interval(secs => ${BODY_MATCH_BEFORE_MS / 1000})
    AND ${instanceRequestBodies.at} <= ${instanceRequests.at} + make_interval(secs => (${instanceRequests.durationMs} + ${BODY_MATCH_AFTER_MS}) / 1000.0)
  ORDER BY (${instanceRequestBodies.path} = ${instanceRequests.path}) DESC,
    abs(extract(epoch FROM ${instanceRequestBodies.at} - ${instanceRequests.at}))
  LIMIT 1
)`

// The size of a request's recorded body, for a select on instance_requests.
export const matchedBodyBytes = () => sql<number | null>`(
  SELECT ${instanceRequestBodies.bodyBytes}::int
  FROM ${instanceRequestBodies}
  WHERE ${instanceRequestBodies.id} = ${matchedBodyId()}
)`

// The body recorded for one of an instance's requests, or null when the
// proxy recorded none (no body, or the proxy isn't in front of the expose).
export const getInstanceRequestBody = async (
  db: DatabaseClient,
  instanceId: string,
  requestId: number
) => {
  const [match] = await db
    .select({ bodyId: sql<string | null>`${matchedBodyId()}::text` })
    .from(instanceRequests)
    .where(
      and(
        eq(instanceRequests.instanceId, instanceId),
        eq(instanceRequests.id, requestId)
      )
    )
  if (!match?.bodyId) return null

  const [row] = await db
    .select({
      contentType: instanceRequestBodies.contentType,
      bytes: instanceRequestBodies.bodyBytes,
      truncated: instanceRequestBodies.truncated,
      data: instanceRequestBodies.body,
    })
    .from(instanceRequestBodies)
    .where(eq(instanceRequestBodies.id, Number(match.bodyId)))
  return row ?? null
}
