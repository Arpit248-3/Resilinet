import { useState } from 'react'
import {
  Activity,
  AlertTriangle,
  Award,
  Boxes,
  Building2,
  HeartPulse,
  Home,
  Radio,
  ShieldAlert,
  Truck,
} from 'lucide-react'
import { Button } from '@/components/ui/button'
import {
  percent,
  readable,
  short,
  uuid,
  type AllocSnapshot,
  type Board,
  type DependencyHealth,
  type Graph,
  type Hazard,
  type MissionSummaryView,
} from '@/types/operations'

export function VolunteerWorkspace({
  actor,
  missions,
  tasks,
  graph,
  hazards,
  disabled,
  onRun,
  requestApi,
  onRefresh,
  onNavigate,
}: {
  actor: string
  missions: MissionSummaryView[]
  tasks: { assignment_id: string }[]
  graph?: Graph
  hazards: Hazard[]
  disabled: boolean
  onRun: (fn: () => Promise<void>) => Promise<void>
  requestApi: <T>(url: string, body?: object, method?: string) => Promise<T>
  onRefresh: () => Promise<void>
  onNavigate?: (hash: string) => void
}) {
  const [roadId, setRoadId] = useState('')
  const [hazardType, setHazardType] = useState('flooding')
  const [severity, setSeverity] = useState(0.7)
  const [description, setDescription] = useState('')
  const [sentId, setSentId] = useState('')

  const edges = graph?.edges ?? []
  const selectedRoadId = roadId || edges[0]?.road_id || ''

  return (
    <div className="stack">
      <p className="notice teal">
        <strong>Community Volunteer Workspace (RBAC-enforced):</strong> Uses your authenticated{' '}
        <code>volunteer</code> / authorized staff session (<code>{short(actor)}</code>). Private citizen SOS
        records and coordinator priority controls remain hidden; all road/condition observations saved here
        are persisted directly in SQLite via <code>POST /hazards/observations</code> for coordinator review.
      </p>

      <div className="ops-two-col">
        <section className="panel pad stack">
          <div className="between flex-wrap gap-2">
            <h2>
              <Radio /> Submit field / welfare / road observation
            </h2>
            <span className="ops-tag purple">Corroborates hazards without auto-closing roads</span>
          </div>
          {edges.length === 0 ? (
            <small className="muted">No mapped corridor roads loaded for this operation.</small>
          ) : (
            <form
              className="stack-tight"
              onSubmit={(e) => {
                e.preventDefault()
                if (!selectedRoadId || !description.trim()) return
                const eid = uuid()
                void onRun(async () => {
                  await requestApi('/hazards/observations', {
                    schema_version: 1,
                    event_id: eid,
                    road_id: selectedRoadId,
                    hazard_type: hazardType,
                    reported_severity: severity,
                    affected_modes: ['car', 'truck'],
                    observed_at: new Date().toISOString(),
                    description: description.trim(),
                    simulation_mode: graph?.simulation_mode ?? false,
                    scenario_id: graph?.scenario_id ?? null,
                  })
                  setDescription('')
                  setSentId(eid)
                  await onRefresh()
                })
              }}
            >
              <label>
                Corridor road segment / zone access
                <select
                  value={selectedRoadId}
                  onChange={(e) => setRoadId(e.target.value)}
                >
                  {edges.map((edge) => (
                    <option key={edge.road_id} value={edge.road_id}>
                      {edge.road_name || short(edge.road_id)} ({edge.distance_m} m)
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Condition type
                <select value={hazardType} onChange={(e) => setHazardType(e.target.value)}>
                  <option value="flooding">Flooding / waterlogging</option>
                  <option value="debris">Debris / fallen tree / blockage</option>
                  <option value="structural">Bridge / structural hazard</option>
                  <option value="utility">Power / communication outage corridor</option>
                </select>
              </label>
              <label>
                Observed severity ({Math.round(severity * 100)}%)
                <input
                  type="range"
                  min={0.1}
                  max={0.95}
                  step={0.05}
                  value={severity}
                  onChange={(e) => setSeverity(Number(e.target.value))}
                />
              </label>
              <label>
                Field observation summary
                <textarea
                  rows={3}
                  required
                  minLength={6}
                  maxLength={500}
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  placeholder="Describe local road, water level, or community welfare observations (fictional exercise data)."
                />
              </label>
              <Button type="submit" disabled={disabled}>
                Record persistent field observation
              </Button>
              {sentId && (
                <small role="status" className="teal">
                  Saved persistent observation {short(sentId)} to SQLite (pending coordinator confirmation).
                </small>
              )}
            </form>
          )}
        </section>

        <section className="panel pad stack">
          <div className="between flex-wrap gap-2">
            <h2>
              <Truck /> Assigned missions &amp; corridor observations
            </h2>
            {onNavigate && (
              <Button type="button" size="sm" variant="outline" onClick={() => onNavigate('#missions')}>
                Open Responder GPS &amp; Delivery
              </Button>
            )}
          </div>
          <small className="muted">
            Assigned tasks visible to your account: <b>{missions.length || tasks.length}</b>
          </small>
          {missions.length === 0 && tasks.length === 0 ? (
            <small className="muted">
              No active missions currently assigned to account {short(actor)}.
            </small>
          ) : (
            missions.map((m) => (
              <div key={m.assignment_id} className="ops-row between flex-wrap gap-2">
                <span>
                  Mission {short(m.assignment_id)} · {readable(m.mission_status)} (route{' '}
                  {m.route_status ?? 'pending'})
                </span>
                <span className="ops-tag teal">v{m.mission_version}</span>
              </div>
            ))
          )}
          <h3>Active corridor hazard feed ({hazards.length})</h3>
          {hazards.length === 0 ? (
            <small className="muted">No corridor hazards recorded yet.</small>
          ) : (
            hazards.slice(0, 6).map((h) => (
              <div key={h.hazard_id} className="ops-row between flex-wrap gap-2">
                <span>
                  {readable(h.hazard_type ?? 'hazard')} · {readable(h.operational_state)}
                </span>
                <span className={`ops-tag ${h.stale ? 'amber' : 'teal'}`}>
                  {h.stale ? 'Stale' : 'Current'}
                </span>
              </div>
            ))
          )}
        </section>
      </div>
    </div>
  )
}

export function NgoReliefWorkspace({
  data,
  allocSnap,
  onNavigate,
}: {
  data: Board
  allocSnap?: AllocSnapshot
  onNavigate: (hash: string) => void
}) {
  const totalUnmet = data.demand.reduce((acc, d) => acc + d.outstanding, 0)
  return (
    <div className="stack">
      <p className="notice amber">
        <strong>Shared Coordinator RBAC View — Single-Tenant Stock Database:</strong> Multi-organization stock
        ownership isolation is not enforced in the current SQLite schema; no separate donor stock pool or
        fictional pledges are fabricated.
      </p>

      <div className="ops-two-col">
        <section className="panel pad stack">
          <div className="between flex-wrap gap-2">
            <h2>
              <Building2 /> Verified unmet relief requirements ({data.demand.length})
            </h2>
            <span className="ops-tag amber">{totalUnmet} total outstanding unit(s)</span>
          </div>
          {data.demand.length === 0 ? (
            <small className="muted">No outstanding incident demand recorded yet.</small>
          ) : (
            data.demand.map((d) => (
              <div key={`${d.incident_id}-${d.resource_id}`} className="ops-row between flex-wrap gap-2">
                <span>
                  Incident {short(d.incident_id)} · Confirmed {d.confirmed} {d.unit} · Outstanding{' '}
                  <b>{d.outstanding}</b> {d.unit}
                </span>
                <span className={`ops-tag ${d.uncommitted > 0 ? 'amber' : 'teal'}`}>
                  Uncommitted: {d.uncommitted}
                </span>
              </div>
            ))
          )}
          {allocSnap && allocSnap.unmet_escalations.length > 0 && (
            <div className="ops-ai-box stack-tight">
              <strong className="amber">Priority shortfall escalations ({allocSnap.unmet_escalations.length})</strong>
              {allocSnap.unmet_escalations.map((esc, idx) => (
                <small key={idx}>
                  {esc.sku ? `${readable(esc.sku)}: ` : ''}
                  {esc.unmet ?? 0} unmet · {esc.recommended_action ?? 'Human review required'}
                </small>
              ))}
            </div>
          )}
        </section>

        <section className="panel pad stack">
          <div className="between flex-wrap gap-2">
            <h2>
              <Boxes /> Current shared depot stock &amp; dispatches
            </h2>
            <Button type="button" size="sm" variant="outline" onClick={() => onNavigate('#logistics')}>
              Open Logistics approval desk
            </Button>
          </div>
          {data.inventory.map((inv) => (
            <div key={`${inv.warehouse_id}-${inv.resource_id}`} className="ops-row stack-tight">
              <b>
                {inv.warehouse} — {inv.resource}
              </b>
              <small className="muted">
                Available: <b>{inv.available}</b> {inv.unit} · Reserved: {inv.reserved} · In transit:{' '}
                {inv.in_transit} · Delivered: {inv.delivered}
              </small>
            </div>
          ))}
        </section>
      </div>
    </div>
  )
}

export function MedicalTriageWorkspace({
  data,
  onNavigate,
}: {
  data: Board
  onNavigate: (hash: string) => void
}) {
  const medReports = data.reports.filter((r) =>
    [...(r.needs ?? []), ...(r.categories ?? [])].some((t) =>
      ['medical', 'injury', 'medicine', 'rescue'].includes(t.toLowerCase()),
    ),
  )
  const medReportIncidentIds = new Set(
    medReports.map((r) => r.incident_id).filter((id): id is string => Boolean(id)),
  )
  const medIncidents = data.incidents.filter((i) => medReportIncidentIds.has(i.incident_id))

  return (
    <div className="stack">
      <p className="notice amber">
        <AlertTriangle /> <strong>Clinical Boundary Disclosure:</strong> AI urgency cues are text heuristics,
        never clinically validated triage. Live hospital bed counts, ambulance availability, and diagnoses do
        not exist in the backend and are not fabricated here.
      </p>

      <div className="ops-two-col">
        <section className="panel pad stack">
          <div className="between flex-wrap gap-2">
            <h2>
              <HeartPulse /> Medical / injury / rescue incidents ({medIncidents.length})
            </h2>
            <Button type="button" size="sm" variant="outline" onClick={() => onNavigate('#incidents')}>
              Full triage desk
            </Button>
          </div>
          {medIncidents.length === 0 ? (
            <small className="muted">No confirmed incidents currently linked to medical-category SOS reports.</small>
          ) : (
            medIncidents.map((inc) => (
              <div key={inc.incident_id} className="ops-row stack-tight">
                <div className="between">
                  <b>
                    Incident {short(inc.incident_id)} · {readable(inc.state)}
                  </b>
                  <span className="ops-tag red">Urgency heuristic {percent(inc.urgency_score)}</span>
                </div>
                <small className="muted">
                  Reported population affected: <b>{inc.estimated_people ?? 'Unknown'}</b> · Linked reports:{' '}
                  {inc.reports}
                </small>
              </div>
            ))
          )}
        </section>

        <section className="panel pad stack">
          <h2>
            <Activity /> Sanitized medical SOS queue ({medReports.length})
          </h2>
          {medReports.length === 0 ? (
            <small className="muted">No SOS reports with medical, injury, medicine, or rescue indicators.</small>
          ) : (
            medReports.map((r) => (
              <div key={r.event_id} className="ops-row stack-tight">
                <div className="between flex-wrap gap-2">
                  <b>
                    Report {short(r.event_id)} · {r.incident_id ? `Incident ${short(r.incident_id)}` : 'Unassigned'}
                  </b>
                  <span className="ops-tag amber">Urgency {percent(r.urgency_score)}</span>
                </div>
                <div className="ops-tags">
                  {[...(r.needs ?? []), ...(r.categories ?? [])].map((tag) => (
                    <span key={tag} className="ops-tag teal">
                      {readable(tag)}
                    </span>
                  ))}
                </div>
                {r.summary && <small className="muted">{r.summary}</small>}
              </div>
            ))
          )}
        </section>
      </div>
    </div>
  )
}

export function ShelterCampWorkspace({
  data,
  onNavigate,
}: {
  data: Board
  onNavigate: (hash: string) => void
}) {
  const shelterReports = data.reports.filter((r) =>
    [...(r.needs ?? []), ...(r.categories ?? [])].some((t) =>
      ['shelter', 'water', 'food'].includes(t.toLowerCase()),
    ),
  )

  return (
    <div className="stack">
      <p className="notice amber">
        <strong>Shelter Scope Disclosure:</strong> Current SQLite backend tracks monitored zones and
        water/food warehouse inventory. Persistent relief-camp occupancy counters and live bed capacities are not
        modeled and are never fabricated.
      </p>

      <div className="ops-two-col">
        <section className="panel pad stack">
          <div className="between flex-wrap gap-2">
            <h2>
              <Home /> Monitored zone coverage ({data.zones.length})
            </h2>
            <Button type="button" size="sm" variant="outline" onClick={() => onNavigate('#silent-zones')}>
              Silent-zone outreach
            </Button>
          </div>
          {data.zones.map((z) => (
            <div key={z.zone_id} className="ops-row between flex-wrap gap-2">
              <span>
                <b>{z.name}</b> · {readable(z.classification ?? 'insufficient_information')}
              </span>
              <span className={`ops-tag ${z.outreach_candidate ? 'purple' : 'teal'}`}>
                {z.outreach_candidate ? 'Silent-zone welfare needed' : `Risk: ${z.estimated_risk ?? 'unknown'}`}
              </span>
            </div>
          ))}
        </section>

        <section className="panel pad stack">
          <h2>
            <Boxes /> Water, food &amp; shelter demand ({shelterReports.length} SOS)
          </h2>
          {data.inventory.map((inv) => (
            <div key={`${inv.warehouse_id}-${inv.resource_id}`} className="ops-row between">
              <span>
                {inv.warehouse} · {inv.resource}
              </span>
              <span className="ops-tag teal">
                {inv.available} {inv.unit} available
              </span>
            </div>
          ))}
          {shelterReports.map((r) => (
            <div key={r.event_id} className="ops-row stack-tight">
              <b>
                SOS {short(r.event_id)} · {r.zone_name ?? 'Zone withheld pending triage'}
              </b>
              {r.summary && <small className="muted">{r.summary}</small>}
            </div>
          ))}
        </section>
      </div>
    </div>
  )
}

export function AdminOversightWorkspace({
  data,
  dependencies,
  onNavigate,
}: {
  data: Board
  dependencies?: DependencyHealth
  onNavigate: (hash: string) => void
}) {
  const c = data.counts
  return (
    <div className="stack">
      <p className="notice teal">
        <strong>Disaster Administration Oversight:</strong> Aggregated readiness, utilization, and
        accountability summary derived directly from SQLite operational counts and{' '}
        <code>/api/health/dependencies</code>.
      </p>

      <div className="ops-three-col">
        <div className="ops-ai-box stack-tight">
          <small className="muted">Intelligence &amp; Triage</small>
          <strong>
            {c.reports} Reports → {c.incidents} Incidents
          </strong>
          <small className="muted">
            {c.high_priority} high priority · {c.pending_jobs} worker job(s) pending ·{' '}
            {c.silent_candidates ?? 0} silent-zone outreach flag(s)
          </small>
        </div>
        <div className="ops-ai-box stack-tight">
          <small className="muted">Supply Utilization &amp; Missions</small>
          <strong>{c.outstanding_assignments} Open Mission(s)</strong>
          <small className="muted">
            {c.deliveries} deliveries ({c.partial} partial, {c.complete} complete) · {c.stale_routes} stale
            route(s)
          </small>
        </div>
        <div className="ops-ai-box stack-tight">
          <small className="muted">Subsystem &amp; Trust Health</small>
          <strong className={dependencies?.ready ? 'teal' : 'amber'}>
            {dependencies ? `${dependencies.status.toUpperCase()} · DB ${dependencies.database}` : 'Checking…'}
          </strong>
          <small className="muted">
            {dependencies
              ? `AI ${dependencies.worker} · Signing ${dependencies.receipt_worker} · Queue ${dependencies.worker_queue}`
              : 'Health snapshot pending'}
          </small>
        </div>
      </div>

      <section className="panel pad stack-tight">
        <h2>
          <Award /> Strategic navigation
        </h2>
        <div className="ops-actions">
          <Button type="button" size="sm" variant="outline" onClick={() => onNavigate('#overview')}>
            Coordinator Cockpit
          </Button>
          <Button type="button" size="sm" variant="outline" onClick={() => onNavigate('#verify')}>
            <ShieldAlert /> Public Receipt Audit
          </Button>
          <Button type="button" size="sm" variant="outline" onClick={() => onNavigate('#simulation')}>
            Simulation Lab &amp; Bengaluru OSM
          </Button>
          <Button type="button" size="sm" variant="outline" onClick={() => onNavigate('#portal')}>
            Multi-Stakeholder Portal &amp; Wireless QR
          </Button>
        </div>
      </section>
    </div>
  )
}
