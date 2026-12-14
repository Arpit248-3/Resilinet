import { useMemo, useState } from 'react'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import {
  AlertTriangle,
  BrainCircuit,
  Download,
  FlaskConical,
  GitCompare,
  Presentation,
  RadioTower,
  RotateCcw,
  Route as RouteIcon,
  ScanText,
  SlidersHorizontal,
} from 'lucide-react'
import { disaster } from '@/api/operational'
import { type Case, type Operations, type RouteReview, type ZoneReview, demo } from '@/api/client'
import type { Route } from '@/api/contracts'
import { EvidenceCenter } from '@/components/EvidenceCenter'
import { GUIDED_STEPS, GuidedDemo } from '@/components/GuidedDemo'
import { SiteDetail } from '@/components/Details'
import { RegionMap } from '@/components/RegionMap'
import { BengaluruOsmPanel } from '@/components/ops/BengaluruOsmPanel'
import { LiveCustomSimulation } from '@/components/ops/LiveCustomSimulation'
import { Button } from '@/components/ui/button'
import simBundle from '@/fixtures/simulation.json'
import { clock, code, pct, words } from '@/lib/utils'

type SimScenario = (typeof simBundle.scenarios)[number]

const OPERATION_GROUPS = [
  {
    group: 'Incidents & evidence',
    ids: ['baseline', 'new_sos_reed', 'new_sos_silt', 'conflicting_evidence'],
  },
  {
    group: 'Connectivity & silent zones',
    ids: ['connectivity_disruption', 'silent_zone_investigation'],
  },
  {
    group: 'Inventory & allocation',
    ids: ['inventory_scarcity', 'tight_load_budget'],
  },
  {
    group: 'Roads & routing',
    ids: ['reopen_road_201', 'close_road_203', 'disconnect_willow', 'crisis_cascade'],
  },
] as const

function toOperations(sc: SimScenario, baseOps: Operations): Operations {
  const s = sc.snapshot
  const sites = [...s.villages, ...s.depots, ...s.shelters]
  const analysisMap = sc.analysis as unknown as Record<string, Operations['cases'][number]['detail']>
  const cases: Case[] = s.reports
    .map((report) => {
      const detail = analysisMap[report.id]
      const assessment = s.assessments.find((a) => a.village_id === report.village_id)?.assessment
      const priority = detail?.priority.score ?? (assessment && assessment.need_priority * 100)
      return {
        ...report,
        locale: report.locale,
        status: report.status as Case['status'],
        detail,
        assessment,
        priority,
        emergency: detail?.priority.emergency_review,
        village: s.villages.find((v) => v.id === report.village_id)!,
      }
    })
    .sort(
      (a, b) => Number(!!b.emergency) - Number(!!a.emergency) || (b.priority ?? -1) - (a.priority ?? -1),
    )

  return {
    ...s,
    reports: cases.map(
      ({ detail: _d, assessment: _a, priority: _p, emergency: _e, village: _v, ...r }) => r,
    ),
    sites,
    cases,
    active: cases.filter((r) => r.status !== 'resolved'),
    zones: sc.zones as unknown as Operations['zones'],
    zoneReviews: sc.zoneReviews as unknown as Record<string, ZoneReview>,
    routeReviews: sc.routeReviews as unknown as Record<string, RouteReview>,
    allocationSummary: baseOps.allocationSummary,
    demands: sc.demands,
    routes: sc.routes as unknown as Record<string, Route>,
    proof: baseOps.proof,
    suggestions: sc.suggestions,
    blockages: sc.blockages,
    closed: s.roads.filter((r) => r.blocked),
    name: (id: string) => sites.find((site) => site.id === id)?.name ?? 'Unknown location',
  }
}

export default function Simulation({
  ops,
  opsToken,
  opsRole,
}: {
  ops: Operations
  opsToken?: string
  opsRole?: string
}) {
  const [tab, setTab] = useState<'lab' | 'bengaluru' | 'live' | 'guided' | 'evidence'>('lab')
  const [scenarioId, setScenarioId] = useState<string>('baseline')
  const [destination, setDestination] = useState<string>(ops.villages[0]?.id ?? '')
  const [showAlt, setShowAlt] = useState<boolean>(true)
  const [inspectSite, setInspectSite] = useState<string>('')
  const [guidedIndex, setGuidedIndex] = useState<number>(0)

  // SOS NLP Lab state
  const [sosExampleId, setSosExampleId] = useState<string>(simBundle.sosExamples[0]?.id ?? '')
  const [customSosText, setCustomSosText] = useState<string>(simBundle.sosExamples[0]?.text ?? '')

  // Preserved Custom Draft Scenario Builder state (for FloodScenario export & operations.spec.ts)
  const [village, setVillage] = useState(ops.villages[0])
  const [inventory, setStock] = useState(ops.inventory)
  const [roads, setRoads] = useState(ops.roads)

  const baseline = simBundle.scenarios[0]
  const activeScenario = useMemo(
    () => simBundle.scenarios.find((s) => s.id === scenarioId) ?? baseline,
    [scenarioId, baseline],
  )
  const simOps = useMemo(() => toOperations(activeScenario, ops), [activeScenario, ops])

  if (!demo || !village) return <p className="state">The lab requires the local flood exercise.</p>

  const activeRouteReview = destination ? simOps.routeReviews[destination] : undefined
  const activeRoute = destination ? simOps.routes[destination] : undefined
  const altRoute = activeRouteReview?.alternative?.route
  const primaryLegs = activeRoute?.road_ids.map((id) => simOps.roads.find((r) => r.id === id)!) ?? []
  const altLegs = altRoute?.road_ids.map((id) => simOps.roads.find((r) => r.id === id)!) ?? []

  const fcfs = activeScenario.allocation.fcfs
  const prio = activeScenario.allocation.priority
  const basePrio = baseline.allocation.priority
  const baseWater = baseline.snapshot.inventory.find((i) => i.sku === 'water_pack')?.on_hand ?? 0
  const curWater = activeScenario.snapshot.inventory.find((i) => i.sku === 'water_pack')?.on_hand ?? 0
  const baseFood = baseline.snapshot.inventory.find((i) => i.sku === 'food_box')?.on_hand ?? 0
  const curFood = activeScenario.snapshot.inventory.find((i) => i.sku === 'food_box')?.on_hand ?? 0

  const comparisonChart = [
    {
      metric: 'Critical %',
      fcfs: Math.round((fcfs.critical.fulfillment_fraction ?? 0) * 100),
      priority: Math.round((prio.critical.fulfillment_fraction ?? 0) * 100),
    },
    {
      metric: 'Overall %',
      fcfs: Math.round((fcfs.overall.fulfillment_fraction ?? 0) * 100),
      priority: Math.round((prio.overall.fulfillment_fraction ?? 0) * 100),
    },
  ]

  const matchingSos = simBundle.sosExamples.find((ex) => ex.text.trim() === customSosText.trim())

  const draftModified =
    village.hazard_severity !== ops.villages.find((v) => v.id === village.id)?.hazard_severity ||
    village.connectivity_estimate !==
      ops.villages.find((v) => v.id === village.id)?.connectivity_estimate ||
    inventory.some((i, idx) => i.on_hand !== ops.inventory[idx]?.on_hand) ||
    roads.some((r, idx) => r.blocked !== ops.roads[idx]?.blocked)

  // Private FloodScenario export draft, separate from Python simulation states.
  const scenario = {
    version: 'flood-v1',
    as_of: ops.as_of,
    villages: ops.villages.map((v) => (v.id === village.id ? village : v)),
    reports: ops.reports,
    inventory,
    depot: ops.depots[0],
    shelter: ops.shelters[0],
    roads,
    blockage_reports: ops.blockages.filter((b) => roads.some((r) => r.id === b.road_id && r.blocked)),
    potential_silent_zone_ids: ops.potential_silent_zones.map((z) => z.village_id),
  }
  const json = JSON.stringify(scenario, null, 2)

  return (
    <div className="stack">
      <div className="between flex-wrap">
        <div className="tab-bar" role="tablist" aria-label="Simulation laboratory sections">
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'lab'}
            className={'btn btn-small ' + (tab === 'lab' ? 'btn-primary' : 'btn-outline')}
            onClick={() => setTab('lab')}
          >
            <FlaskConical /> Interactive Disaster Lab
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'bengaluru'}
            className={'btn btn-small ' + (tab === 'bengaluru' ? 'btn-primary' : 'btn-outline')}
            onClick={() => setTab('bengaluru')}
          >
            <RouteIcon /> Bengaluru OSM Routing
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'guided'}
            className={'btn btn-small ' + (tab === 'guided' ? 'btn-primary' : 'btn-outline')}
            onClick={() => setTab('guided')}
          >
            <Presentation /> Guided Presentation ({GUIDED_STEPS.length} steps)
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'evidence'}
            className={'btn btn-small ' + (tab === 'evidence' ? 'btn-primary' : 'btn-outline')}
            onClick={() => setTab('evidence')}
          >
            <GitCompare /> Experimental Evidence Center
          </button>
          {disaster && (
            <button
              type="button"
              role="tab"
              aria-selected={tab === 'live'}
              className={'btn btn-small ' + (tab === 'live' ? 'btn-primary' : 'btn-outline')}
              onClick={() => setTab('live')}
            >
              <SlidersHorizontal /> Live Python Engine
            </button>
          )}
        </div>
        {tab === 'lab' && scenarioId !== 'baseline' && (
          <Button variant="outline" size="sm" onClick={() => setScenarioId('baseline')}>
            <RotateCcw /> Reset scenario (sim.reset)
          </Button>
        )}
      </div>

      {disaster && (
        <p className="notice teal">
          Isolated simulation sandbox: the 12 recorded Python-engine presets below do not touch or erase
          live database reports. Exercise coordinators can run the Willow Bend drill in Operations.
        </p>
      )}

      {tab === 'guided' && (
        <GuidedDemo
          current={guidedIndex}
          setStep={setGuidedIndex}
          onRunScenario={(id) => {
            setScenarioId(id)
            setTab('lab')
          }}
          onOpenEvidence={() => setTab('evidence')}
        />
      )}

      {tab === 'evidence' && <EvidenceCenter villageName={ops.name} />}

      {tab === 'bengaluru' && <BengaluruOsmPanel />}

      {tab === 'live' && <LiveCustomSimulation opsToken={opsToken} opsRole={opsRole} />}

      {tab === 'lab' && (
        <div className="stack">
          <p className="notice amber">
            <AlertTriangle /> Synthetic simulation lab powered by actual Python{' '}
            <code>FloodSimulation</code>, <code>Phase3Engine</code>, and <code>LocalIntelligence</code>{' '}
            outputs. Never alters citizen outbox reports or live operational state.
          </p>

          <section className="panel">
            <div className="panel-head">
              <h2>
                <FlaskConical />
                Scenario operations (Python-verified)
              </h2>
              <span className="count">{clock(activeScenario.snapshot.as_of)} UTC</span>
            </div>
            <div className="pad stack">
              <div className="sim-groups">
                {OPERATION_GROUPS.map((g) => (
                  <div key={g.group} className="stack-tight">
                    <small className="muted">{g.group}</small>
                    <div className="flex gap-2 flex-wrap">
                      {g.ids.map((id) => {
                        const sc = simBundle.scenarios.find((s) => s.id === id)
                        if (!sc) return null
                        return (
                          <button
                            key={id}
                            type="button"
                            aria-pressed={scenarioId === id}
                            className={
                              'btn btn-small ' + (scenarioId === id ? 'btn-primary' : 'btn-outline')
                            }
                            onClick={() => setScenarioId(id)}
                          >
                            {sc.label.split(' · ')[0]}
                          </button>
                        )
                      })}
                    </div>
                  </div>
                ))}
              </div>
              <div className="meter-card">
                <div className="between flex-wrap">
                  <b>{activeScenario.label}</b>
                  <code className="teal">{activeScenario.python_call}</code>
                </div>
                <small>{activeScenario.summary}</small>
                <small className="muted">
                  Recorded Python FloodSimulation &amp; Phase3Engine export (not live-recomputed) ·
                  Snapshot SHA-256: {activeScenario.snapshot_sha256.slice(0, 16)}… · Capacity budget:{' '}
                  {activeScenario.capacity}
                </small>
              </div>
              <div className="diff-grid">
                <div>
                  <small>Simulated clock</small>
                  <b>
                    {clock(baseline.snapshot.as_of)} → {clock(activeScenario.snapshot.as_of)} UTC
                  </b>
                </div>
                <div>
                  <small>Active SOS / Silent zones</small>
                  <b>
                    {baseline.snapshot.reports.length}→{activeScenario.snapshot.reports.length} SOS ·{' '}
                    {baseline.snapshot.potential_silent_zones.length}→
                    {activeScenario.snapshot.potential_silent_zones.length} silent
                  </b>
                </div>
                <div>
                  <small>Available stock (Water / Food)</small>
                  <b>
                    {baseWater}→{curWater} water · {baseFood}→{curFood} food
                  </b>
                </div>
                <div>
                  <small>Priority critical coverage</small>
                  <b className={prio.critical.unmet > 0 ? 'amber' : 'teal'}>
                    {basePrio.critical.simulated_fulfilled}/{basePrio.critical.demand} →{' '}
                    {prio.critical.simulated_fulfilled}/{prio.critical.demand} (FCFS:{' '}
                    {fcfs.critical.simulated_fulfilled}/{fcfs.critical.demand})
                  </b>
                </div>
                <div>
                  <small>Blocked roads</small>
                  <b>
                    {baseline.snapshot.roads.filter((r) => r.blocked).length} →{' '}
                    {activeScenario.snapshot.roads.filter((r) => r.blocked).length}
                  </b>
                </div>
                <div>
                  <small>Stock conservation</small>
                  <b className="teal">
                    {fcfs.stock_conserved && prio.stock_conserved ? 'Conserved' : 'Check'}
                  </b>
                </div>
              </div>
            </div>
          </section>

          <div className="selector">
            <label>
              Simulated route destination
              <select value={destination} onChange={(e) => setDestination(e.target.value)}>
                {simOps.villages.map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.name}
                  </option>
                ))}
              </select>
            </label>
            {altRoute && (
              <Button variant="outline" size="sm" onClick={() => setShowAlt(!showAlt)}>
                {showAlt ? 'Hide alternative route' : 'Show alternative route'}
              </Button>
            )}
          </div>

          <div className="split">
            <RegionMap
              ops={simOps}
              destination={destination}
              alternativeRoadIds={showAlt ? altRoute?.road_ids : undefined}
              onSelect={setInspectSite}
            />
            <section className="panel">
              <div className="panel-head">
                <h2>
                  <RouteIcon />
                  Recalculated routing
                </h2>
                {activeRoute?.status === 'unreachable' ? (
                  <span className="badge red">
                    <i /> Unreachable
                  </span>
                ) : (
                  <span className="badge teal">
                    <i /> Route found
                  </span>
                )}
              </div>
              <div className="pad stack">
                {!activeRoute || activeRoute.status === 'unreachable' ? (
                  <p className="notice red" role="alert">
                    Destination unreachable under active road closures. Excluded segments listed below;
                    unmet critical demand escalates to human review.
                  </p>
                ) : (
                  <>
                    <h3>
                      {[
                        simOps.depots[0]?.name ?? 'Depot',
                        ...primaryLegs.map((r) => simOps.name(r.destination_node_id)),
                      ].join(' → ')}
                    </h3>
                    <p className="teal">
                      {(activeRoute.distance_m! / 1000).toFixed(2)} km · {primaryLegs.length} segments
                      {activeRouteReview?.primary?.weighted_cost != null &&
                        ` · penalty cost ${activeRouteReview.primary.weighted_cost.toFixed(0)}`}
                    </p>
                  </>
                )}
                {activeRouteReview?.alternative && altLegs.length > 0 && (
                  <div className="meter-card">
                    <div className="between">
                      <b className="blue">Alternative route available</b>
                      <span>
                        {(activeRouteReview.alternative.route.distance_m! / 1000).toFixed(2)} km
                      </span>
                    </div>
                    <small>
                      {[
                        simOps.depots[0]?.name ?? 'Depot',
                        ...altLegs.map((r) => simOps.name(r.destination_node_id)),
                      ].join(' → ')}{' '}
                      · cost {activeRouteReview.alternative.weighted_cost?.toFixed(0)}
                    </small>
                  </div>
                )}
                <div className="stack-tight">
                  <h3>Excluded road segments ({activeRouteReview?.excluded.length ?? 0})</h3>
                  {activeRouteReview?.excluded.map((ex) => {
                    const r = simOps.roads.find((road) => road.id === ex.road_id)
                    return (
                      <p key={ex.road_id}>
                        <b className="red">{code(ex.road_id)}</b> ·{' '}
                        {r
                          ? `${simOps.name(r.source_node_id)} → ${simOps.name(r.destination_node_id)}`
                          : ''}{' '}
                        · <span className="muted">{ex.reason}</span>
                      </p>
                    )
                  })}
                </div>
                {activeRoute?.reasons && (
                  <details>
                    <summary>Route warnings &amp; cost formula</summary>
                    {activeRoute.reasons.map((reason) => (
                      <p key={reason}>{reason}</p>
                    ))}
                  </details>
                )}
              </div>
            </section>
          </div>

          <section className="panel">
            <div className="panel-head">
              <h2>
                <GitCompare />
                FCFS vs Priority allocation comparison
              </h2>
              <span className="count">
                Load {prio.load_used} / {activeScenario.capacity}
              </span>
            </div>
            <div className="pad stack">
              <div className="two">
                <div className="h-44" aria-label="FCFS vs Priority coverage comparison">
                  <ResponsiveContainer width="100%" height="100%" minWidth={0}>
                    <BarChart data={comparisonChart}>
                      <CartesianGrid vertical={false} stroke="#263447" />
                      <XAxis dataKey="metric" tick={{ fontSize: 12, fill: '#c7d5ea' }} />
                      <YAxis
                        domain={[0, 100]}
                        unit="%"
                        tick={{ fontSize: 11, fill: '#abbad1' }}
                        width={40}
                      />
                      <Tooltip
                        contentStyle={{
                          backgroundColor: '#111b2a',
                          borderColor: '#324359',
                          borderRadius: '8px',
                          fontSize: '12px',
                        }}
                      />
                      <Legend wrapperStyle={{ fontSize: '12px' }} />
                      <Bar
                        dataKey="fcfs"
                        name="FCFS %"
                        fill="#ffc065"
                        radius={[4, 4, 0, 0]}
                        isAnimationActive={false}
                      />
                      <Bar
                        dataKey="priority"
                        name="Priority %"
                        fill="#43dfc6"
                        radius={[4, 4, 0, 0]}
                        isAnimationActive={false}
                      />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
                <div className="stack-tight">
                  <div className="meter-card">
                    <div className="between">
                      <b>First-come-first-served (FCFS)</b>
                      <span>
                        Crit {fcfs.critical.simulated_fulfilled}/{fcfs.critical.demand} · All{' '}
                        {fcfs.overall.simulated_fulfilled}/{fcfs.overall.demand}
                      </span>
                    </div>
                    <small>
                      Unmet: {fcfs.overall.unmet} · Load used: {fcfs.load_used}/{activeScenario.capacity}{' '}
                      · Escalations: {fcfs.critical_escalations}
                    </small>
                  </div>
                  <div className="meter-card">
                    <div className="between">
                      <b className="teal">ResiliNet Priority Policy</b>
                      <span className="teal">
                        Crit {prio.critical.simulated_fulfilled}/{prio.critical.demand} · All{' '}
                        {prio.overall.simulated_fulfilled}/{prio.overall.demand}
                      </span>
                    </div>
                    <small>
                      Unmet: {prio.overall.unmet} · Load used: {prio.load_used}/{activeScenario.capacity}{' '}
                      · Escalations: {prio.critical_escalations}
                    </small>
                  </div>
                </div>
              </div>
              <div
                className="table-wrap"
                tabIndex={0}
                role="region"
                aria-label="FCFS vs Priority allocation outcomes"
              >
                <table>
                  <thead>
                    <tr>
                      <th>Destination &amp; SKU</th>
                      <th>Requested</th>
                      <th>FCFS proposed / unmet</th>
                      <th>Priority proposed / unmet</th>
                      <th>Priority decision reasons</th>
                    </tr>
                  </thead>
                  <tbody>
                    {prio.outcomes.map((po) => {
                      const fo = fcfs.outcomes.find(
                        (f) => f.village_id === po.village_id && f.sku === po.sku,
                      )
                      return (
                        <tr key={po.village_id + po.sku}>
                          <td>
                            <b>{simOps.name(po.village_id)}</b>
                            <small>
                              {words(po.sku)}
                              {po.critical ? ' · Critical review' : ''}
                              {po.reachable === false ? ' · Unreachable' : ''}
                            </small>
                          </td>
                          <td>{po.requested}</td>
                          <td>
                            {fo?.proposed ?? 0} /{' '}
                            <span className="amber">{fo?.unmet ?? po.requested}</span>
                          </td>
                          <td>
                            <b className="teal">{po.proposed}</b> /{' '}
                            <span className={po.unmet ? 'amber' : undefined}>{po.unmet}</span>
                          </td>
                          <td className="reason-cell">{po.reasons.join(' ')}</td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          </section>

          <div className="two">
            <section className="panel">
              <div className="panel-head">
                <h2>
                  <RadioTower />
                  Silent-zone &amp; evidence impact
                </h2>
                <span className="count">
                  {activeScenario.snapshot.potential_silent_zones.length} flagged
                </span>
              </div>
              <div className="pad stack">
                {simOps.villages.map((v) => {
                  const z = simOps.zoneReviews[v.id]
                  const ev = (
                    activeScenario.evidenceByVillage as Record<
                      string,
                      { contradictory?: boolean; assessment: { confidence: number; reasons: string[] } }
                    >
                  )[v.id]
                  return (
                    <div key={v.id} className="meter-card">
                      <div className="between">
                        <b>{v.name}</b>
                        <span className={'badge ' + (z?.outreach_candidate ? 'purple' : 'muted')}>
                          <i />
                          {z ? words(z.classification) : 'Monitored'}
                        </span>
                      </div>
                      <small>
                        Hazard {pct(v.hazard_severity)} · Connectivity {pct(v.connectivity_estimate)} ·{' '}
                        {z?.reports_per_1000.toFixed(2) ?? '0.00'} reports/1k
                      </small>
                      {z?.outreach_candidate && <small className="purple">{z.verification_task}</small>}
                      {ev && (
                        <small className={ev.contradictory ? 'amber' : 'teal'}>
                          Evidence confidence: {(ev.assessment.confidence * 100).toFixed(1)}%
                          {ev.contradictory ? ' · Contradiction retained for human review' : ''}
                        </small>
                      )}
                    </div>
                  )
                })}
              </div>
            </section>

            <section className="panel">
              <div className="panel-head">
                <h2>
                  <ScanText />
                  Natural-language SOS inspector
                </h2>
              </div>
              <div className="pad stack">
                <label>
                  Python-verified test report
                  <select
                    value={sosExampleId}
                    onChange={(e) => {
                      const ex = simBundle.sosExamples.find((item) => item.id === e.target.value)
                      setSosExampleId(e.target.value)
                      if (ex) setCustomSosText(ex.text)
                    }}
                  >
                    {simBundle.sosExamples.map((ex) => (
                      <option key={ex.id} value={ex.id}>
                        {ex.title}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Fictional SOS message (en-IN)
                  <textarea
                    rows={3}
                    value={customSosText}
                    onChange={(e) => setCustomSosText(e.target.value)}
                  />
                </label>
                {matchingSos ? (
                  <div className="stack-tight">
                    <div className="flex gap-2 flex-wrap">
                      {matchingSos.sos.analysis.needs.map((n) => (
                        <span key={n} className="badge teal">
                          {words(n)}
                        </span>
                      ))}
                      <span className="badge amber">
                        Urgency cue {(matchingSos.sos.analysis.urgency_signal * 100).toFixed(0)}/100
                      </span>
                      <span className="badge muted">
                        People: {matchingSos.sos.analysis.people_estimate ?? 'Unknown'}
                      </span>
                    </div>
                    {matchingSos.sos.findings.map((f, idx) => (
                      <small key={idx}>
                        <b>
                          {words(f.field)} ({f.status}):
                        </b>{' '}
                        “{f.snippet}” — {f.reason}
                      </small>
                    ))}
                    <small className="muted">
                      <BrainCircuit className="inline mr-1" />
                      TF-IDF classifier:{' '}
                      {matchingSos.classifier.abstention
                        ? `Abstained (${matchingSos.classifier.abstention})`
                        : matchingSos.classifier.labels.join(', ')}
                    </small>
                    {matchingSos.requires_review && (
                      <p className="notice amber">
                        Human review required: {matchingSos.review_reasons.join('; ')}
                      </p>
                    )}
                  </div>
                ) : (
                  <p className="notice amber">
                    Pending backend integration: live arbitrary SOS text extraction requires{' '}
                    <code>LocalIntelligence.analyze_sos</code> / <code>review_sos</code> HTTP adapter in{' '}
                    <code>backend/</code>. Choose a Python-verified message above to inspect real engine
                    output without duplicating NLP logic in JavaScript.
                  </p>
                )}
              </div>
            </section>
          </div>

          <section className="panel">
            <div className="panel-head">
              <h2>
                <BrainCircuit />
                Deterministic operational briefing
              </h2>
              <span className="count">{clock(activeScenario.briefing.generated_at)} UTC</span>
            </div>
            <div className="pad stack">
              <p>
                <b>{activeScenario.briefing.headline}</b>
              </p>
              <p>{activeScenario.briefing.allocation_summary}</p>
              {(activeScenario.briefing.critical_alerts.length > 0 ||
                activeScenario.briefing.silent_zone_actions.length > 0 ||
                activeScenario.briefing.routing_alerts.length > 0 ||
                activeScenario.briefing.evidence_warnings.length > 0) && (
                <ul className="stack-tight">
                  {[
                    ...activeScenario.briefing.critical_alerts,
                    ...activeScenario.briefing.silent_zone_actions,
                    ...activeScenario.briefing.routing_alerts,
                    ...activeScenario.briefing.evidence_warnings,
                  ].map((line, i) => (
                    <li key={i}>{line}</li>
                  ))}
                </ul>
              )}
              <small className="muted">
                Generated directly from verified Python engine structures (no generative LLM).{' '}
                {activeScenario.briefing.caveats.join(' ')}
              </small>
            </div>
          </section>

          <div className="two">
            <section className="panel">
              <div className="panel-head">
                <h2>
                  <SlidersHorizontal />
                  Exercise inputs (custom draft)
                </h2>
              </div>
              <div className="pad stack">
                <label>
                  Target area
                  <select
                    value={village.id}
                    onChange={(e) => setVillage(ops.villages.find((v) => v.id === e.target.value)!)}
                  >
                    {ops.villages.map((v) => (
                      <option value={v.id} key={v.id}>
                        {v.name}
                      </option>
                    ))}
                  </select>
                </label>
                <small>Choosing another area resets the previous area's estimates.</small>
                {(['hazard_severity', 'connectivity_estimate'] as const).map((field) => (
                  <label key={field}>
                    {words(field)} · {pct(village[field])}
                    <input
                      type="range"
                      min={0}
                      max={100}
                      value={Math.round(village[field] * 100)}
                      onChange={(e) => setVillage({ ...village, [field]: Number(e.target.value) / 100 })}
                    />
                  </label>
                ))}
                {inventory.map((i, index) => (
                  <label key={i.sku}>
                    {words(i.sku)} · {i.on_hand} on hand
                    <input
                      type="range"
                      min={i.reserved}
                      max={ops.inventory[index].on_hand}
                      value={i.on_hand}
                      onChange={(e) =>
                        setStock(
                          inventory.map((row) =>
                            row === i ? { ...i, on_hand: Number(e.target.value) } : row,
                          ),
                        )
                      }
                    />
                  </label>
                ))}
              </div>
            </section>
            <section className="panel">
              <div className="panel-head">
                <h2>
                  <FlaskConical />
                  Road closures (custom draft)
                </h2>
                <span className="count">{roads.filter((r) => r.blocked).length}</span>
              </div>
              <div className="pad stack">
                {roads.map((r) => (
                  <label className="flex gap-3 items-center" key={r.id}>
                    <input
                      type="checkbox"
                      checked={r.blocked}
                      onChange={() =>
                        setRoads(roads.map((row) => (row === r ? { ...r, blocked: !r.blocked } : row)))
                      }
                    />
                    {code(r.id)} · {ops.name(r.source_node_id)} → {ops.name(r.destination_node_id)}
                  </label>
                ))}
              </div>
            </section>
          </div>
          {draftModified && (
            <p className="notice amber">
              Custom draft recalculation is pending backend integration (requires{' '}
              <code>Phase3Engine.recommend_allocations</code> and <code>calculate_route</code> adapters
              in <code>backend/</code>). Export the closed <code>FloodScenario</code> JSON below to
              replay this exact draft in Python, or select any Python-verified scenario operation above.
            </p>
          )}
          <div className="flex gap-3 flex-wrap">
            <Button
              variant="outline"
              onClick={() => {
                setVillage(ops.villages[0])
                setStock(ops.inventory)
                setRoads(ops.roads)
              }}
            >
              <RotateCcw />
              Reset draft
            </Button>
            <a
              className="btn btn-primary btn-normal inline-flex font-semibold items-center gap-2"
              href={'data:application/json;charset=utf-8,' + encodeURIComponent(json)}
              download="flood-v1-draft.json"
            >
              <Download />
              Export draft
            </a>
          </div>
          <details className="panel pad">
            <summary>Scenario JSON</summary>
            <pre>{json}</pre>
          </details>
        </div>
      )}
      {inspectSite && <SiteDetail ops={simOps} id={inspectSite} close={() => setInspectSite('')} />}
    </div>
  )
}
