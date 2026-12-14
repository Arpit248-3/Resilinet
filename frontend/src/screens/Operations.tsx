import { useEffect, useState, type FormEvent } from 'react'
import { z } from 'zod'
import { Activity, Boxes, Route, ShieldCheck, RefreshCw, Radio, Truck } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { disaster, exerciseMode, request, RequestError, scopePath as base } from '@/api/operational'
import { localDeliveries, recordDelivery, transmit } from '@/api/fieldDelivery'
import './operations.css'

const id = z.uuid(),
  score = z.number().min(0).max(1).nullable(),
  count = z.int().nonnegative()
const snapshot = z.object({
  schema_version: z.literal(1),
  disaster_id: z.literal(disaster),
  as_of: z.iso.datetime({ offset: true }),
  counts: z.record(z.string(), count),
  signatures: z.record(z.string(), count),
  volunteers: z.array(id),
  inventory: z.array(
    z.object({
      resource_id: id,
      warehouse_id: id,
      warehouse: z.string(),
      resource: z.string(),
      unit: z.string(),
      reserved: count,
      on_hand: count,
      in_transit: count,
      available: count,
      delivered: count,
    }),
  ),
  reports: z.array(
    z.object({
      event_id: id,
      link_version: count,
      incident_id: id.nullable(),
      processing: z.string(),
      late: z.boolean(),
      urgency_score: score,
      confidence_score: score,
    }),
  ),
  incidents: z.array(
    z.object({
      version: count,
      incident_id: id,
      state: z.string(),
      reports: count,
      urgency_score: score,
      priority_score: score,
      confidence_score: score,
      estimated_people: count.nullable(),
      stale: z.boolean(),
    }),
  ),
  demand: z.array(
    z.object({
      incident_id: id,
      resource_id: id,
      unit: z.string(),
      confirmed: count,
      outstanding: count,
      uncommitted: count,
    }),
  ),
  zones: z.array(
    z.object({
      zone_id: id,
      name: z.string(),
      classification: z.string().nullable(),
      observed_at: z.string().nullable(),
      estimated_risk: z.string().nullable(),
      outreach_candidate: z.boolean().nullable(),
      freshness: z.string().nullable(),
    }),
  ),
  tasks: z.array(
    z.object({ assignment_id: id, lifecycle_status: z.string(), route: z.string().nullable() }),
  ),
  deliveries: z.array(
    z.object({
      delivery_id: id,
      record_status: z.string(),
      receipt_id: id.nullable(),
      signature_status: z.string(),
      evidence_status: z.string(),
    }),
  ),
})
type Board = z.infer<typeof snapshot>
type Session = { token: string; role: string; actor: string; expires: string; inventory: boolean }
type Plan = {
  plan_id: string
  version: number
  items: { quantity: number; unit: string; incident_id: string }[]
}
type Task = {
  assignment_id: string
  version: number
  lifecycle_status: string
  items: {
    unit: string
    resource_id: string
    reserved_qty: number
    in_transit_qty: number
    delivered_qty: number
  }[]
}
type Road = {
  status: string
  distance_m: number | null
  road_ids: string[]
  calculated_at: string
  requires_manual_review: boolean
}
type Graph = {
  nodes: { node_id: string; name: string; kind: string }[]
  simulation_mode: boolean
  scenario_id: string | null
}
type Hazard = {
  hazard_id: string
  road_id: string
  operational_state: string
  version: number
  stale: boolean
}
type Receipt = { receipt: { items: { quantity: number }[] }; signature_b64: string }
type Pending = Awaited<ReturnType<typeof localDeliveries>>
const uuid = () => crypto.randomUUID()
const cmd = (expected_version: number) => ({ schema_version: 1, request_id: uuid(), expected_version })
const percent = (v: number | null) => (v === null ? 'Unknown' : Math.round(100 * v) + '%')
const short = (key: string) => key.slice(0, 8)
const readable = (v: string) => v.replaceAll('_', ' ')
const detail = (e: unknown) =>
  e instanceof RequestError
    ? 'HTTP ' + e.status + ' · ' + readable(e.message)
    : e instanceof z.ZodError
      ? 'Response failed validation'
      : e instanceof Error
        ? e.message
        : 'Request failed'

export default function Operations({ online }: { online: boolean }) {
  const [session, set] = useState<Session>()
  const [error, fail] = useState('')
  const [busy, wait] = useState(false)
  useEffect(() => {
    if (!session) return
    const handle = setTimeout(
      () => {
        set(undefined)
        fail('Session expired. Sign in again.')
      },
      Math.max(0, Date.parse(session.expires) - Date.now()),
    )
    return () => clearTimeout(handle)
  }, [session])
  async function login(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const form = new FormData(e.currentTarget)
    wait(true)
    fail('')
    try {
      const { access_token, expires_at } = z
        .object({ access_token: z.string(), expires_at: z.iso.datetime({ offset: true }) })
        .parse(
          await request('/api/auth/login', '', {
            username: form.get('username'),
            password: form.get('password'),
          }),
        )
      const roles = z
        .array(z.object({ disaster_id: id, role: z.string(), inventory_write: z.boolean() }))
        .parse(await request('/api/me/operations', access_token))
      const scope = roles.find((x) => x.disaster_id === disaster)
      if (!scope || !['coordinator', 'volunteer'].includes(scope.role))
        throw Error('Staff access required for this operation')
      // This is only an IndexedDB partition key. The API authenticates every request.
      const actor = id.parse(
        JSON.parse(atob(access_token.split('.')[1].replaceAll('-', '+').replaceAll('_', '/'))).sub,
      )
      set({
        token: access_token,
        actor,
        expires: expires_at,
        role: scope.role,
        inventory: scope.inventory_write,
      })
    } catch (e) {
      fail(detail(e))
    } finally {
      wait(false)
    }
  }
  async function logout() {
    set(undefined)
    if (session)
      try {
        await request('/api/auth/logout', session.token, undefined, 'POST')
      } catch {
        fail('Signed out locally. Server revocation could not be confirmed.')
      }
  }
  return (
    <div className="workspace stack ops">
      <div className="between flex-wrap gap-3">
        <div>
          <small className="teal">
            {exerciseMode ? 'SYNTHETIC FLOOD DRILL' : 'RESPONSE OPERATIONS'} · {short(disaster)}
          </small>
          <h1>
            {session
              ? session.role === 'coordinator'
                ? 'Response overview'
                : 'My assignments'
              : 'Response operations'}
          </h1>
        </div>
        <div className="ops-actions">
          <a className="teal" href="#citizen">
            Guest SOS
          </a>
          {session && (
            <Button variant="outline" onClick={logout}>
              Sign out
            </Button>
          )}
        </div>
      </div>
      {error && (
        <p role="alert" className="notice amber">
          {error}
        </p>
      )}
      {!session ? (
        <form onSubmit={login} className="panel pad stack ops-login">
          <h2>
            <ShieldCheck /> Staff sign-in
          </h2>
          <p className="muted">
            Use your coordinator or volunteer account. Guests can report an emergency without signing in.
          </p>
          <label>
            Username
            <input required name="username" autoComplete="username" />
          </label>
          <label>
            Password
            <input required name="password" type="password" autoComplete="current-password" />
          </label>
          <Button type="submit" disabled={!online || busy}>
            Sign in
          </Button>
        </form>
      ) : (
        <Desk session={session} online={online} />
      )}
    </div>
  )
}

function Desk({ session, online }: { session: Session; online: boolean }) {
  const { token, role, actor } = session
  const coordinator = role === 'coordinator'
  const [data, show] = useState<Board>()
  const [plan, propose] = useState<Plan>()
  const [volunteer, assign] = useState('')
  const [tasks, list] = useState<{ assignment_id: string }[]>([])
  const [task, select] = useState<Task>()
  const [route, routeTo] = useState<Road>()
  const [graph, map] = useState<Graph>()
  const [hazards, flag] = useState<Hazard[]>([])
  const [pending, queue] = useState<Pending>([])
  const [amount, enter] = useState('')
  const [message, notify] = useState('')
  const [error, fail] = useState('')
  const [busy, wait] = useState(false)
  const [offset, page] = useState(0)
  const [receipt, setReceipt] = useState<Receipt>()
  const [verification, verified] = useState('')
  const [asOf, stamp] = useState('')
  const get = <T,>(url: string, body?: object, method?: string) =>
    request<T>(base + url, token, body, method)
  async function run(fn: () => Promise<void>) {
    if (busy) return
    wait(true)
    fail('')
    notify('')
    try {
      await fn()
    } catch (e) {
      fail(detail(e))
    } finally {
      wait(false)
    }
  }
  async function loadTask(aid: string) {
    const next = await get<Task>('/assignments/' + aid)
    select(next)
    routeTo(undefined)
    try {
      routeTo(await get<Road>('/assignments/' + aid + '/route'))
    } catch (e) {
      if (!(e instanceof RequestError && e.status === 404)) throw e
    }
    stamp(new Date().toISOString())
  }
  async function refresh(aid = task?.assignment_id, start = offset) {
    if (coordinator) {
      const current = snapshot.parse(
        await request('/api/dashboard?disaster_id=' + disaster + '&offset=' + start, token),
      )
      show(current)
      page(start)
      stamp(current.as_of)
      map(await get<Graph>('/roads/graph'))
      flag(await get<Hazard[]>('/hazards'))
      if (aid) await loadTask(aid)
    } else {
      const mine = await get<{ assignment_id: string }[]>('/records/assignments')
      list(mine)
      if (mine.length)
        await loadTask(mine.find((x) => x.assignment_id === aid)?.assignment_id ?? mine[0].assignment_id)
      else {
        select(undefined)
        routeTo(undefined)
      }
      queue(await localDeliveries(actor))
    }
  }
  useEffect(() => {
    if (online) void run(async () => refresh())
  }, [online])
  const root = '/assignments/' + task?.assignment_id
  const from = graph?.nodes.find((n) => ['depot', 'warehouse'].includes(n.kind))
  const to = graph?.nodes.find((n) => n.kind === 'village')
  async function calculate() {
    if (!task || !from || !to) return
    if (!route)
      await get(
        root + '/route-target',
        {
          ...cmd(task.version),
          from_node_id: from.node_id,
          to_node_id: to.node_id,
          transport_mode: 'car',
        },
        'PUT',
      )
    await get(root + '/route/calculate', { schema_version: 1, request_id: uuid() })
    await refresh()
  }
  async function block() {
    if (!route || !graph) return
    await get('/hazards/observations', {
      schema_version: 1,
      event_id: uuid(),
      road_id: route.road_ids[0],
      hazard_type: 'flooding',
      reported_severity: 0.95,
      affected_modes: ['car'],
      observed_at: new Date().toISOString(),
      description: 'Exercise observation of deep floodwater',
      simulation_mode: graph.simulation_mode,
      scenario_id: graph.scenario_id,
    })
    await refresh()
  }
  async function check(r: Receipt) {
    const result = z
      .object({
        cryptographic_valid: z.boolean(),
        trusted_issuer: z.boolean(),
        record_status: z.string(),
        physical_delivery_confirmed: z.boolean(),
      })
      .parse(
        await request('/api/receipts/verify', '', {
          schema_version: 1,
          receipt: r.receipt,
          signature_b64: r.signature_b64,
        }),
      )
    verified(
      (result.cryptographic_valid && result.trusted_issuer
        ? 'Signature verified'
        : 'Signature rejected') +
        ' · ' +
        readable(result.record_status) +
        ' · ' +
        (result.physical_delivery_confirmed
          ? 'Independent evidence verified'
          : 'Physical handoff unconfirmed'),
    )
  }
  const metric = data?.counts
  const stock = data?.inventory[0]
  const owner = volunteer || data?.volunteers[0]
  const lines = task?.items ?? []
  const disabled = !online || busy
  return (
    <>
      <div className="between flex-wrap gap-2">
        <small className={online ? 'muted' : 'amber'}>
          {online ? 'Last retrieved' : 'Offline · Last known only. Stock and routes may have changed'} ·{' '}
          {data?.as_of || asOf || 'Awaiting data'}
        </small>
        <Button variant="outline" disabled={disabled} onClick={() => run(() => refresh())}>
          <RefreshCw />
          Refresh
        </Button>
      </div>
      {error && (
        <p className="notice amber" role="alert">
          {error}
        </p>
      )}
      {message && (
        <p className="notice teal" role="status">
          {message}
        </p>
      )}
      {data && metric && (
        <>
          <div className="ops-metrics">
            {Object.entries({
              Reports: metric.reports,
              Incidents: metric.incidents,
              'Jobs pending': metric.pending_jobs,
              'High priority': metric.high_priority,
              'Open assignments': metric.outstanding_assignments,
              'Stale routes': metric.stale_routes,
            }).map(([k, v]) => (
              <div className="panel" key={k}>
                <small>{k}</small>
                <strong>{v}</strong>
              </div>
            ))}
          </div>
          <div className="ops-grid">
            <section className="panel pad stack">
              <h2>
                <Activity /> Incident review
              </h2>
              {data.incidents.map((i) => (
                <div className="ops-row" key={i.incident_id}>
                  <b>
                    {short(i.incident_id)} · {readable(i.state)} · {i.reports} reports
                  </b>
                  <p>
                    Urgency {percent(i.urgency_score)} · Confidence {percent(i.confidence_score)} ·
                    Priority {percent(i.priority_score)}
                  </p>
                  <small>
                    Estimated people · {i.estimated_people ?? 'Unknown'}{' '}
                    {i.stale && '· Reassessment required'}
                  </small>
                  {stock && i.state === 'reported' && (
                    <details>
                      <summary>Review needs</summary>
                      <form
                        className="stack"
                        onSubmit={(event) => {
                          event.preventDefault()
                          const form = new FormData(event.currentTarget)
                          void run(async () => {
                            const result = await get<{ version: number }>(
                              '/incidents/' + i.incident_id + '/state',
                              {
                                ...cmd(i.version),
                                state: 'response_pending',
                                reason: 'assessment',
                                needs: [
                                  {
                                    resource_id: stock.resource_id,
                                    unit: stock.unit,
                                    quantity: Number(form.get('quantity')),
                                  },
                                ],
                              },
                              'PUT',
                            )
                            try {
                              await get('/incidents/' + i.incident_id + '/override', {
                                ...cmd(result.version),
                                zone_id: form.get('zone'),
                                priority_score: Number(form.get('priority')) / 100,
                                confidence_score: i.confidence_score,
                                urgency_score: i.urgency_score,
                                reason: form.get('reason'),
                                emergency_review: (i.urgency_score ?? 0) >= 0.8,
                              })
                            } finally {
                              await refresh()
                            }
                          })
                        }}
                      >
                        <label>
                          Zone
                          <select name="zone" required>
                            {data.zones.map((z) => (
                              <option key={z.zone_id} value={z.zone_id}>
                                {z.name}
                              </option>
                            ))}
                          </select>
                        </label>
                        <label>
                          Confirmed {stock.resource} ({stock.unit})
                          <input type="number" required min="1" name="quantity" />
                        </label>
                        <label>
                          Reviewed priority (%)
                          <input type="number" required min="0" max="100" name="priority" />
                        </label>
                        <label>
                          Review reason
                          <input name="reason" minLength={3} required />
                        </label>
                        <Button type="submit" disabled={disabled}>
                          Confirm needs and priority
                        </Button>
                      </form>
                    </details>
                  )}
                </div>
              ))}
              <details>
                <summary>Report evidence ({data.reports.length})</summary>
                {data.reports.map((r) => (
                  <div key={r.event_id} className="ops-row">
                    <b>
                      {short(r.event_id)} · {r.processing} {r.late && '· Delayed'}
                    </b>
                    <p>
                      Urgency {percent(r.urgency_score)} · Confidence {percent(r.confidence_score)}
                    </p>
                    <small>{r.incident_id ? 'Linked to ' + short(r.incident_id) : 'Unassigned'}</small>
                    {!r.incident_id && (
                      <div className="ops-actions">
                        <Button
                          disabled={disabled}
                          onClick={() =>
                            run(async () => {
                              await get(
                                '/reports/' + r.event_id + '/incident',
                                {
                                  schema_version: 1,
                                  change_id: uuid(),
                                  incident_id: uuid(),
                                  create_incident: true,
                                  expected_version: r.link_version,
                                },
                                'PUT',
                              )
                              await refresh()
                            })
                          }
                        >
                          Create incident
                        </Button>
                        {data.incidents.map((i) => (
                          <Button
                            key={i.incident_id}
                            variant="outline"
                            disabled={disabled}
                            onClick={() =>
                              run(async () => {
                                await get(
                                  '/reports/' + r.event_id + '/incident',
                                  {
                                    schema_version: 1,
                                    change_id: uuid(),
                                    incident_id: i.incident_id,
                                    expected_version: r.link_version,
                                  },
                                  'PUT',
                                )
                                await refresh()
                              })
                            }
                          >
                            Link to {short(i.incident_id)}
                          </Button>
                        ))}
                      </div>
                    )}
                  </div>
                ))}
              </details>
            </section>
            <section className="panel pad stack">
              <h2>
                <Radio /> Silent-zone review
              </h2>
              {data.zones.map((z) => (
                <div key={z.name} className="ops-row">
                  <b className={z.outreach_candidate ? 'amber' : ''}>
                    {z.name} ·{' '}
                    {z.outreach_candidate ? 'Investigate' : readable(z.classification ?? 'Unknown')}
                  </b>
                  <p>
                    Estimated risk · {z.estimated_risk ?? 'Unknown'} · {z.freshness ?? 'Unassessed'}
                    {z.observed_at && (
                      <small className="block">
                        As assessed · {new Date(z.observed_at).toLocaleString()}
                      </small>
                    )}
                  </p>
                </div>
              ))}
              <Button
                variant="outline"
                disabled={disabled}
                onClick={() =>
                  run(async () => {
                    await get('/zones/assess', { schema_version: 1 })
                    await refresh()
                  })
                }
              >
                Reassess zones
              </Button>
            </section>
            <section className="panel pad stack">
              <h2>
                <Boxes /> Supply and demand
              </h2>
              {data.inventory.map((i, n) => (
                <div key={n} className="ops-row">
                  <b>
                    {i.warehouse} · {i.resource} ({i.unit})
                  </b>
                  <p>
                    On hand {i.on_hand} · Available {i.available} · Reserved {i.reserved}
                  </p>
                  <p>
                    In transit {i.in_transit} · Delivered {i.delivered}
                  </p>
                </div>
              ))}
              {data.demand.map((d) => (
                <div key={d.incident_id + d.resource_id}>
                  <small>
                    Confirmed need · {short(d.incident_id)} · {d.unit}
                  </small>
                  <p>
                    Confirmed {d.confirmed} · Outstanding {d.outstanding} · Uncommitted {d.uncommitted}
                  </p>
                </div>
              ))}
              {session.inventory && stock && (
                <Button
                  disabled={disabled}
                  onClick={() =>
                    run(async () => {
                      const result = await get<Plan>('/allocations/propose', {
                        schema_version: 1,
                        plan_id: uuid(),
                        warehouse_id: stock.warehouse_id,
                      })
                      propose(result)
                      await refresh()
                    })
                  }
                >
                  Recommend allocation
                </Button>
              )}
              {plan && (
                <div className="stack">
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
                        run(async () => {
                          const result = await get<{ version: number }>(
                            '/plans/' + plan.plan_id + '/approve',
                            cmd(plan.version),
                          )
                          propose({ ...plan, version: result.version })
                          await refresh()
                        })
                      }
                    >
                      Approve plan
                    </Button>
                  ) : (
                    <>
                      <label>
                        Volunteer
                        <select value={owner} onChange={(e) => assign(e.target.value)}>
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
                          run(async () => {
                            const result = await get<{ assignment_ids: string[] }>(
                              '/plans/' + plan.plan_id + '/execute',
                              { ...cmd(plan.version), volunteer_id: owner },
                            )
                            propose(undefined)
                            await refresh(result.assignment_ids[0])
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
                <Truck /> Assignments
              </h2>
              <p>
                {metric.partial} partial · {metric.complete} complete · {metric.reconcile_assignments}{' '}
                need reconciliation
              </p>
              {data.tasks.map((t) => (
                <Button
                  key={t.assignment_id}
                  variant="outline"
                  disabled={disabled}
                  onClick={() => run(() => loadTask(t.assignment_id))}
                >
                  {short(t.assignment_id)} · {readable(t.lifecycle_status)} ·{' '}
                  {readable(t.route ?? 'Unrouted')}
                </Button>
              ))}
              <Button
                variant="outline"
                disabled={disabled}
                onClick={() =>
                  run(async () => {
                    const result = await get<{
                      total: number
                      checked_receipts: number
                      discrepancies: { code: string }[]
                    }>('/reconciliation')
                    notify(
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
            </section>
          </div>
          <div className="ops-actions">
            <Button
              disabled={disabled || !offset}
              variant="outline"
              onClick={() => run(() => refresh(undefined, offset - 25))}
            >
              Previous
            </Button>
            <small>Page {offset / 25 + 1} · Totals cover the full operation</small>
            <Button
              disabled={
                disabled || !Object.values(data).some((v) => Array.isArray(v) && v.length === 25)
              }
              variant="outline"
              onClick={() => run(() => refresh(undefined, offset + 25))}
            >
              Next
            </Button>
          </div>
        </>
      )}
      {!coordinator && (
        <div className="ops-actions">
          {tasks.map((t) => (
            <Button
              key={t.assignment_id}
              variant="outline"
              disabled={disabled}
              onClick={() => run(() => loadTask(t.assignment_id))}
            >
              {short(t.assignment_id)}
            </Button>
          ))}
        </div>
      )}
      {task && (
        <section className="panel pad stack">
          <h2>
            <Route /> Assignment {short(task.assignment_id)} · {readable(task.lifecycle_status)}
          </h2>
          {lines.map((l) => (
            <p key={l.resource_id}>
              {l.unit} · Reserved {l.reserved_qty} · In transit {l.in_transit_qty} · Delivered{' '}
              {l.delivered_qty}
            </p>
          ))}
          {route && (
            <p className={route.status === 'feasible' && online ? 'teal' : 'amber'}>
              Route · {readable(route.status)}{' '}
              {route.status === 'feasible' &&
                route.distance_m !== null &&
                '· ' + route.distance_m + ' m'}{' '}
              {route.requires_manual_review && '· Manual review required'} · {route.calculated_at}
            </p>
          )}
          {coordinator ? (
            <>
              <div className="ops-actions">
                <Button disabled={disabled || !from || !to} onClick={() => run(calculate)}>
                  {route ? 'Recalculate route' : 'Calculate route'} · {from?.name} to {to?.name}
                </Button>
                {exerciseMode && graph?.simulation_mode && route?.status === 'feasible' && (
                  <Button variant="outline" disabled={disabled} onClick={() => run(block)}>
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
                        run(async () => {
                          await get('/hazards/' + h.hazard_id + '/decision', {
                            ...cmd(h.version),
                            decision: 'cleared',
                            effective_severity: 0,
                            blocked_modes: [],
                            reason: 'Exercise field inspection confirmed clearance',
                          })
                          await refresh()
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
                      run(async () => {
                        await get(root + '/pickup', cmd(task.version))
                        await refresh()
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
                      run(async () => {
                        await get(root + '/dispatch', {
                          ...cmd(task.version),
                          require_verified_route: true,
                        })
                        await refresh()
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
                      void run(async () => {
                        await recordDelivery(actor, task.assignment_id, task.version, {
                          resource_id: l.resource_id,
                          unit: l.unit,
                          quantity: Number(amount),
                        })
                        queue(await localDeliveries(actor))
                        enter('')
                        notify('Saved on this device · Synchronization required')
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
                        onChange={(e) => enter(e.target.value)}
                      />
                    </label>
                    <Button type="submit" disabled={busy}>
                      Save delivery
                    </Button>
                  </form>
                ))}
            </>
          )}
        </section>
      )}
      {!coordinator &&
        pending.map((row) => (
          <div className="panel pad ops-actions" key={row.event.event_id}>
            <span>
              {short(row.event.assignment_id)} · {row.event.items[0].quantity} {row.event.items[0].unit}{' '}
              · {row.state}
            </span>
            <Button
              disabled={disabled || row.state === 'review'}
              onClick={() =>
                run(async () => {
                  try {
                    await transmit(token, actor, row)
                    await refresh()
                  } finally {
                    queue(await localDeliveries(actor))
                  }
                })
              }
            >
              {row.state === 'confirmed' ? 'Retry delivery' : 'Sync delivery'}
            </Button>
          </div>
        ))}
      {data && (
        <section className="panel pad stack">
          <h2>
            <ShieldCheck /> Delivery records
          </h2>
          <p>
            {metric?.deliveries} current · {data.signatures.signature_pending ?? 0} awaiting signature ·{' '}
            {data.signatures.signing_failed ?? 0} failed · {metric?.reconcile_deliveries} need review
          </p>
          {data.deliveries.map((d) => (
            <div key={d.delivery_id} className="ops-actions">
              <span>
                {short(d.delivery_id)} · {d.record_status} · {readable(d.signature_status)} · Evidence{' '}
                {readable(d.evidence_status)}
              </span>
              {d.receipt_id && (
                <Button
                  variant="outline"
                  disabled={disabled}
                  onClick={() =>
                    run(async () => {
                      const r = await get<Receipt>('/receipts/' + d.receipt_id)
                      setReceipt(r)
                      verified('')
                      await check(r)
                    })
                  }
                >
                  Verify receipt
                </Button>
              )}
            </div>
          ))}
          {verification && <p role="status">{verification}</p>}
          {receipt && exerciseMode && (
            <Button
              variant="outline"
              disabled={disabled}
              onClick={() =>
                run(async () => {
                  const copy = structuredClone(receipt)
                  copy.receipt.items[0].quantity += 1
                  await check(copy)
                })
              }
            >
              Test altered quantity
            </Button>
          )}
        </section>
      )}
    </>
  )
}
