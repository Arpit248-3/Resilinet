import { validateGpsSample, type GpsSample } from './api/live'

export const MAX_TELEMETRY_QUEUE = 20
export const STALE_RESPONDER_SECONDS = 300

export type ResponderTelemetryPoint = GpsSample & {
  actor_id: string
  reservation_id?: string
  queued_offline: boolean
}

export function telemetryAgeSeconds(observedAtIso: string, nowMs = Date.now()): number {
  const ts = Date.parse(observedAtIso)
  if (!Number.isFinite(ts)) return Infinity
  return Math.max(0, Math.round((nowMs - ts) / 1000))
}

export function isTelemetryStale(observedAtIso: string, nowMs = Date.now()): boolean {
  return telemetryAgeSeconds(observedAtIso, nowMs) > STALE_RESPONDER_SECONDS
}

export function enqueueBoundedTelemetry(
  queue: ResponderTelemetryPoint[],
  actorId: string,
  sample: unknown,
  reservationId?: string,
): ResponderTelemetryPoint[] {
  const valid = validateGpsSample(sample)
  const item: ResponderTelemetryPoint = {
    ...valid,
    actor_id: actorId,
    reservation_id: reservationId,
    queued_offline: true,
  }
  const merged = [...queue, item].sort((a, b) => a.observed_at.localeCompare(b.observed_at))
  return merged.slice(-MAX_TELEMETRY_QUEUE)
}
