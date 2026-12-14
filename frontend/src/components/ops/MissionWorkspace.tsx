import { Lock, Route, Truck } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { localDeliveries, recordDelivery, transmit } from '@/api/fieldDelivery'
import { exerciseMode } from '@/api/operational'
import { cmd, readable, short, type Board, type Graph, type Hazard, type Road, type Task } from '@/types/operations'

type Pending = Awaited<ReturnType<typeof localDeliveries>>

export function MissionWorkspace({
  coordinator,
  actor,
  token,
  data,
  tasks,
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
                {tasks.map((t) => (
                  <Button
                    key={t.assignment_id}
                    variant={task?.assignment_id === t.assignment_id ? 'default' : 'outline'}
                    disabled={disabled}
                    onClick={() => onRun(() => onLoadTask(t.assignment_id))}
                  >
                    {short(t.assignment_id)}
                  </Button>
                ))}
              </div>
            )
          ) : data?.tasks.length === 0 ? (
            <p className="muted">
              No assignments executed yet. Approve and reserve an allocation plan under Logistics to dispatch a mission.
            </p>
          ) : (
            <div className="ops-actions">
              {data?.tasks.map((t) => (
                <Button
                  key={t.assignment_id}
                  variant={task?.assignment_id === t.assignment_id ? 'default' : 'outline'}
                  disabled={disabled}
                  onClick={() => onRun(() => onLoadTask(t.assignment_id))}
                >
                  {short(t.assignment_id)} · {readable(t.lifecycle_status)} ·{' '}
                  {readable(t.route ?? 'Unrouted')}
                </Button>
              ))}
            </div>
          )}

          {task && (
            <div className="ops-ai-box stack-tight">
              <h3>
                <Route className="inline mr-1" /> Assignment {short(task.assignment_id)} ·{' '}
                {readable(task.lifecycle_status)}
              </h3>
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
          <h2>
            <Lock className="amber" /> Live responder telemetry &amp; acknowledgements (v0.2)
          </h2>
          <p className="notice amber">
            Mission assignment acknowledgement, live responder status updates, and foreground GPS telemetry ping endpoints await Himanshu&apos;s OpenAPI v0.2 backend implementation. No simulated responder coordinates or statuses are generated.
          </p>
          <div className="ops-actions">
            <Button variant="outline" disabled>
              Acknowledge mission (awaiting v0.2 API)
            </Button>
            <Button variant="outline" disabled>
              Share responder GPS telemetry (awaiting v0.2 API)
            </Button>
          </div>
          <small className="muted">
            Once connected, authorized telemetry uses explicit foreground consent and a bounded local queue with stale-fix disclosure.
          </small>
        </section>
      </div>
    </div>
  )
}
