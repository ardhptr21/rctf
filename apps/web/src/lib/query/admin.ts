import {
  FilterAdminInstancesRouteV2,
  GetAdminInstanceRequestsRouteV2,
  GetAdminInstanceRequestBodyRouteV2,
  GetAdminInstanceRouteV2,
  GetAdminInstanceSessionsRouteV2,
  GetAdminInstanceSessionTranscriptRouteV2,
  FilterAdminSubmissionsRouteV2,
  FilterAdminUsersRouteV2,
  GetAdminBotStatusRouteV2,
  GetAdminChallengeRouteV2,
  GetAdminChallengesRouteV2,
  GetAdminIntegrityCaseRouteV2,
  GetAdminIntegrityCasesRouteV2,
  GetAdminPlayersRouteV2,
  GetAdminSettingsRouteV2,
  GetAdminUserRouteV2,
  GetAdminUserVerificationsRouteV2,
  GetFlagProvidersRouteV2,
  GetInstancerSchemaRouteV2,
  GoodAdminBotStatus,
  GoodAdminChallengesV2,
  GoodAdminChallengeV2,
  GoodAdminExternalAuthClients,
  GoodAdminIntegrityCase,
  GoodAdminInstance,
  GoodAdminInstanceRequestBody,
  GoodAdminInstanceRequests,
  GoodAdminInstanceSessions,
  GoodAdminInstanceSessionTranscript,
  GoodAdminInstances,
  GoodAdminIntegrityCases,
  GoodAdminPlayers,
  GoodAdminSettings,
  GoodAdminSubmissions,
  GoodAdminUsersV2,
  GoodAdminUserV2,
  GoodAdminUserVerificationsV2,
  GoodFlagProviders,
  GoodInstancerSchema,
  ListExternalAuthClientsRouteV2,
} from '@rctf/types'
import {
  createInfiniteQuery,
  createQuery,
  keepPreviousData,
  queryOptions,
  type QueryClient,
} from '@tanstack/svelte-query'
import { apiRequest } from '$lib/api'
import {
  getNextOffset,
  useChallengeSolvesInfinite,
} from '$lib/query/challenges'
import { unwrapData } from '$lib/query/core'
import {
  queryKeys,
  type AdminInstanceRequestsQueryParams,
  type AdminInstanceSessionsQueryParams,
  type AdminInstancesQueryParams,
  type AdminIntegrityCasesQueryParams,
  type AdminPlayersQueryParams,
  type AdminSubmissionsQueryParams,
  type AdminUsersQueryParams,
} from '$lib/query/keys'

export function nextPageOffset(
  lastPage: { offset: number; total: number },
  items: readonly unknown[]
): number | undefined {
  return getNextOffset(lastPage.offset, items.length, lastPage.total)
}

export function dataOrNull<R extends { kind: string }, K extends R['kind']>(
  response: R,
  goodKind: K
): (Extract<R, { kind: K }> extends { data: infer D } ? D : never) | null {
  if (response.kind !== goodKind) return null
  return (
    response as unknown as {
      data: Extract<R, { kind: K }> extends { data: infer D } ? D : never
    }
  ).data
}

export const adminChallengesQueryOptions = queryOptions({
  queryKey: queryKeys.adminChallenges,
  queryFn: async () => {
    const response = await apiRequest(GetAdminChallengesRouteV2)
    return unwrapData(response, GoodAdminChallengesV2)
  },
})

export function useAdminChallenges(enabled: () => boolean = () => true) {
  return createQuery(() => ({
    ...adminChallengesQueryOptions,
    enabled: enabled(),
  }))
}

export function adminChallengeQueryOptions(id: string | null) {
  return queryOptions({
    queryKey: queryKeys.adminChallenge(id ?? ''),
    queryFn: async () => {
      const response = await apiRequest(GetAdminChallengeRouteV2, { id: id! })
      return unwrapData(response, GoodAdminChallengeV2)
    },
    enabled: !!id,
  })
}

export function useAdminChallenge(id: () => string | null) {
  return createQuery(() => adminChallengeQueryOptions(id()))
}

export function useAdminChallengeSolvesInfinite(id: () => string | null) {
  return useChallengeSolvesInfinite(id, () => true)
}

export function adminUserQueryOptions(id: string | null) {
  return queryOptions({
    queryKey: queryKeys.adminUser(id ?? ''),
    queryFn: async () => {
      const response = await apiRequest(GetAdminUserRouteV2, { id: id! })
      return unwrapData(response, GoodAdminUserV2)
    },
    enabled: !!id,
  })
}

export function useAdminUser(
  id: () => string | null,
  enabled: () => boolean = () => true
) {
  return createQuery(() => ({
    ...adminUserQueryOptions(id()),
    enabled: enabled() && !!id(),
  }))
}

export function useAdminUsersInfinite(
  params: () => AdminUsersQueryParams,
  enabled: () => boolean = () => true
) {
  return createInfiniteQuery(() => {
    const query = params()
    return {
      queryKey: queryKeys.adminUsers(query),
      queryFn: async ({ pageParam }) => {
        const response = await apiRequest(FilterAdminUsersRouteV2, {
          ...query,
          offset: pageParam,
        })
        return { ...unwrapData(response, GoodAdminUsersV2), offset: pageParam }
      },
      enabled: enabled(),
      initialPageParam: 0,
      getNextPageParam: lastPage => nextPageOffset(lastPage, lastPage.users),
      placeholderData: keepPreviousData,
    }
  })
}

export function useAdminPlayersInfinite(
  params: () => AdminPlayersQueryParams,
  enabled: () => boolean = () => true
) {
  return createInfiniteQuery(() => {
    const query = params()
    return {
      queryKey: queryKeys.adminPlayers(query),
      queryFn: async ({ pageParam }) => {
        const response = await apiRequest(GetAdminPlayersRouteV2, {
          ...query,
          offset: pageParam,
        })
        return { ...unwrapData(response, GoodAdminPlayers), offset: pageParam }
      },
      enabled: enabled(),
      initialPageParam: 0,
      getNextPageParam: lastPage => nextPageOffset(lastPage, lastPage.players),
      placeholderData: keepPreviousData,
    }
  })
}

export function useAdminInstancesInfinite(
  params: () => AdminInstancesQueryParams,
  enabled: () => boolean = () => true
) {
  return createInfiniteQuery(() => {
    const query = params()
    return {
      queryKey: queryKeys.adminInstances(query),
      queryFn: async ({ pageParam }) => {
        const response = await apiRequest(FilterAdminInstancesRouteV2, {
          ...query,
          offset: pageParam,
        })
        return {
          ...unwrapData(response, GoodAdminInstances),
          offset: pageParam,
        }
      },
      enabled: enabled(),
      initialPageParam: 0,
      getNextPageParam: lastPage =>
        nextPageOffset(lastPage, lastPage.instances),
      placeholderData: keepPreviousData,
    }
  })
}

export function useAdminInstance(id: () => string | null) {
  return createQuery(() => {
    const instanceId = id()
    return {
      queryKey: queryKeys.adminInstance(instanceId ?? ''),
      queryFn: async () =>
        unwrapData(
          await apiRequest(GetAdminInstanceRouteV2, { id: instanceId! }),
          GoodAdminInstance
        ),
      enabled: instanceId !== null,
    }
  })
}

const INSTANCE_REQUESTS_PAGE_SIZE = 100

export function useAdminInstanceRequestsInfinite(
  id: () => string | null,
  params: () => AdminInstanceRequestsQueryParams
) {
  return createInfiniteQuery(() => {
    const instanceId = id()
    const query = params()
    return {
      queryKey: queryKeys.adminInstanceRequests(instanceId ?? '', query),
      queryFn: async ({ pageParam }) => {
        const response = await apiRequest(GetAdminInstanceRequestsRouteV2, {
          id: instanceId!,
          ...query,
          limit: INSTANCE_REQUESTS_PAGE_SIZE,
          offset: pageParam,
        })
        return {
          ...unwrapData(response, GoodAdminInstanceRequests),
          offset: pageParam,
        }
      },
      enabled: instanceId !== null,
      initialPageParam: 0,
      getNextPageParam: lastPage => nextPageOffset(lastPage, lastPage.requests),
      placeholderData: keepPreviousData,
    }
  })
}

// The body the logging proxy recorded for one request, or null.
export function useAdminInstanceRequestBody(
  id: () => string,
  requestId: () => string
) {
  return createQuery(() => ({
    queryKey: queryKeys.adminInstanceRequestBody(id(), requestId()),
    queryFn: async () =>
      unwrapData(
        await apiRequest(GetAdminInstanceRequestBodyRouteV2, {
          id: id(),
          requestId: requestId(),
        }),
        GoodAdminInstanceRequestBody
      ),
    // a recorded body never changes
    staleTime: Number.POSITIVE_INFINITY,
  }))
}

const INSTANCE_SESSIONS_PAGE_SIZE = 50

export function useAdminInstanceSessionsInfinite(
  id: () => string | null,
  params: () => AdminInstanceSessionsQueryParams,
  enabled: () => boolean = () => true
) {
  return createInfiniteQuery(() => {
    const instanceId = id()
    const query = params()
    return {
      queryKey: queryKeys.adminInstanceSessions(instanceId ?? '', query),
      queryFn: async ({ pageParam }) => {
        const response = await apiRequest(GetAdminInstanceSessionsRouteV2, {
          id: instanceId!,
          ...query,
          limit: INSTANCE_SESSIONS_PAGE_SIZE,
          offset: pageParam,
        })
        return {
          ...unwrapData(response, GoodAdminInstanceSessions),
          offset: pageParam,
        }
      },
      enabled: instanceId !== null && enabled(),
      initialPageParam: 0,
      getNextPageParam: lastPage => nextPageOffset(lastPage, lastPage.sessions),
      placeholderData: keepPreviousData,
    }
  })
}

// What one connection sent each way, loaded when its row is opened. A
// transcript can be up to a few MB, so the list leaves it out.
// `version` changes when the list shows the connection has sent more, so a
// refresh of the list loads the longer transcript.
export function useAdminInstanceSessionTranscript(
  id: () => string,
  sessionId: () => string,
  version: () => string
) {
  return createQuery(() => ({
    queryKey: queryKeys.adminInstanceSessionTranscript(
      id(),
      sessionId(),
      version()
    ),
    queryFn: async () =>
      unwrapData(
        await apiRequest(GetAdminInstanceSessionTranscriptRouteV2, {
          id: id(),
          sessionId: sessionId(),
        }),
        GoodAdminInstanceSessionTranscript
      ),
    staleTime: Number.POSITIVE_INFINITY,
    placeholderData: keepPreviousData,
  }))
}

export function useAdminIntegrityCasesInfinite(
  params: () => AdminIntegrityCasesQueryParams,
  enabled: () => boolean = () => true
) {
  return createInfiniteQuery(() => {
    const query = params()
    return {
      queryKey: queryKeys.adminIntegrityCases(query),
      queryFn: async ({ pageParam }) => {
        const response = await apiRequest(GetAdminIntegrityCasesRouteV2, {
          ...query,
          offset: pageParam,
        })
        return {
          ...unwrapData(response, GoodAdminIntegrityCases),
          offset: pageParam,
        }
      },
      enabled: enabled(),
      initialPageParam: 0,
      getNextPageParam: lastPage => nextPageOffset(lastPage, lastPage.cases),
      placeholderData: keepPreviousData,
    }
  })
}

export function useAdminIntegrityCase(id: () => string | null) {
  return createQuery(() => {
    const caseId = id()
    return {
      queryKey: queryKeys.adminIntegrityCase(caseId ?? ''),
      queryFn: async () =>
        unwrapData(
          await apiRequest(GetAdminIntegrityCaseRouteV2, { id: caseId! }),
          GoodAdminIntegrityCase
        ),
      enabled: caseId !== null,
    }
  })
}

// banning from a case also changes the teams lists
export function invalidateAdminIntegrityQueries(
  queryClient: QueryClient
): void {
  queryClient.invalidateQueries({ queryKey: ['admin', 'integrity'] })
  queryClient.invalidateQueries({ queryKey: ['admin', 'users'] })
}

// player changes also change team rosters and member counts
export function invalidateAdminPlayerQueries(queryClient: QueryClient): void {
  queryClient.invalidateQueries({ queryKey: ['admin', 'players'] })
  queryClient.invalidateQueries({ queryKey: ['admin', 'users'] })
  queryClient.invalidateQueries({ queryKey: queryKeys.teamMembers })
  queryClient.invalidateQueries({ queryKey: queryKeys.playerSelf })
}

export function useAdminSubmissionsInfinite(
  params: () => AdminSubmissionsQueryParams,
  enabled: () => boolean = () => true
) {
  return createInfiniteQuery(() => {
    const query = params()
    return {
      queryKey: queryKeys.adminSubmissions(query),
      queryFn: async ({ pageParam }) => {
        const response = await apiRequest(FilterAdminSubmissionsRouteV2, {
          ...query,
          offset: pageParam,
        })
        return {
          ...unwrapData(response, GoodAdminSubmissions),
          offset: pageParam,
        }
      },
      enabled: enabled(),
      initialPageParam: 0,
      getNextPageParam: lastPage =>
        nextPageOffset(lastPage, lastPage.submissions),
      placeholderData: keepPreviousData,
    }
  })
}

export const adminUserVerificationsQueryOptions = queryOptions({
  queryKey: queryKeys.adminUserVerifications,
  queryFn: async () => {
    const response = await apiRequest(GetAdminUserVerificationsRouteV2)
    return unwrapData(response, GoodAdminUserVerificationsV2)
  },
})

export function useAdminUserVerifications(enabled: () => boolean = () => true) {
  return createQuery(() => ({
    ...adminUserVerificationsQueryOptions,
    enabled: enabled(),
  }))
}

export const adminSettingsQueryOptions = queryOptions({
  queryKey: queryKeys.adminSettings,
  queryFn: async () => {
    const response = await apiRequest(GetAdminSettingsRouteV2)
    return unwrapData(response, GoodAdminSettings)
  },
})

export function useAdminSettings(enabled: () => boolean = () => true) {
  return createQuery(() => ({
    ...adminSettingsQueryOptions,
    enabled: enabled(),
  }))
}

export const adminExternalAuthClientsQueryOptions = queryOptions({
  queryKey: queryKeys.adminExternalAuthClients,
  queryFn: async () => {
    const response = await apiRequest(ListExternalAuthClientsRouteV2)
    return unwrapData(response, GoodAdminExternalAuthClients)
  },
})

export function useAdminExternalAuthClients() {
  return createQuery(() => adminExternalAuthClientsQueryOptions)
}

export const instancerSchemaQueryOptions = queryOptions({
  queryKey: queryKeys.instancerSchema,
  queryFn: async () => {
    const response = await apiRequest(GetInstancerSchemaRouteV2)
    return dataOrNull(response, GoodInstancerSchema.kind)
  },
  staleTime: Infinity,
})

export function useInstancerSchema() {
  return createQuery(() => instancerSchemaQueryOptions)
}

export const flagProvidersQueryOptions = queryOptions({
  queryKey: queryKeys.flagProviders,
  queryFn: async () => {
    const response = await apiRequest(GetFlagProvidersRouteV2)
    return unwrapData(response, GoodFlagProviders)
  },
  staleTime: Infinity,
})

export function useFlagProviders() {
  return createQuery(() => flagProvidersQueryOptions)
}

export const adminBotStatusQueryOptions = queryOptions({
  queryKey: queryKeys.adminBotStatus,
  queryFn: async () => {
    const response = await apiRequest(GetAdminBotStatusRouteV2)
    return dataOrNull(response, GoodAdminBotStatus.kind)
  },
  staleTime: Infinity,
})

export function useAdminBotStatus() {
  return createQuery(() => adminBotStatusQueryOptions)
}

export function invalidateAdminTeamQueries(queryClient: QueryClient): void {
  queryClient.invalidateQueries({ queryKey: ['admin', 'users'] })
  queryClient.invalidateQueries({ queryKey: queryKeys.fullLeaderboard })
  queryClient.invalidateQueries({
    queryKey: queryKeys.adminUserVerifications,
  })
}
