import { z } from 'zod'

export const id = z.guid().lowercase()
export const timestamp = z.iso.datetime().refine((t) => /T\d\d:\d\d:\d\d(\.\d{1,6})?Z$/.test(t))
const ratio = z.number().min(0).max(1)
const count = z.int().nonnegative()
const reasons = z.array(z.string())
const site = {
  id,
  name: z.string(),
  location: z.strictObject({
    latitude: z.number().min(-90).max(90),
    longitude: z.number().min(-180).max(180),
  }),
}
const payload = { village_id: id, text: z.string().min(1).max(4000), locale: z.string().min(2).max(35) }
export const ReportEvent = z.strictObject({
  event_id: id,
  schema_version: z.literal(1),
  kind: z.literal('report.created'),
  observed_at: timestamp,
  payload: z.strictObject(payload),
})
const observation = z.strictObject({
  ...payload,
  id,
  observed_at: timestamp,
  status: z.enum(['received', 'triaged', 'resolved']),
})
export const Snapshot = z
  .strictObject({
    as_of: timestamp,
    reports: z.array(observation),
    villages: z.array(
      z.strictObject({
        ...site,
        population_estimate: count.positive(),
        hazard_severity: ratio,
        connectivity_estimate: ratio,
      }),
    ),
    depots: z.array(z.strictObject(site)),
    shelters: z.array(z.strictObject({ ...site, capacity: count.positive() })),
    inventory: z.array(
      z.strictObject({ depot_id: id, sku: z.string().min(1), on_hand: count, reserved: count }),
    ),
    roads: z.array(
      z.strictObject({
        id,
        source_node_id: id,
        destination_node_id: id,
        hazard_severity: ratio,
        blocked: z.boolean(),
        distance_m: count.positive(),
      }),
    ),
    assessments: z.array(
      z.strictObject({
        village_id: id,
        assessment: z.strictObject({
          as_of: timestamp,
          algorithm_version: z.string(),
          evidence_confidence: ratio,
          evidence_reasons: reasons,
          need_priority: ratio,
          priority_reasons: reasons,
        }),
      }),
    ),
    potential_silent_zones: z.array(z.strictObject({ village_id: id, reasons })),
  })
  .refine((s) => {
    const sites = [...s.villages, ...s.depots, ...s.shelters]
    const unique = (values: string[]) => new Set(values).size === values.length
    return (
      [sites, s.roads, s.reports].every((rows) => unique(rows.map((r) => r.id))) &&
      unique(s.inventory.map((i) => i.depot_id + i.sku)) &&
      [s.assessments, s.potential_silent_zones].every((rows) => unique(rows.map((r) => r.village_id))) &&
      [...s.reports, ...s.assessments, ...s.potential_silent_zones].every((r) =>
        s.villages.some((v) => v.id === r.village_id),
      ) &&
      s.inventory.every((i) => i.reserved <= i.on_hand && s.depots.some((d) => d.id === i.depot_id)) &&
      s.roads.every((r) =>
        [r.source_node_id, r.destination_node_id].every((node) => sites.some((n) => n.id === node)),
      )
    )
  }, 'Inconsistent incident snapshot')

export const Demand = z.strictObject({
  village_id: id,
  sku: z.string().min(1),
  quantity: count.positive(),
})
export const Allocations = z.strictObject({
  as_of: timestamp,
  suggestions: z.array(Demand.extend({ reasons })),
})
export const Route = z.strictObject({
  status: z.enum(['found', 'unreachable']),
  as_of: timestamp,
  road_ids: z.array(id),
  distance_m: count.nullable(),
  reasons,
})
export const Delivery = z.strictObject({
  id,
  issuer_id: id,
  key_id: id,
  reservation_id: id,
  observed_at: timestamp,
  verification_status: z.literal('verified'),
  signature: z.string().regex(/^[A-Za-z0-9_-]{86}$/),
})
export const SigningKey = z.strictObject({
  id,
  issuer_id: id,
  algorithm: z.literal('Ed25519'),
  public_key: z.string().regex(/^[A-Za-z0-9_-]{43}$/),
  revoked_at: timestamp.nullable(),
})
export type Snapshot = z.infer<typeof Snapshot>
export type Site = Snapshot['depots'][number]
export type Report = z.infer<typeof observation>
export type Event = z.infer<typeof ReportEvent>
export type Route = z.infer<typeof Route>
export type Delivery = z.infer<typeof Delivery>
export type SigningKey = z.infer<typeof SigningKey>
