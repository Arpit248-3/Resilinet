import { useEffect, useRef, useState } from 'react'
import { Compass, Navigation, Radio, Route, ShieldAlert, Truck } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { localDeliveries, recordDelivery, transmit } from '@/api/fieldDelivery'
import { disaster, exerciseMode, request } from '@/api/operational'
import { ReceiptQrTools } from '@/components/ops/ReceiptQrTools'
import {
  cmd,
  readable,
  short,
  uuid,
  type Board,
  type Graph,
  type Hazard,
  type MissionSummaryView,
  type ResponderPositionItem,
  type ResponderProfileView,
  type Road,
  type Task,
} from '@/types/operations'

type Pending = Awaited<ReturnType<typeof localDeliveries>>

type QueuedTelemetry = {
  event_id: string
  assignment_id: string | null
  latitude: number
  longitude: number
  accuracy_m: number
  observed_at: string
  sharing_seq: number
  client_seq: number
  transport_mode: string
}

const MAX_TELEMETRY_QUEUE = 20

function readTelemetryQueue(key: string): QueuedTelemetry[] {
  try {
    const raw = localStorage.getItem(key)
    if (!raw) return []
    const parsed = JSON.parse(raw)
    return Array.isArray(parsed) ? parsed.slice(-MAX_TELEMETRY_QUEUE) : []
  } catch {
    return []
  }
}

function saveTelemetryQueue(key: string, items: QueuedTelemetry[]) {
  try {
    localStorage.setItem(key, JSON.stringify(items.slice(-MAX_TELEMETRY_QUEUE)))
  } catch {
    /* Storage quota errors do not halt active mission custody controls. */
  }
}

function positionBadgeTone(status: string): 'teal' | 'amber' | 'muted' {
  if (status === 'fresh') return 'teal'
  if (status === 'stale') return 'amber'
  return 'muted'
}

export function MissionWorkspace({
  coordinator,
  actor,
  token,
  data,
  tasks,
  missions = [],
  myProfile,
  onProfileChange,
  responderPositions = [],
  task,
  route,
  graph,
  hazards,
  pending,
  amount,
  setAmount,
  fromNodeId,
  setFromNodeId,
  toNodeId,
  setToNodeId,
  travelMode,
  setTravelMode,
  disabled,
  busy,
  online,
  onRun,
  requestApi,
  onRefresh,
  onLoadTask,
  onCalculate,
  onBlock,
  setPending,
  onNotify,
}: {
  coordinator: boolean
  actor: string
  token: string
  data?: Board
  tasks: { assignment_id: string }[]
  missions?: MissionSummaryView[]
  myProfile?: ResponderProfileView
  onProfileChange?: (profile: ResponderProfileView) => void
  responderPositions?: ResponderPositionItem[]
  task?: Task
  route?: Road
  graph?: Graph
  hazards: Hazard[]
  pending: Pending
  amount: string
  setAmount: (v: string) => void
  fromNodeId: string
  setFromNodeId: (id: string) => void
  toNodeId: string
  setToNodeId: (id: string) => void
  travelMode: 'car' | 'truck' | 'motorcycle' | 'walking'
  setTravelMode: (m: 'car' | 'truck' | 'motorcycle' | 'walking') => void
  disabled: boolean
  busy: boolean
  online: boolean
  onRun: (fn: () => Promise<void>) => Promise<void>
  requestApi: <T>(url: string, body?: object, method?: string) => Promise<T>
  onRefresh: (aid?: string) => Promise<void>
  onLoadTask: (aid: string) => Promise<void>
  onCalculate: () => Promise<void>
  onBlock: () => Promise<void>
  setPending: (next: Pending) => void
  onNotify: (msg: string) => void
}) {
  const root = '/assignments/' + task?.assignment_id
  const lines = task?.items ?? []
  const from =
    graph?.nodes.find((n) => n.node_id === fromNodeId) ??
    graph?.nodes.find((n) => ['depot', 'warehouse'].includes(n.kind))
  const to =
    graph?.nodes.find((n) => n.node_id === toNodeId) ?? graph?.nodes.find((n) => n.kind === 'village')
  const missionMeta = missions.find((m) => m.assignment_id === task?.assignment_id)

  const queueKey = `resilinet-telemetry-${disaster}-${actor}`
  const [telemetryQueue, setTelemetryQueue] = useState<QueuedTelemetry[]>(() =>
    readTelemetryQueue(queueKey),
  )
  const [watchingGps, setWatchingGps] = useState(false)
  const [geoStatus, setGeoStatus] = useState('')
  const [availabilityInput, setAvailabilityInput] = useState(myProfile?.availability ?? 'available')
  const [transportInput, setTransportInput] = useState(myProfile?.transport_mode ?? 'car')
  const [declineReason, setDeclineReason] = useState('Transport temporarily blocked')
  const [snapQueryLat, setSnapQueryLat] = useState('12.9125')
  const [snapQueryLon, setSnapQueryLon] = useState('77.5082')
  const [snapMatches, setSnapMatches] = useState<
    { node_id: string; name: string; kind: string; distance_m: number }[]
  >([])
  const watchIdRef = useRef<number | null>(null)
  const seqRef = useRef<number>((myProfile as unknown as { latest_client_seq?: number })?.latest_client_seq ?? 0)
  const profileRef = useRef(myProfile)
  profileRef.current = myProfile
  const taskRef = useRef(task)
  taskRef.current = task
  const onlineRef = useRef(online)
  onlineRef.current = online

  useEffect(() => {
    if (myProfile?.availability) setAvailabilityInput(myProfile.availability)
    if (myProfile?.transport_mode && myProfile.transport_mode !== 'unknown') {
      setTransportInput(myProfile.transport_mode)
    }
  }, [myProfile?.availability, myProfile?.transport_mode])

  useEffect(() => {
    return () => {
      if (watchIdRef.current !== null && 'geolocation' in navigator) {
        navigator.geolocation.clearWatch(watchIdRef.current)
        watchIdRef.current = null
      }
    }
  }, [])

  async function sendTelemetrySample(sample: QueuedTelemetry) {
    return requestApi<{ status: string; position_status: string }>('/responders/telemetry', {
      schema_version: 1,
      event_id: sample.event_id,
      assignment_id: sample.assignment_id,
      latitude: sample.latitude,
      longitude: sample.longitude,
      accuracy_m: sample.accuracy_m,
      observed_at: sample.observed_at,
      sharing_active: true,
      location_source: 'gps',
      transport_mode: sample.transport_mode,
      sharing_seq: sample.sharing_seq,
      client_seq: sample.client_seq,
    })
  }

  async function flushTelemetryQueue() {
    const items = readTelemetryQueue(queueKey)
    if (items.length === 0) return
    const remaining: QueuedTelemetry[] = []
    let sent = 0
    for (let idx = 0; idx < items.length; idx++) {
      const item = items[idx]
      try {
        await sendTelemetrySample(item)
        sent++
      } catch {
        remaining.push(...items.slice(idx))
        break
      }
    }
    saveTelemetryQueue(queueKey, remaining)
    setTelemetryQueue(remaining)
    if (sent > 0) {
      onNotify(`Synced ${sent} queued responder telemetry fix(es)`)
      await onRefresh()
    }
  }

  async function startForegroundSharing() {
    if (!('geolocation' in navigator)) {
      setGeoStatus('Browser Geolocation API is unavailable in this environment.')
      return
    }
    const started = await requestApi<ResponderProfileView>('/responders/me/location-sharing/start', {
      schema_version: 1,
      request_id: uuid(),
      observed_at: new Date().toISOString(),
      transport_mode: transportInput || 'car',
    })
    onProfileChange?.(started)
    setWatchingGps(true)
    setGeoStatus(`Foreground GPS session active (epoch #${started.sharing_seq}) — awaiting fix…`)
    if (watchIdRef.current !== null) navigator.geolocation.clearWatch(watchIdRef.current)
    watchIdRef.current = navigator.geolocation.watchPosition(
      (pos) => {
        const activeSeq = profileRef.current?.sharing_seq || started.sharing_seq
        seqRef.current += 1
        const sample: QueuedTelemetry = {
          event_id: uuid(),
          assignment_id: taskRef.current?.assignment_id ?? null,
          latitude: pos.coords.latitude,
          longitude: pos.coords.longitude,
          accuracy_m: Math.max(0, Math.round(pos.coords.accuracy)),
          observed_at: new Date(pos.timestamp || Date.now()).toISOString(),
          sharing_seq: activeSeq,
          client_seq: seqRef.current,
          transport_mode: transportInput || 'car',
        }
        setGeoStatus(
          `Captured foreground GPS ±${sample.accuracy_m} m at ${new Date(sample.observed_at).toLocaleTimeString()}`,
        )
        if (!onlineRef.current) {
          const nextQ = [...readTelemetryQueue(queueKey), sample].slice(-MAX_TELEMETRY_QUEUE)
          saveTelemetryQueue(queueKey, nextQ)
          setTelemetryQueue(nextQ)
          return
        }
        void sendTelemetrySample(sample)
          .then(() => onRefresh())
          .catch(() => {
            const nextQ = [...readTelemetryQueue(queueKey), sample].slice(-MAX_TELEMETRY_QUEUE)
            saveTelemetryQueue(queueKey, nextQ)
            setTelemetryQueue(nextQ)
          })
      },
      (err) => {
        setGeoStatus(`Geolocation unavailable or denied: ${err.message}`)
        setWatchingGps(false)
      },
      { enableHighAccuracy: true, maximumAge: 15000, timeout: 15000 },
    )
  }

  async function stopForegroundSharing(clearLatest = false) {
    if (watchIdRef.current !== null && 'geolocation' in navigator) {
      navigator.geolocation.clearWatch(watchIdRef.current)
      watchIdRef.current = null
    }
    setWatchingGps(false)
    if (!online) {
      setGeoStatus('Stopped local GPS capture while offline. Send Stop to server after reconnection.')
      return
    }
    const stopped = await requestApi<ResponderProfileView>('/responders/me/location-sharing/stop', {
      schema_version: 1,
      request_id: uuid(),
      observed_at: new Date().toISOString(),
      clear_latest: clearLatest,
    })
    onProfileChange?.(stopped)
    setGeoStatus(clearLatest ? 'Sharing stopped and latest coordinates cleared.' : 'Sharing stopped.')
  }

  return (
    <div className="stack">
      <div className="ops-two-col">
        <section className="panel pad stack">
          <div className="between flex-wrap gap-2">
            <h2>
              <Truck /> {coordinator ? 'Mission custody & dispatch queue' : 'My assigned missions'}
            </h2>
            <span className="count">{(coordinator ? data?.tasks.length : tasks.length) ?? 0} missions</span>
          </div>

          {!coordinator ? (
            tasks.length === 0 ? (
              <p className="muted">No missions currently assigned to your account.</p>
            ) : (
              <div className="ops-actions">
                {tasks.map((t) => {
                  const m = missions.find((item) => item.assignment_id === t.assignment_id)
                  return (
                    <Button
                      key={t.assignment_id}
                      variant={task?.assignment_id === t.assignment_id ? 'default' : 'outline'}
                      disabled={disabled}
                      onClick={() => onRun(() => onLoadTask(t.assignment_id))}
                    >
                      {short(t.assignment_id)}
                      {m ? ` · ${readable(m.mission_status)}` : ''}
                    </Button>
                  )
                })}
              </div>
            )
          ) : data?.tasks.length === 0 ? (
            <p className="muted">
              No assignments executed yet. Approve and reserve an allocation plan under Logistics to dispatch a mission.
            </p>
          ) : (
            <div className="ops-actions">
              {data?.tasks.map((t) => {
                const m = missions.find((item) => item.assignment_id === t.assignment_id)
                return (
                  <Button
                    key={t.assignment_id}
                    variant={task?.assignment_id === t.assignment_id ? 'default' : 'outline'}
                    disabled={disabled}
                    onClick={() => onRun(() => onLoadTask(t.assignment_id))}
                  >
                    {short(t.assignment_id)} · {readable(t.lifecycle_status)}
                    {m ? ` · ${readable(m.mission_status)}` : ''} · {readable(t.route ?? 'Unrouted')}
                  </Button>
                )
              })}
            </div>
          )}

          {task && (
            <div className="ops-ai-box stack-tight">
              <div className="between flex-wrap gap-2">
                <h3>
                  <Route className="inline mr-1" /> Assignment {short(task.assignment_id)} ·{' '}
                  {readable(task.lifecycle_status)}
                </h3>
                {missionMeta && (
                  <span className="badge teal">
                    Mission: {readable(missionMeta.mission_status)}
                    {missionMeta.extended_status ? ` (${readable(missionMeta.extended_status)})` : ''}
                  </span>
                )}
              </div>
              {lines.map((l) => (
                <p key={l.resource_id}>
                  {l.unit} · Reserved {l.reserved_qty} · In transit {l.in_transit_qty} · Delivered{' '}
                  {l.delivered_qty}
                </p>
              ))}
              {route && (
                <div className="stack-tight">
                  <p className={route.status === 'feasible' && online ? 'teal' : 'amber'}>
                    Route · {readable(route.status)}{' '}
                    {route.status === 'feasible' &&
                      route.distance_m !== null &&
                      '· ' + route.distance_m + ' m'}{' '}
                    {route.requires_manual_review && '· Manual review required'} ·{' '}
                    {route.calculated_at}
                  </p>
                  {route.reason_code && (
                    <small className="amber">Route status code · {readable(route.reason_code)}</small>
                  )}
                  {route.excluded_roads && route.excluded_roads.length > 0 && (
                    <small className="amber">
                      Excluded roads:{' '}
                      {route.excluded_roads
                        .map((x) => `${short(x.road_id)} (${readable(x.reason)})`)
                        .join(' · ')}
                    </small>
                  )}
                  {route.warnings && route.warnings.length > 0 && (
                    <small className="amber">{route.warnings.join(' · ')}</small>
                  )}
                  {route.offline_caveat && <small className="muted">{route.offline_caveat}</small>}
                </div>
              )}

              {missionMeta && (
                <div className="stack-tight" style={{ paddingTop: 6 }}>
                  <small className="muted">
                    Mission lifecycle (distinct from supply custody):
                  </small>
                  <div className="ops-actions">
                    {!coordinator && missionMeta.mission_status === 'assigned' && (
                      <Button
                        size="sm"
                        disabled={disabled}
                        onClick={() =>
                          onRun(async () => {
                            await requestApi(root + '/acknowledge', {
                              schema_version: 1,
                              request_id: uuid(),
                              expected_version: task.version,
                              expected_mission_version: missionMeta.mission_version,
                              observed_at: new Date().toISOString(),
                            })
                            onNotify('Mission acknowledged (supplies remain in reserved custody)')
                            await onRefresh(task.assignment_id)
                          })
                        }
                      >
                        Acknowledge mission
                      </Button>
                    )}
                    {missionMeta.mission_status === 'acknowledged' && (
                      <Button
                        size="sm"
                        disabled={disabled}
                        onClick={() =>
                          onRun(async () => {
                            await requestApi(root + '/mission-status', {
                              schema_version: 1,
                              request_id: uuid(),
                              status: 'en_route',
                              expected_version: task.version,
                              expected_mission_version: missionMeta.mission_version,
                              observed_at: new Date().toISOString(),
                            })
                            await onRefresh(task.assignment_id)
                          })
                        }
                      >
                        Mark en route
                      </Button>
                    )}
                    {missionMeta.mission_status === 'en_route' && (
                      <Button
                        size="sm"
                        disabled={disabled}
                        onClick={() =>
                          onRun(async () => {
                            await requestApi(root + '/mission-status', {
                              schema_version: 1,
                              request_id: uuid(),
                              status: 'arrived',
                              expected_version: task.version,
                              expected_mission_version: missionMeta.mission_version,
                              observed_at: new Date().toISOString(),
                            })
                            await onRefresh(task.assignment_id)
                          })
                        }
                      >
                        Mark arrived at site
                      </Button>
                    )}
                    {missionMeta.mission_status === 'assigned' && (
                      <div className="ops-actions">
                        <input
                          aria-label="Decline reason"
                          value={declineReason}
                          onChange={(e) => setDeclineReason(e.target.value)}
                          placeholder="Reason to decline"
                        />
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={disabled || declineReason.trim().length < 3}
                          onClick={() =>
                            onRun(async () => {
                              await requestApi(root + '/decline', {
                                schema_version: 1,
                                request_id: uuid(),
                                expected_version: task.version,
                                expected_mission_version: missionMeta.mission_version,
                                reason: declineReason.trim(),
                                observed_at: new Date().toISOString(),
                              })
                              onNotify('Mission declined · Reassignment required')
                              await onRefresh(task.assignment_id)
                            })
                          }
                        >
                          Decline mission
                        </Button>
                      </div>
                    )}
                  </div>
                </div>
              )}

              {coordinator ? (
                <>
                  {graph && graph.nodes.length > 1 && (
                    <div className="ops-actions">
                      <label>
                        Origin
                        <select value={from?.node_id ?? ''} onChange={(e) => setFromNodeId(e.target.value)}>
                          {graph.nodes.map((n) => (
                            <option key={n.node_id} value={n.node_id}>
                              {n.name} ({n.kind})
                            </option>
                          ))}
                        </select>
                      </label>
                      <label>
                        Destination
                        <select value={to?.node_id ?? ''} onChange={(e) => setToNodeId(e.target.value)}>
                          {graph.nodes.map((n) => (
                            <option key={n.node_id} value={n.node_id}>
                              {n.name} ({n.kind})
                            </option>
                          ))}
                        </select>
                      </label>
                      <label>
                        Mode
                        <select
                          value={travelMode}
                          onChange={(e) => setTravelMode(e.target.value as typeof travelMode)}
                        >
                          <option value="car">Car</option>
                          <option value="truck">Truck</option>
                          <option value="motorcycle">Motorcycle</option>
                          <option value="walking">Walking</option>
                        </select>
                      </label>
                    </div>
                  )}
                  <div className="ops-actions">
                    <Button disabled={disabled || !from || !to} onClick={() => onRun(onCalculate)}>
                      {route ? 'Recalculate route' : 'Calculate route'} · {from?.name} to {to?.name}
                    </Button>
                    {exerciseMode && graph?.simulation_mode && route?.status === 'feasible' && (
                      <Button variant="outline" disabled={disabled} onClick={() => onRun(onBlock)}>
                        Report flooding on current road
                      </Button>
                    )}
                  </div>
                  {data && data.volunteers.length > 1 && (
                    <form
                      className="ops-actions"
                      onSubmit={(e) => {
                        e.preventDefault()
                        const volId = String(new FormData(e.currentTarget).get('volunteer_id'))
                        void onRun(async () => {
                          await requestApi(
                            root + '/owner',
                            { ...cmd(task.version), volunteer_id: volId },
                            'PUT',
                          )
                          onNotify('Reassigned mission owner cleanly')
                          await onRefresh(task.assignment_id)
                        })
                      }}
                    >
                      <label>
                        Reassign responder
                        <select name="volunteer_id" defaultValue={missionMeta?.volunteer_id ?? data.volunteers[0]}>
                          {data.volunteers.map((v) => (
                            <option key={v} value={v}>
                              {short(v)}
                            </option>
                          ))}
                        </select>
                      </label>
                      <Button type="submit" size="sm" variant="outline" disabled={disabled}>
                        Reassign
                      </Button>
                    </form>
                  )}
                  {hazards.map((h) => (
                    <div className="ops-actions" key={h.hazard_id}>
                      <b>
                        Hazard {short(h.hazard_id)} · {readable(h.operational_state)}{' '}
                        {h.stale && '· Stale'}
                      </b>
                      {exerciseMode && h.operational_state !== 'cleared' && (
                        <Button
                          variant="outline"
                          disabled={disabled}
                          onClick={() =>
                            onRun(async () => {
                              await requestApi('/hazards/' + h.hazard_id + '/decision', {
                                ...cmd(h.version),
                                decision: 'cleared',
                                effective_severity: 0,
                                blocked_modes: [],
                                reason: 'Exercise field inspection confirmed clearance',
                              })
                              await onRefresh()
                            })
                          }
                        >
                          Clear inspected road
                        </Button>
                      )}
                    </div>
                  ))}
                </>
              ) : (
                <>
                  <div className="ops-actions">
                    {task.lifecycle_status === 'reserved' && (
                      <Button
                        disabled={disabled || route?.status !== 'feasible'}
                        onClick={() =>
                          onRun(async () => {
                            await requestApi(root + '/pickup', cmd(task.version))
                            await onRefresh()
                          })
                        }
                      >
                        Pick up supplies
                      </Button>
                    )}
                    {task.lifecycle_status === 'picked_up' && (
                      <Button
                        disabled={disabled || route?.status !== 'feasible'}
                        onClick={() =>
                          onRun(async () => {
                            await requestApi(root + '/dispatch', {
                              ...cmd(task.version),
                              require_verified_route: true,
                            })
                            await onRefresh()
                          })
                        }
                      >
                        Dispatch
                      </Button>
                    )}
                  </div>
                  {lines
                    .filter((l) => l.in_transit_qty > 0)
                    .map((l) => (
                      <form
                        key={l.resource_id}
                        className="ops-actions"
                        onSubmit={(e) => {
                          e.preventDefault()
                          void onRun(async () => {
                            await recordDelivery(actor, task.assignment_id, task.version, {
                              resource_id: l.resource_id,
                              unit: l.unit,
                              quantity: Number(amount),
                            })
                            setPending(await localDeliveries(actor))
                            setAmount('')
                            onNotify('Saved on this device · Synchronization required')
                          })
                        }}
                      >
                        <label>
                          Delivered quantity ({l.unit})
                          <input
                            type="number"
                            required
                            min={1}
                            max={l.in_transit_qty}
                            value={amount}
                            onChange={(e) => setAmount(e.target.value)}
                          />
                        </label>
                        <Button type="submit" disabled={busy}>
                          Save delivery
                        </Button>
                      </form>
                    ))}
                </>
              )}
            </div>
          )}

          {!coordinator &&
            pending.map((row) => (
              <div className="ops-row ops-actions" key={row.event.event_id}>
                <span>
                  {short(row.event.assignment_id)} · {row.event.items[0].quantity}{' '}
                  {row.event.items[0].unit} · {row.state}
                </span>
                <Button
                  disabled={disabled || row.state === 'review'}
                  onClick={() =>
                    onRun(async () => {
                      try {
                        await transmit(token, actor, row)
                        await onRefresh()
                      } finally {
                        setPending(await localDeliveries(actor))
                      }
                    })
                  }
                >
                  {row.state === 'confirmed' ? 'Retry delivery' : 'Sync delivery'}
                </Button>
              </div>
            ))}
        </section>

        <section className="panel pad stack">
          {coordinator ? (
            <>
              <div className="between flex-wrap gap-2">
                <h2>
                  <Radio className="teal" /> Responder telemetry &amp; road snap
                </h2>
                <span className="count">{responderPositions.length} registered</span>
              </div>
              {responderPositions.length === 0 ? (
                <p className="muted">No responder accounts registered in this operation.</p>
              ) : (
                responderPositions.map((pos) => (
                  <div key={pos.user_id} className="ops-row stack-tight">
                    <div className="between flex-wrap gap-2">
                      <b>
                        {pos.username} ({short(pos.user_id)})
                      </b>
                      <span className={`badge ${positionBadgeTone(pos.position_status)}`}>
                        {readable(pos.position_status)}
                        {pos.age_seconds != null ? ` · ${pos.age_seconds}s old` : ''}
                      </span>
                    </div>
                    <small className="muted">
                      Availability: {readable(pos.availability)} · Sharing: {readable(pos.sharing_status)} ·
                      Mode: {readable(pos.transport_mode)}
                    </small>
                    {pos.latitude != null && pos.longitude != null ? (
                      <small className="teal">
                        {pos.latitude.toFixed(4)}° N, {pos.longitude.toFixed(4)}° E
                        {pos.accuracy_m != null ? ` · ±${Math.round(pos.accuracy_m)} m` : ''}
                        {pos.position_status !== 'fresh' ? ' · Historical / aging fix (do not treat as live)' : ''}
                      </small>
                    ) : (
                      <small className="muted">No live coordinates shared.</small>
                    )}
                  </div>
                ))
              )}
              {graph && graph.nodes.length > 0 && (
                <details>
                  <summary>
                    <Compass className="inline w-4 h-4 mr-1" /> Snap coordinates to nearest road node
                  </summary>
                  <form
                    className="stack"
                    onSubmit={(e) => {
                      e.preventDefault()
                      void onRun(async () => {
                        const res = await request<{
                          matches: { node_id: string; name: string; kind: string; distance_m: number }[]
                        }>(
                          `/api/disasters/${disaster}/roads/nearest?latitude=${encodeURIComponent(snapQueryLat)}&longitude=${encodeURIComponent(snapQueryLon)}&accuracy_m=25&max_distance_m=15000&limit=3`,
                          token,
                        )
                        setSnapMatches(res.matches)
                      })
                    }}
                  >
                    <div className="ops-actions">
                      <label>
                        Latitude
                        <input
                          type="number"
                          step="0.0001"
                          value={snapQueryLat}
                          onChange={(e) => setSnapQueryLat(e.target.value)}
                        />
                      </label>
                      <label>
                        Longitude
                        <input
                          type="number"
                          step="0.0001"
                          value={snapQueryLon}
                          onChange={(e) => setSnapQueryLon(e.target.value)}
                        />
                      </label>
                    </div>
                    <Button type="submit" size="sm" variant="outline" disabled={disabled}>
                      Find nearest graph nodes
                    </Button>
                  </form>
                  {snapMatches.length > 0 && (
                    <div className="stack-tight" style={{ marginTop: 8 }}>
                      {snapMatches.map((m) => (
                        <div key={m.node_id} className="between flex-wrap gap-2">
                          <small>
                            <b>{m.name}</b> ({m.kind}) · {Math.round(m.distance_m)} m away
                          </small>
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            onClick={() => {
                              setToNodeId(m.node_id)
                              onNotify(`Selected ${m.name} as route destination`)
                            }}
                          >
                            Use as destination
                          </Button>
                        </div>
                      ))}
                    </div>
                  )}
                </details>
              )}
            </>
          ) : (
            <>
              <div className="between flex-wrap gap-2">
                <h2>
                  <Navigation className="teal" /> Responder readiness &amp; foreground GPS
                </h2>
                {myProfile && (
                  <span className={`badge ${myProfile.sharing_status === 'active' ? 'teal' : 'muted'}`}>
                    Sharing: {readable(myProfile.sharing_status)}
                  </span>
                )}
              </div>

              <form
                className="ops-actions"
                onSubmit={(e) => {
                  e.preventDefault()
                  void onRun(async () => {
                    const updated = await requestApi<ResponderProfileView>(
                      '/responders/me/availability',
                      {
                        schema_version: 1,
                        request_id: uuid(),
                        availability: availabilityInput,
                        transport_mode: transportInput,
                        expected_version: myProfile?.version ?? 0,
                      },
                      'PUT',
                    )
                    onProfileChange?.(updated)
                    onNotify(`Availability saved: ${readable(updated.availability)}`)
                  })
                }}
              >
                <label>
                  Availability
                  <select
                    value={availabilityInput}
                    onChange={(e) => setAvailabilityInput(e.target.value)}
                  >
                    <option value="available">Available</option>
                    <option value="on_mission">On mission</option>
                    <option value="off_duty">Off duty</option>
                  </select>
                </label>
                <label>
                  Transport mode
                  <select value={transportInput} onChange={(e) => setTransportInput(e.target.value)}>
                    <option value="car">Car</option>
                    <option value="truck">Truck</option>
                    <option value="motorcycle">Motorcycle</option>
                    <option value="walking">Walking</option>
                    <option value="on_foot">On foot</option>
                  </select>
                </label>
                <Button type="submit" size="sm" disabled={disabled}>
                  Update availability
                </Button>
              </form>

              <div className="ops-ai-box stack-tight">
                <p className="muted">
                  <ShieldAlert className="inline w-4 h-4 mr-1" /> Foreground consented geolocation only. Sharing
                  pauses when stopped or closed; fixes are queued locally (max {MAX_TELEMETRY_QUEUE}) if offline.
                </p>
                <div className="ops-actions">
                  {!watchingGps && myProfile?.sharing_status !== 'active' ? (
                    <Button
                      size="sm"
                      disabled={disabled}
                      onClick={() => onRun(startForegroundSharing)}
                    >
                      Start foreground GPS sharing
                    </Button>
                  ) : (
                    <>
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={busy}
                        onClick={() => onRun(() => stopForegroundSharing(false))}
                      >
                        Stop GPS sharing
                      </Button>
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={busy}
                        onClick={() => onRun(() => stopForegroundSharing(true))}
                      >
                        Stop &amp; clear position
                      </Button>
                    </>
                  )}
                  {telemetryQueue.length > 0 && (
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={disabled}
                      onClick={() => onRun(flushTelemetryQueue)}
                    >
                      Flush queued telemetry ({telemetryQueue.length})
                    </Button>
                  )}
                </div>
                {geoStatus && <small className="teal">{geoStatus}</small>}
                {myProfile?.latest_latitude != null && myProfile?.latest_longitude != null && (
                  <small className="muted">
                    Last server fix: {myProfile.latest_latitude.toFixed(4)}° N,{' '}
                    {myProfile.latest_longitude.toFixed(4)}° E
                    {myProfile.latest_accuracy_m != null
                      ? ` (±${Math.round(myProfile.latest_accuracy_m)} m)`
                      : ''}
                  </small>
                )}
              </div>
            </>
          )}
        </section>
      </div>

      <details className="panel pad">
        <summary>Responder cryptographic receipt &amp; QR verification</summary>
        <div style={{ marginTop: 10 }}>
          <ReceiptQrTools
            online={online}
            token={token}
            defaultDisasterId={disaster}
            compact
          />
        </div>
      </details>
    </div>
  )
}
