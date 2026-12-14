import { useEffect, useRef, useState } from 'react'
import { AlertTriangle, Clock3, Compass, Lock, Navigation, ShieldAlert, Truck } from 'lucide-react'
import type { Reservation } from '@/api/live'
import { Button } from '@/components/ui/button'
import {
  enqueueBoundedTelemetry,
  isTelemetryStale,
  MAX_TELEMETRY_QUEUE,
  telemetryAgeSeconds,
  type ResponderTelemetryPoint,
} from '@/responderQueue'
import { clock, code, words } from '@/lib/utils'

export function Responder({
  actorId = '00000000-0000-4000-8000-000000000502',
  reservations = [],
  demoMode = true,
  villageName = (id: string) => `Site ${code(id)}`,
}: {
  actorId?: string
  reservations?: Reservation[]
  demoMode?: boolean
  villageName?: (id: string) => string
}) {
  const [availability, setAvailability] = useState<'off_duty' | 'available' | 'on_mission'>('off_duty')
  const [sharing, setSharing] = useState(false)
  const [queue, setQueue] = useState<ResponderTelemetryPoint[]>([])
  const [geoMessage, setGeoMessage] = useState('')
  const [nowMs, setNowMs] = useState(() => Date.now())
  const watchId = useRef<number | null>(null)

  useEffect(() => {
    const t = setInterval(() => setNowMs(Date.now()), 5000)
    return () => {
      clearInterval(t)
      if (watchId.current !== null && 'geolocation' in navigator) {
        navigator.geolocation.clearWatch(watchId.current)
      }
    }
  }, [])

  function stopSharing() {
    if (watchId.current !== null && 'geolocation' in navigator) {
      navigator.geolocation.clearWatch(watchId.current)
      watchId.current = null
    }
    setSharing(false)
    setGeoMessage('Foreground location sharing stopped.')
  }

  function startSharing() {
    if (!('geolocation' in navigator)) {
      setGeoMessage('Geolocation unsupported in this browser.')
      return
    }
    setSharing(true)
    setGeoMessage('Foreground location sharing requested (updates queued locally pending v0.2 backend API)…')
    watchId.current = navigator.geolocation.watchPosition(
      (pos) => {
        try {
          const observed_at = new Date(pos.timestamp || Date.now()).toISOString().replace(/\.\d+Z$/, 'Z')
          setQueue((prev) =>
            enqueueBoundedTelemetry(
              prev,
              actorId,
              {
                latitude: pos.coords.latitude,
                longitude: pos.coords.longitude,
                accuracy_m: pos.coords.accuracy,
                observed_at,
              },
              reservations[0]?.id,
            ),
          )
          setGeoMessage('')
        } catch {
          setGeoMessage('Ignored invalid GPS coordinates from sensor.')
        }
      },
      (err) => {
        setGeoMessage(
          err.code === 1
            ? 'GPS permission declined. Sharing disabled.'
            : 'Location update unavailable; foreground sharing remains paused.',
        )
        setSharing(false)
      },
      { enableHighAccuracy: true, timeout: 8000, maximumAge: 15000 },
    )
  }

  const latest = queue[queue.length - 1]
  const ageSec = latest ? telemetryAgeSeconds(latest.observed_at, nowMs) : null
  const stale = latest ? isTelemetryStale(latest.observed_at, nowMs) : false

  return (
    <div className="stack">
      <p className="notice amber">
        <Lock /> Pre-integration Responder Workspace: Mission acknowledgement, status updates, and
        telemetry transmission remain disabled until Himanshu publishes backend handlers and OpenAPI
        v0.2 is approved. No synthetic missions or fake GPS coordinates are generated.
      </p>

      <div className="two">
        <section className="panel">
          <div className="panel-head">
            <h2>
              <Truck />
              Responder status &amp; assigned missions
            </h2>
            <span className="count">{reservations.length} assigned</span>
          </div>
          <div className="pad stack">
            <label>
              Responder availability (Proposed v0.2)
              <select
                value={availability}
                disabled={demoMode}
                onChange={(e) => setAvailability(e.target.value as typeof availability)}
              >
                <option value="off_duty">Off duty</option>
                <option value="available">Available for dispatch</option>
                <option value="on_mission">On active mission</option>
              </select>
            </label>
            {demoMode && (
              <small className="muted">
                Availability sync disabled in demo mode until authenticated backend token &amp; v0.2 endpoints are active.
              </small>
            )}

            {reservations.length ? (
              reservations.map((res) => (
                <div key={res.id} className="meter-card">
                  <div className="between">
                    <b>
                      RES-{code(res.id)} · {villageName(res.village_id)}
                    </b>
                    <span className="badge teal">{words(res.status)}</span>
                  </div>
                  <small>
                    {res.quantity} × {words(res.sku)} · {res.reason}
                  </small>
                  <div className="flex gap-2 flex-wrap">
                    <Button size="sm" variant="outline" disabled>
                      Acknowledge mission (pending v0.2)
                    </Button>
                    <Button size="sm" variant="outline" disabled>
                      Update progress (pending v0.2)
                    </Button>
                  </div>
                </div>
              ))
            ) : (
              <p className="muted">
                No authorized mission assignments returned by backend. Real reservations arrive via{' '}
                <code>GET /api/v1/inventory/reservations</code>.
              </p>
            )}
          </div>
        </section>

        <section className="panel">
          <div className="panel-head">
            <h2>
              <Compass />
              Consent-based foreground GPS sharing
            </h2>
            <span className="count">
              {queue.length}/{MAX_TELEMETRY_QUEUE} queued
            </span>
          </div>
          <div className="pad stack">
            <p className="notice amber">
              <AlertTriangle /> Foreground browser sharing only. Updates stop automatically when the
              phone locks or browser moves to background.
            </p>
            <div className="flex gap-3 flex-wrap">
              <Button onClick={sharing ? stopSharing : startSharing} variant={sharing ? 'destructive' : 'default'}>
                <Navigation />
                {sharing ? 'Stop sharing location' : 'Start sharing location'}
              </Button>
            </div>
            {geoMessage && (
              <p role="status" className="muted">
                {geoMessage}
              </p>
            )}
            {latest ? (
              <div className="meter-card">
                <div className="between">
                  <b className={stale ? 'amber' : 'teal'}>
                    <Clock3 className="inline mr-1" />
                    {stale ? `Stale location (${Math.floor((ageSec ?? 0) / 60)}m ago)` : 'Fresh foreground fix'}
                  </b>
                  <span>±{Math.round(latest.accuracy_m)} m</span>
                </div>
                <small>
                  {latest.latitude.toFixed(5)}° N, {latest.longitude.toFixed(5)}° E · Captured{' '}
                  {clock(latest.observed_at)} UTC
                </small>
                <small className="muted">
                  Retained in bounded offline queue (capped at {MAX_TELEMETRY_QUEUE} fixes) awaiting approved v0.2 telemetry endpoint.
                </small>
              </div>
            ) : (
              <p className="muted">
                <ShieldAlert className="inline mr-1" /> Sharing inactive. No location coordinates stored or transmitted.
              </p>
            )}
          </div>
        </section>
      </div>
    </div>
  )
}
