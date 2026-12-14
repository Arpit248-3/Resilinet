import Dexie, { type Table } from 'dexie'
import { z } from 'zod'
import { disaster, request, scopePath } from './operational'

type Line = { resource_id: string; unit: string; quantity: number }
type Pending = {
  actor: string
  event: {
    schema_version: 1
    event_type: 'delivery'
    event_id: string
    captured_at: string
    assignment_id: string
    expected_version: number
    items: Line[]
  }
  confirmation: { schema_version: 1; request_id: string; expected_assignment_version: number }
  state: 'queued' | 'review' | 'confirmed'
}

const db = new Dexie('resilinet-field-' + disaster)
db.version(1).stores({ observations: 'event.event_id,actor' })
const table: Table<Pending, string> = db.table('observations')

export async function recordDelivery(actor: string, assignment_id: string, version: number, item: Line) {
  const event = {
    schema_version: 1 as const,
    event_type: 'delivery' as const,
    event_id: crypto.randomUUID(),
    captured_at: new Date().toISOString(),
    assignment_id,
    expected_version: version,
    items: [item],
  }
  await table.add({
    actor,
    event,
    state: 'queued',
    confirmation: {
      schema_version: 1,
      request_id: crypto.randomUUID(),
      expected_assignment_version: version,
    },
  })
}

export function localDeliveries(actor: string) {
  return table.where('actor').equals(actor).toArray()
}

// An observation acknowledgment is separate from custody validation. Both requests
// have persistent IDs, including when the reply was lost after commit.
export async function transmit(token: string, actor: string, row: Pending) {
  if (actor !== row.actor || row.state === 'review') throw Error('Review required')
  const batch_id = crypto.randomUUID()
  const res = z
    .object({
      schema_version: z.literal(1),
      batch_id: z.literal(batch_id),
      disaster_id: z.literal(disaster),
      results: z
        .array(
          z.object({
            index: z.literal(0),
            event_id: z.literal(row.event.event_id),
            status: z.string(),
            evidence_status: z.string().nullish(),
          }),
        )
        .length(1),
    })
    .parse(
      await request('/api/sync', token, {
        schema_version: 1,
        disaster_id: disaster,
        batch_id,
        events: [row.event],
      }),
    )
  const ack = res.results[0]
  if (ack.status === 'invalid' || ack.status === 'conflict' || ack.evidence_status === 'needs_review') {
    await table.update(row.event.event_id, { state: 'review' })
    throw Error('Coordinator review required')
  }
  if (!['duplicate', 'accepted'].includes(ack.status)) throw Error('Observation still queued')
  const confirmed = z
    .object({
      event_id: z.literal(row.event.event_id),
      delivery_id: z.uuid(),
      business_status: z.literal('validated'),
    })
    .parse(
      await request(
        scopePath + '/delivery-observations/' + row.event.event_id + '/confirm',
        token,
        row.confirmation,
      ),
    )
  await table.update(row.event.event_id, { state: 'confirmed' })
  return confirmed.delivery_id
}
