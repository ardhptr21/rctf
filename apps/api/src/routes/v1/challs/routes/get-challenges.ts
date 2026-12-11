import { GetChallengesRoute } from '@rctf/types'
import { filesForTeam } from '../../../../services/challenge-downloads'
import { getChallenges } from '../../../../services/challenges'
import challsGroup from '../group'

challsGroup.route(GetChallengesRoute, async ({ res, ctx, user }) => {
  const challenges = await getChallenges(ctx.var.db)

  return res.goodChallenges(
    challenges.map(item => {
      return {
        id: item.id,
        ...item.data,
        // a signed-in team gets links that record its downloads
        files: filesForTeam(user?.id, item.id, item.data.files),
        points: item.score ?? undefined,
        solves: item.solveCount ?? undefined,
        sortWeight: item.data.sortWeight ?? null,
      }
    })
  )
})
