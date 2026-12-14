import { useState } from 'react'
import { Boxes, ClipboardCheck, PackageSearch, Route, Truck } from 'lucide-react'
import { Button } from '@/components/ui/button'
import {
  cmd,
  readable,
  short,
  uuid,
  type AllocSnapshot,
  type Board,
  type Graph,
  type Hazard,
  type Plan,
  type ReviewRecord,
  type Road,
  type StockDetailView,
  type StockRecord,
  type Task,
} from '@/types/operations'
import { exerciseMode } from '@/api/operational'

export function LogisticsWorkspace({
  data,
  allocSnap,
  plan,
  setPlan,
  owner,
  setVolunteer,
  task,
  tasks,
  route,
  graph,
  hazards,
  fromNodeId,
  setFromNodeId,
  toNodeId,
  setToNodeId,
  travelMode,
  setTravelMode,
  canWriteInventory,
  disabled,
  showRouting = true,
  onRun,
  requestApi,
  onRefresh,
  onLoadTask,
  onCalculate,
  onBlock,
  onNotify,
}: {
  data: Board
  allocSnap?: AllocSnapshot
  plan?: Plan
  setPlan: (p: Plan | undefined) => void
  owner?: string
  setVolunteer: (v: string) => void
  task?: Task
  tasks?: { assignment_id: string }[]
  route?: Road
  graph?: Graph
  hazards: Hazard[]
  fromNodeId: string
  setFromNodeId: (id: string) => void
  toNodeId: string
  setToNodeId: (id: string) => void
  travelMode: 'car' | 'truck' | 'motorcycle' | 'walking'
  setTravelMode: (m: 'car' | 'truck' | 'motorcycle' | 'walking') => void
  canWriteInventory: boolean
  disabled: boolean
  showRouting?: boolean
  onRun: (fn: () => Promise<void>) => Promise<void>
  requestApi: <T>(url: string, body?: object, method?: string) => Promise<T>
  onRefresh: (aid?: string) => Promise<void>
  onLoadTask: (aid: string) => Promise<void>
  onCalculate: () => Promise<void>
  onBlock: () => Promise<void>
  onNotify: (msg: string) => void
}) {
  const [stockDetails, setStockDetails] = useState<StockDetailView[]>([])
  const [reviews, setReviews] = useState<ReviewRecord[]>([])
  const [reviewsLoaded, setReviewsLoaded] = useState(false)

  const metric = data.counts
  const stock = data.inventory[0]
  const from =
    graph?.nodes.find((n) => n.node_id === fromNodeId) ??
    graph?.nodes.find((n) => ['depot', 'warehouse'].includes(n.kind))
  const to =
    graph?.nodes.find((n) => n.node_id === toNodeId) ?? graph?.nodes.find((n) => n.kind === 'village')

  async function inspectLots() {
    const list = await requestApi<StockRecord[]>('/records/inventory')
    const details = await Promise.all(list.map((s) => requestApi<StockDetailView>('/inventory/' + s.stock_id)))
    setStockDetails(details)
  }

  async function loadReviews() {
    const rows = await requestApi<ReviewRecord[]>('/records/reviews')
    setReviews(rows)
    setReviewsLoaded(true)
  }

  return (
    <div className="ops-two-col">
      <section className="panel pad stack">
        <div className="between flex-wrap gap-2">
          <h2>
            <Boxes /> Supply and demand
          </h2>
          {canWriteInventory && (
            <Button size="sm" variant="outline" disabled={disabled} onClick={() => onRun(inspectLots)}>
              <PackageSearch /> Inspect stock lots &amp; recalls
            </Button>
          )}
        </div>

        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Warehouse &amp; item</th>
                <th>On hand</th>
                <th>Reserved</th>
                <th>In transit</th>
                <th>Delivered</th>
                <th>Available</th>
              </tr>
            </thead>
            <tbody>
              {data.inventory.map((i, idx) => (
                <tr key={idx}>
                  <td>
                    <b>{i.resource}</b>
                    <small>
                      {i.warehouse} ({i.unit})
                    </small>
                  </td>
                  <td>{i.on_hand}</td>
                  <td>{i.reserved}</td>
                  <td>{i.in_transit}</td>
                  <td>{i.delivered}</td>
                  <td className={i.available > 0 ? 'teal' : 'amber'}>{i.available}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {data.inventory.map((i, n) => (
          <div key={'summary-' + n} className="ops-row stack-tight">
            <b>
              {i.warehouse} · {i.resource} ({i.unit})
            </b>
            <p>
              On hand {i.on_hand} · Available {i.available} · Reserved {i.reserved}
            </p>
            <small className="muted">
              In transit {i.in_transit} · Delivered {i.delivered}
            </small>
          </div>
        ))}

        {data.demand.map((d) => (
          <div key={d.incident_id + d.resource_id} className="ops-row stack-tight">
            <small>
              Confirmed need · {short(d.incident_id)} · {d.unit}
            </small>
            <p>
              Confirmed {d.confirmed} · Outstanding {d.outstanding} · Uncommitted {d.uncommitted}
            </p>
          </div>
        ))}

        {allocSnap && allocSnap.incomplete_cases.length > 0 && (
          <div className="ops-ai-box stack-tight">
            <b className="amber">Excluded incomplete priority cases</b>
            {allocSnap.incomplete_cases.map((c) => (
              <small key={c.incident_id}>
                {short(c.incident_id)}: {c.reason}
              </small>
            ))}
          </div>
        )}

        {allocSnap && allocSnap.unmet_escalations.length > 0 && (
          <div className="ops-ai-box stack-tight">
            <b className="amber">
              Unmet &amp; outreach escalations ({allocSnap.unmet_escalations.length})
            </b>
            {allocSnap.unmet_escalations.map((esc, idx) => (
              <div key={idx} className="stack-tight">
                <small>
                  <b>
                    {esc.incident_id
                      ? `Incident ${short(esc.incident_id)}`
                      : `Zone ${short(esc.zone_id ?? '')}`}
                  </b>
                  {esc.unmet ? ` · Unmet ${esc.unmet}` : ''}
                  {esc.critical ? ' · Critical' : ''}
                  {esc.recommended_action ? ` — ${esc.recommended_action}` : ''}
                </small>
                {esc.reasons && esc.reasons.length > 0 && (
                  <details>
                    <summary>Escalation rationale</summary>
                    <small className="muted">{esc.reasons.join(' · ')}</small>
                  </details>
                )}
              </div>
            ))}
          </div>
        )}

        {stockDetails.length > 0 && (
          <div className="ops-ai-box stack-tight">
            <strong className="teal">Lot custody &amp; batch recall controls</strong>
            {stockDetails.map((sd) => (
              <div key={sd.stock_id} className="ops-row stack-tight">
                <div className="between flex-wrap gap-2">
                  <small>
                    Lot summary · {sd.category} ({sd.unit}) · Allocatable {sd.allocatable}
                    {sd.restricted_medical ? ' · Restricted medical' : ''}
                  </small>
                  <small className="muted">Stock v{sd.version}</small>
                </div>
                {sd.lots.map((lot, lidx) => (
                  <small key={lot.lot_id ?? lidx} className="muted">
                    Lot {lot.lot_code ?? short(lot.lot_id ?? '')}: {lot.suitability ?? 'suitable'} ·{' '}
                    On hand {lot.on_hand ?? 0} · Reserved {lot.reserved ?? 0}
                  </small>
                ))}
                {canWriteInventory && sd.lots[0]?.lot_id && (
                  <details>
                    <summary>Adjust or quarantine batch lot</summary>
                    <form
                      className="stack"
                      onSubmit={(e) => {
                        e.preventDefault()
                        const form = new FormData(e.currentTarget)
                        const suit = String(form.get('suitability'))
                        const kind = String(form.get('kind'))
                        const deltaRaw = String(form.get('delta')).trim()
                        void onRun(async () => {
                          await requestApi('/inventory/' + sd.stock_id + '/adjust', {
                            ...cmd(sd.version),
                            kind,
                            lot_id: sd.lots[0].lot_id,
                            suitability: suit || null,
                            delta: deltaRaw ? Number(deltaRaw) : null,
                            unit: sd.unit,
                            reason: String(form.get('reason')),
                          })
                          await inspectLots()
                          await onRefresh()
                          onNotify('Updated lot status in stock ledger.')
                        })
                      }}
                    >
                      <label>
                        Adjustment type
                        <select name="kind" defaultValue="count_adjustment">
                          <option value="count_adjustment">Count / suitability adjustment</option>
                          <option value="damage">Damaged (negative delta)</option>
                          <option value="expire">Expired (negative delta)</option>
                          <option value="loss">Loss (negative delta)</option>
                          <option value="restock">Restock (positive delta)</option>
                        </select>
                      </label>
                      <label>
                        Lot suitability
                        <select name="suitability" defaultValue={sd.lots[0].suitability ?? 'suitable'}>
                          <option value="suitable">Suitable</option>
                          <option value="quarantined">Quarantined (batch recall)</option>
                          <option value="damaged">Damaged</option>
                          <option value="expired">Expired</option>
                        </select>
                      </label>
                      <label>
                        Quantity delta (blank if suitability-only)
                        <input type="number" name="delta" />
                      </label>
                      <label>
                        Audit reason
                        <input name="reason" minLength={3} required />
                      </label>
                      <Button type="submit" size="sm" disabled={disabled}>
                        Commit lot adjustment
                      </Button>
                    </form>
                  </details>
                )}
              </div>
            ))}
          </div>
        )}

        {canWriteInventory && stock && (
          <Button
            disabled={disabled}
            onClick={() =>
              onRun(async () => {
                const result = await requestApi<Plan>('/allocations/propose', {
                  schema_version: 1,
                  plan_id: uuid(),
                  warehouse_id: stock.warehouse_id,
                })
                setPlan(result)
                await onRefresh()
              })
            }
          >
            Recommend allocation
          </Button>
        )}

        {plan && (
          <div className="ops-ai-box stack-tight">
            <b>{plan.version === 1 ? 'Proposed' : 'Approved'} · No stock reserved yet</b>
            {plan.items.map((line, n) => (
              <p key={n}>
                {line.quantity} {line.unit} for {short(line.incident_id)}
              </p>
            ))}
            {plan.version === 1 ? (
              <Button
                disabled={disabled}
                onClick={() =>
                  onRun(async () => {
                    const result = await requestApi<{ version: number }>(
                      '/plans/' + plan.plan_id + '/approve',
                      cmd(plan.version),
                    )
                    setPlan({ ...plan, version: result.version })
                    await onRefresh()
                  })
                }
              >
                Approve plan
              </Button>
            ) : (
              <>
                <label>
                  Volunteer
                  <select value={owner} onChange={(e) => setVolunteer(e.target.value)}>
                    {data.volunteers.map((v) => (
                      <option key={v} value={v}>
                        {v}
                      </option>
                    ))}
                  </select>
                </label>
                <Button
                  disabled={disabled || !owner}
                  onClick={() =>
                    onRun(async () => {
                      const result = await requestApi<{ assignment_ids: string[] }>(
                        '/plans/' + plan.plan_id + '/execute',
                        { ...cmd(plan.version), volunteer_id: owner },
                      )
                      setPlan(undefined)
                      await onRefresh(result.assignment_ids[0])
                    })
                  }
                >
                  Reserve and assign
                </Button>
              </>
            )}
          </div>
        )}
      </section>

      <section className="panel pad stack">
        <h2>
          <Truck /> Assignments &amp; reconciliation
        </h2>
        <div className="ops-tags">
          <span className="ops-tag">{metric.partial} partial</span>
          <span className="ops-tag">{metric.complete} complete</span>
          <span className={`ops-tag ${metric.reconcile_assignments > 0 ? 'amber' : ''}`}>
            {metric.reconcile_assignments} assignments need reconciliation
          </span>
          <span className={`ops-tag ${metric.reconcile_observations > 0 ? 'amber' : ''}`}>
            {metric.reconcile_observations} observation reviews
          </span>
        </div>

        <div className="ops-actions">
          {data.tasks.map((t) => (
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

        <div className="ops-actions">
          <Button
            variant="outline"
            disabled={disabled}
            onClick={() =>
              onRun(async () => {
                const result = await requestApi<{
                  total: number
                  checked_receipts: number
                  discrepancies: { code: string }[]
                }>('/reconciliation')
                onNotify(
                  result.total +
                    ' discrepancies · ' +
                    result.checked_receipts +
                    ' receipts checked ' +
                    result.discrepancies.map((x) => x.code).join(', '),
                )
              })
            }
          >
            Check consistency
          </Button>
          <Button variant="outline" disabled={disabled} onClick={() => onRun(loadReviews)}>
            <ClipboardCheck /> Load delivery evidence reviews
          </Button>
        </div>

        {reviewsLoaded && (
          <div className="ops-ai-box stack-tight">
            <strong className="teal">Delivery observation review queue</strong>
            {reviews.length === 0 ? (
              <small className="muted">No delivery observation disputes queued.</small>
            ) : (
              reviews.map((rev) => (
                <div key={rev.event_id} className="ops-row stack-tight">
                  <small>
                    Event {short(rev.event_id)} · Assignment {short(rev.assignment_id)} · Reason:{' '}
                    {readable(rev.reason)} {rev.decision ? `· Decision: ${readable(rev.decision)}` : ''}
                  </small>
                  {!rev.decision && (
                    <div className="ops-actions">
                      <Button
                        size="sm"
                        disabled={disabled}
                        onClick={() =>
                          onRun(async () => {
                            await requestApi(
                              '/delivery-observations/' + rev.event_id + '/review',
                              {
                                schema_version: 1,
                                decision: 'verified_evidence',
                                reason: 'Coordinator confirmed evidence',
                              },
                              'PUT',
                            )
                            await loadReviews()
                            await onRefresh()
                          })
                        }
                      >
                        Verify evidence
                      </Button>
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={disabled}
                        onClick={() =>
                          onRun(async () => {
                            await requestApi(
                              '/delivery-observations/' + rev.event_id + '/review',
                              {
                                schema_version: 1,
                                decision: 'rejected',
                                reason: 'Coordinator rejected conflicting observation',
                              },
                              'PUT',
                            )
                            await loadReviews()
                            await onRefresh()
                          })
                        }
                      >
                        Reject evidence
                      </Button>
                    </div>
                  )}
                </div>
              ))
            )}
          </div>
        )}

        {showRouting && task && (
          <div className="ops-ai-box stack-tight">
            <strong className="teal">
              <Route className="inline mr-1" /> Assignment {short(task.assignment_id)} route &amp; hazards
            </strong>
            {route && (
              <div className="stack-tight">
                <p className={route.status === 'feasible' ? 'teal' : 'amber'}>
                  Route · {readable(route.status)}{' '}
                  {route.status === 'feasible' &&
                    route.distance_m !== null &&
                    '· ' + route.distance_m + ' m'}{' '}
                  {route.requires_manual_review && '· Manual review required'} · {route.calculated_at}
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
                  Hazard {short(h.hazard_id)} · {readable(h.operational_state)} {h.stale && '· Stale'}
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
          </div>
        )}

        {!task && tasks && tasks.length === 0 && (
          <small className="muted">No active assignments selected yet.</small>
        )}
      </section>
    </div>
  )
}
