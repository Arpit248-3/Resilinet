import { z } from 'zod'
import { Allocations, Delivery, Route, SigningKey, id, timestamp } from './contracts'
import { loopback } from './sync'

export const TriageInput = z.strictObject({
  status: z.enum(['triaged', 'resolved']),
  reason: z.string().min(1).max(500),
})
export type TriageInput = z.infer<typeof TriageInput>

export const Report = z.strictObject({
  id,
  village_id: id,
  text: z.string().min(1).max(4000),
  locale: z.string().min(2).max(35),
  observed_at: timestamp,
  status: z.enum(['received', 'triaged', 'resolved']),
})
export type Report = z.infer<typeof Report>

export const ReservationInput = z.strictObject({
  id,
  responder_id: id.optional(),
  depot_id: id,
  village_id: id,
  sku: z.string().min(1),
  quantity: z.int().positive(),
  reason: z.string().min(1).max(500),
})
export type ReservationInput = z.infer<typeof ReservationInput>

export const Reservation = ReservationInput.extend({
  status: z.enum(['reserved', 'released', 'fulfilled']),
})
export type Reservation = z.infer<typeof Reservation>

export const RouteInput = z.strictObject({
  from_node_id: id,
  to_node_id: id,
})
export type RouteInput = z.infer<typeof RouteInput>

export const GpsSample = z
  .strictObject({
    latitude: z.number().finite().min(-90).max(90),
    longitude: z.number().finite().min(-180).max(180),
    accuracy_m: z.number().finite().positive(),
    observed_at: timestamp,
  })
  .refine((g) => !(g.latitude === 0 && g.longitude === 0 && g.accuracy_m > 100_000), 'Invalid null island fix')
export type GpsSample = z.infer<typeof GpsSample>

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly code: string,
    message: string,
  ) {
    super(message)
  }
}

export function partitionDatabaseName(isDemo: boolean, apiBase: string): string {
  return isDemo ? 'resilinet-flood-demo' : 'resilinet-citizen-' + apiBase.trim().replace(/\/$/, '')
}

export function validateGpsSample(sample: unknown): GpsSample {
  return GpsSample.parse(sample)
}

function buildUrl(apiBase: string, path: string): URL {
  const cleanBase = apiBase.trim().replace(/\/$/, '')
  if (!cleanBase) throw new ApiError(0, 'unconfigured_api', 'Live API base URL is not configured.')
  const url = new URL(`${cleanBase}/api/v1/${path.replace(/^\//, '')}`, location.origin)
  if (!loopback(url.hostname) && url.protocol !== 'https:') {
    throw new ApiError(0, 'insecure_transport', 'HTTPS is required for non-loopback backend hosts.')
  }
  return url
}

async function requestJson(
  apiBase: string,
  method: 'GET' | 'POST' | 'PATCH',
  path: string,
  options: { token?: string; body?: unknown; signal?: AbortSignal } = {},
): Promise<unknown> {
  const url = buildUrl(apiBase, path)
  const response = await fetch(url, {
    method,
    redirect: 'error',
    credentials: 'omit',
    cache: 'no-store',
    signal: options.signal,
    headers: {
      ...(options.body !== undefined ? { 'Content-Type': 'application/json' } : {}),
      ...(options.token ? { Authorization: 'Bearer ' + options.token } : {}),
    },
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
  })
  let payload: unknown = null
  try {
    payload = await response.json()
  } catch {
    if (response.ok) throw new ApiError(response.status, 'invalid_response', 'Expected JSON response body.')
  }
  if (!response.ok) {
    const code =
      typeof payload === 'object' && payload !== null && 'code' in payload && typeof payload.code === 'string'
        ? payload.code
        : `http_${response.status}`
    const msg =
      typeof payload === 'object' && payload !== null && 'message' in payload && typeof payload.message === 'string'
        ? payload.message
        : `API request failed (HTTP ${response.status}).`
    throw new ApiError(response.status, code, msg)
  }
  return payload
}

export async function getReport(apiBase: string, token: string, reportId: string, signal?: AbortSignal) {
  return Report.parse(await requestJson(apiBase, 'GET', `reports/${id.parse(reportId)}`, { token, signal }))
}

export async function triageReport(
  apiBase: string,
  token: string,
  reportId: string,
  input: TriageInput,
  signal?: AbortSignal,
) {
  const valid = TriageInput.parse(input)
  return Report.parse(
    await requestJson(apiBase, 'PATCH', `reports/${id.parse(reportId)}/triage`, { token, body: valid, signal }),
  )
}

export async function recommendAllocations(apiBase: string, token: string, signal?: AbortSignal) {
  return Allocations.parse(await requestJson(apiBase, 'GET', 'allocations/recommendations', { token, signal }))
}

export async function listActiveReservations(apiBase: string, token: string, signal?: AbortSignal) {
  const activeRow = Reservation.extend({ status: z.literal('reserved') })
  return z.array(activeRow).parse(await requestJson(apiBase, 'GET', 'inventory/reservations', { token, signal }))
}

export async function reserveInventory(
  apiBase: string,
  token: string,
  input: ReservationInput,
  signal?: AbortSignal,
) {
  const valid = ReservationInput.parse(input)
  return Reservation.parse(
    await requestJson(apiBase, 'POST', 'inventory/reservations', { token, body: valid, signal }),
  )
}

export async function releaseInventory(
  apiBase: string,
  token: string,
  reservationId: string,
  signal?: AbortSignal,
) {
  return Reservation.parse(
    await requestJson(apiBase, 'POST', `inventory/reservations/${id.parse(reservationId)}/release`, {
      token,
      signal,
    }),
  )
}

export async function calculateRoute(apiBase: string, token: string, input: RouteInput, signal?: AbortSignal) {
  const valid = RouteInput.parse(input)
  return Route.parse(await requestJson(apiBase, 'POST', 'routes/calculate', { token, body: valid, signal }))
}

export async function getDelivery(apiBase: string, token: string, deliveryId: string, signal?: AbortSignal) {
  return Delivery.parse(await requestJson(apiBase, 'GET', `deliveries/${id.parse(deliveryId)}`, { token, signal }))
}

export async function getSigningKey(apiBase: string, keyId: string, signal?: AbortSignal) {
  return SigningKey.parse(await requestJson(apiBase, 'GET', `signing-keys/${id.parse(keyId)}`, { signal }))
}
