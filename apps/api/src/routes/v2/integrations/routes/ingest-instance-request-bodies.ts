import { IngestInstanceRequestBodiesRouteV2 } from '@rctf/types'
import { ingestInstanceRequestBodies } from '../../../../services/instance-request-bodies'
import integrationsGroup from '../group'

integrationsGroup.route(
  IngestInstanceRequestBodiesRouteV2,
  async ({ ctx, res, body }) =>
    res.goodInstanceRequestBodiesIngest(
      await ingestInstanceRequestBodies(ctx.var.db, body.entries)
    )
)
