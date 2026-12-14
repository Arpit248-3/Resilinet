import { useState } from 'react'
import { Boxes, Check, Construction, Route, Truck, Undo2 } from 'lucide-react'
import { type Operations, type DemandRow } from '@/api/client'
import { SiteDetail } from '@/components/Details'
import { RegionMap } from '@/components/RegionMap'
import { Button } from '@/components/ui/button'
import { Sheet } from '@/components/ui/sheet'
import { code, go, pct, words } from '@/lib/utils'

type Props = {
  ops: Operations
  focus?: string
  stock: (Operations['inventory'][number] & { available: number })[]
  holds: Record<string, number>
  setHolds: (next: Record<string, number>) => void
}
export default function Logistics({ ops, focus, stock, holds, setHolds }: Props) {
  const [open, inspect] = useState('')
  const [review, select] = useState<DemandRow>()
  const [showAlt, setShowAlt] = useState(true)
  const destination = ops.villages.find((v) => v.id === focus)?.id ?? ops.villages[0]?.id
  const route = ops.routes[destination]
  const routeReview = destination ? ops.routeReviews[destination] : undefined
  const altRoute = routeReview?.alternative?.route
  const legs = route?.road_ids.map((id) => ops.roads.find((r) => r.id === id)!)
  const altLegs = altRoute?.road_ids.map((id) => ops.roads.find((r) => r.id === id)!)
  const key = (row: DemandRow) => row.village_id + row.sku
  const suggestion = (d: DemandRow) => ops.suggestions.find((s) => key(s) === key(d))
  const outcome = (d: DemandRow) =>
    ops.allocationSummary?.priority.outcomes.find((o) => o.village_id + o.sku === key(d))
  const amount = review && suggestion(review)?.quantity
  const releasing = review && holds[key(review)]
  const allowed =
    review &&
    amount &&
    amount <= review.quantity &&
    ops.routes[review.village_id]?.status === 'found' &&
    amount <= (stock.find((i) => i.sku === review.sku)?.available ?? 0)
  const priorityPlan = ops.allocationSummary?.priority

  return (
    <div className="stack">
      <div className="two logistics">
        <section className="panel">
          <div className="panel-head">
            <h2>
              <Boxes />
              Available inventory
            </h2>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Resource</th>
                  <th>On hand</th>
                  <th>Reserved</th>
                  <th>Available</th>
                </tr>
              </thead>
              <tbody>
                {stock.map((i) => (
                  <tr key={i.depot_id + i.sku}>
                    <td>
                      <b>{words(i.sku)}</b>
                      <small>{ops.name(i.depot_id)}</small>
                    </td>
                    <td>{i.on_hand}</td>
                    <td>{i.on_hand - i.available}</td>
                    <td className="teal">{i.available}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="pad muted">
            {!stock.length ? 'No stock records. ' : ''}
            {ops.demands.length
              ? 'Demo holds clear on reload or when switching to Citizen SOS. They cannot dispatch supplies or confirm delivery.'
              : 'Read-only snapshot. Recommendations unavailable.'}
          </p>
        </section>
        <section className="panel">
          <div className="panel-head">
            <h2>
              <Truck />
              Allocation recommendations
            </h2>
            {priorityPlan && ops.allocationSummary && (
              <span className="count">
                Load {priorityPlan.load_used} / {ops.allocationSummary.capacity}
              </span>
            )}
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Destination</th>
                  <th>Requested</th>
                  <th>Allocated</th>
                  <th>Unmet</th>
                  <th>Proposed</th>
                </tr>
              </thead>
              <tbody>
                {ops.demands.map((d) => {
                  const proposed = suggestion(d)?.quantity,
                    held = holds[key(d)] ?? 0,
                    detail = outcome(d)
                  return (
                    <tr key={key(d)}>
                      <td>
                        <b>{ops.name(d.village_id)}</b>
                        <small>
                          {words(d.sku)}
                          {detail?.critical ? ' · Critical review' : ''}
                        </small>
                      </td>
                      <td data-label="Requested">{d.quantity}</td>
                      <td data-label="Allocated">{held}</td>
                      <td data-label="Unmet" className="amber">
                        {d.quantity - held}
                      </td>
                      <td>
                        {proposed ? (
                          <Button size="sm" variant="outline" onClick={() => select(d)}>
                            {held ? 'Release' : 'Review'} {proposed}
                          </Button>
                        ) : (
                          'None'
                        )}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          {!ops.demands.length ? (
            <p className="pad muted">Demand data unavailable.</p>
          ) : (
            ops.allocationSummary && (
              <p className="pad muted">
                Priority policy fills critical demand first within stock and load budget (water pack{' '}
                {ops.allocationSummary.unit_loads.water_pack} units, food box{' '}
                {ops.allocationSummary.unit_loads.food_box} unit). Proposed units require human
                approval.
              </p>
            )
          )}
        </section>
      </div>
      {destination && (
        <div className="selector">
          <label>
            Route destination
            <select value={destination} onChange={(e) => go('logistics', e.target.value)}>
              {ops.villages.map((v) => (
                <option key={v.id} value={v.id}>
                  {v.name}
                </option>
              ))}
            </select>
          </label>
          {altRoute && (
            <Button variant="outline" size="sm" onClick={() => setShowAlt(!showAlt)}>
              {showAlt ? 'Hide alternative route' : 'Overlay alternative route'}
            </Button>
          )}
        </div>
      )}
      <div className="split">
        <RegionMap
          ops={ops}
          destination={destination}
          alternativeRoadIds={showAlt ? altRoute?.road_ids : undefined}
          onSelect={inspect}
        />
        <section className="panel">
          <div className="panel-head">
            <h2>
              <Route />
              Access review
            </h2>
          </div>
          <div className="pad stack">
            {!route ? (
              <p>Route unavailable. No routing data returned.</p>
            ) : route.status === 'unreachable' ? (
              <p className="notice red" role="alert">
                Unreachable destination. Escalate for alternate access review.
              </p>
            ) : (
              <>
                <h3>
                  {[ops.depots[0]?.name ?? 'Depot', ...legs.map((r) => ops.name(r.destination_node_id))].join(' → ')}
                </h3>
                <p className="teal">
                  {(route.distance_m! / 1000).toFixed(2)} km · {legs.length} segments
                  {routeReview?.primary?.weighted_cost != null &&
                    ` · hazard cost ${routeReview.primary.weighted_cost.toFixed(0)}`}
                </p>
                {legs.length > 0 && (
                  <ul className="segments">
                    {legs.map((seg) => (
                      <li key={seg.id}>
                        <span>
                          Road {code(seg.id)} · {ops.name(seg.source_node_id)} →{' '}
                          {ops.name(seg.destination_node_id)}
                        </span>
                        <small>
                          {seg.distance_m} m · {pct(seg.hazard_severity)} hazard
                        </small>
                      </li>
                    ))}
                  </ul>
                )}
                <p className="notice amber">
                  Road condition age unknown. Confirm current access before travel. This suggested route
                  has no safety guarantee.
                </p>
              </>
            )}
            {routeReview && (
              <div className="stack-tight">
                <h3>Alternative path</h3>
                {routeReview.alternative && altLegs ? (
                  <p>
                    {[ops.depots[0]?.name ?? 'Depot', ...altLegs.map((r) => ops.name(r.destination_node_id))].join(
                      ' → ',
                    )}{' '}
                    · {(routeReview.alternative.route.distance_m! / 1000).toFixed(2)} km (cost{' '}
                    {routeReview.alternative.weighted_cost?.toFixed(0)})
                  </p>
                ) : (
                  <small className="muted">
                    No distinct alternative directed path exists under current road closures.
                  </small>
                )}
              </div>
            )}
            {route && (
              <details>
                <summary>Route reasoning</summary>
                {route.reasons.map((r) => (
                  <p key={r}>{r}</p>
                ))}
              </details>
            )}
            <h2>
              <Construction className="amber" />
              Blocked &amp; excluded roads
            </h2>
            {(routeReview?.excluded?.length ? routeReview.excluded : ops.closed.map((r) => ({ road_id: r.id, reason: 'Reported closure' }))).map(
              (ex) => {
                const r = ops.roads.find((road) => road.id === ex.road_id)
                return (
                  <p key={ex.road_id}>
                    <b className="red">{code(ex.road_id)}</b> ·{' '}
                    {r
                      ? ops.name(r.source_node_id) + ' → ' + ops.name(r.destination_node_id)
                      : 'Road segment'}{' '}
                    · <span className="muted">{ex.reason}</span>
                  </p>
                )
              },
            )}
            {!ops.closed.length && !routeReview?.excluded?.length && <p>No recorded closures.</p>}
          </div>
        </section>
      </div>
      {open && <SiteDetail ops={ops} id={open} close={() => inspect('')} />}
      {review && (
        <Sheet
          title={releasing ? 'Release demo allocation' : 'Review allocation'}
          close={() => select(undefined)}
        >
          <div className="pad stack">
            <h3>
              {ops.name(review.village_id)} · {amount} × {words(review.sku)}
            </h3>
            {suggestion(review)?.reasons.map((r) => (
              <p key={r}>{words(r)}</p>
            ))}
            <p className="notice amber">
              This changes only the local exercise. It cannot reserve inventory on the server or send a
              vehicle.
            </p>
            <Button
              disabled={!releasing && !allowed}
              onClick={() => {
                if (releasing || allowed) {
                  setHolds({ ...holds, [key(review)]: releasing ? 0 : amount! })
                  select(undefined)
                }
              }}
            >
              {releasing ? (
                <>
                  <Undo2 />
                  Release demo hold
                </>
              ) : (
                <>
                  <Check />
                  Approve demo hold
                </>
              )}
            </Button>
          </div>
        </Sheet>
      )}
    </div>
  )
}
