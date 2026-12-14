import { z } from 'zod'
import type { Entry } from '../outbox'

// This build talks only to its own origin. Keep the prototype and operational queues separate.
export const disaster = import.meta.env?.VITE_DISASTER_ID
  ? z.uuid().parse(import.meta.env.VITE_DISASTER_ID)
  : ''
export const scopePath = '/api/disasters/' + disaster
export const guest = { actor_id: 'guest', incident_id: disaster, access_token: '', expires: Infinity }
export const exerciseMode = disaster === 'cd5601cb-79ba-4cc4-91c0-7dcaeeee0001'
export const eventSecret = () =>
  Array.from(crypto.getRandomValues(new Uint8Array(32)), (b) => b.toString(16).padStart(2, '0')).join('')

export class RequestError extends Error {
  constructor(
    public status: number,
    code: string,
  ) {
    super(code)
  }
}

export async function request<T>(
  path: string,
  token = '',
  body?: unknown,
  method = body ? 'POST' : 'GET',
  secret?: string,
): Promise<T> {
  const res = await fetch(path, {
    method,
    redirect: 'error',
    cache: 'no-store',
    credentials: 'omit',
    signal: AbortSignal.timeout(path.endsWith('/simulation/runs') ? 30000 : 10000),
    headers: {
      ...(body ? { 'Content-Type': 'application/json' } : {}),
      ...(token ? { Authorization: 'Bearer ' + token } : {}),
      ...(secret ? { 'X-Report-Capability': secret } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
  })
  if (res.status === 204) return undefined as T
  const result = await res.json()
  if (!res.ok) throw new RequestError(res.status, result.error?.code ?? 'request_failed')
  return result
}

const batch = z.object({
  schema_version: z.literal(1),
  batch_id: z.uuid(),
  disaster_id: z.uuid(),
  results: z.array(
    z.object({
      index: z.int(),
      event_id: z.uuid(),
      received_at: z.iso.datetime({ offset: true }).nullable().optional(),
      retry_after_seconds: z.int().nonnegative().nullish(),
      status: z.enum([
        'accepted',
        'duplicate',
        'conflict',
        'invalid',
        'retryable_error',
        'authentication_required',
        'pending_dependency',
      ]),
    }),
  ),
})

export async function sendGuest(rows: Entry[], retry: (attempt: number) => number) {
  const batch_id = crypto.randomUUID()
  const events = rows.map((row) => row.submission)
  const data = batch.parse(
    await request('/api/sync', '', { schema_version: 1, disaster_id: disaster, batch_id, events }),
  )
  if (data.batch_id !== batch_id || data.disaster_id !== disaster || data.results.length !== rows.length)
    throw Error('invalid_response')
  return data.results.map((result, i): Partial<Entry> => {
    const row = rows[i]
    if (result.index !== i || result.event_id !== row.event_id) throw Error('invalid_response')
    switch (result.status) {
      case 'accepted':
      case 'duplicate':
        if (!result.received_at) throw Error('invalid_response')
        return {
          state: 'acknowledged',
          receipt: result.status === 'duplicate' ? 'replayed' : 'committed',
          committed_at: result.received_at,
          error_code: null,
        }
      case 'conflict':
        return { state: 'needs_review', error_code: 'state_conflict' }
      case 'invalid':
        return { state: 'needs_review', error_code: 'validation_error' }
      case 'authentication_required':
        return { state: 'needs_review', error_code: 'forbidden' }
      default:
        return {
          state: 'queued',
          error_code: 'unavailable',
          next_attempt_at: new Date(
            Date.now() + Math.max(retry(row.attempts), 1000 * (result.retry_after_seconds ?? 0)),
          ).toISOString(),
        }
    }
  })
}

export async function guestStatus(entry: Entry) {
  const status = z.object({
    event_id: z.uuid(),
    status: z.enum(['received', 'processing', 'assessed', 'review']),
  })
  const value = status.parse(
    await request(
      scopePath + '/reports/' + entry.event_id + '/status',
      '',
      undefined,
      'GET',
      entry.submission?.capability_token,
    ),
  )
  if (value.event_id !== entry.event_id) throw Error('invalid_response')
  return value.status
}
