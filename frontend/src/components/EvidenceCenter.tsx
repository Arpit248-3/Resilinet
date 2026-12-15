import { useState } from 'react'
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
import { AlertTriangle, CheckCircle2, FlaskConical, Gauge, Scale, ShieldCheck } from 'lucide-react'
import evidenceBundle from '@/fixtures/evidence.json'
import { code, words } from '@/lib/utils'

type EvidenceBundle = typeof evidenceBundle
type Comparison = EvidenceBundle['comparisons'][number]

const SCENARIO_LABELS: Record<string, string> = {
  sufficient: 'Sufficient supply',
  scarce: 'Scarce stock',
  critical_shortage: 'Critical shortage',
  unreachable_critical: 'Unreachable critical village',
  food_only_shortage: 'Food shortage only',
  load_limited: 'Tight load budget',
}

const SCENARIO_NOTES: Record<string, string> = {
  sufficient: 'Both policies fulfill 100% of critical and overall demand when stock and capacity suffice.',
  scarce: 'Priority redirects scarce water to critical Willow Bend (12/12 vs 3/12 under FCFS).',
  critical_shortage: 'Water stock (6) is below critical demand (21); Priority dedicates all 6 to critical villages.',
  unreachable_critical: 'All inbound roads to Willow Bend are closed; both policies leave 0/12 critical unmet.',
  food_only_shortage: 'Water is sufficient while only food is scarce; both policies produce identical allocations.',
  load_limited: 'Priority fulfills 6/12 critical water packs vs 0/12 under FCFS, but allocates fewer total packages (6 vs 11).',
}

export function EvidenceCenter({
  evidence = evidenceBundle,
  villageName,
}: {
  evidence?: EvidenceBundle
  villageName: (id: string) => string
}) {
  const [selectedId, setSelectedId] = useState(evidence.comparisons[1]?.scenario ?? evidence.comparisons[0].scenario)
  const selected: Comparison =
    evidence.comparisons.find((c) => c.scenario === selectedId) ?? evidence.comparisons[0]

  const chartData = evidence.comparisons.map((c) => ({
    name: SCENARIO_LABELS[c.scenario] ?? words(c.scenario),
    fcfsCritical: Math.round((c.results.fcfs.critical.fulfillment_fraction ?? 0) * 1000) / 10,
    priorityCritical: Math.round((c.results.priority.critical.fulfillment_fraction ?? 0) * 1000) / 10,
    fcfsOverall: Math.round((c.results.fcfs.overall.fulfillment_fraction ?? 0) * 1000) / 10,
    priorityOverall: Math.round((c.results.priority.overall.fulfillment_fraction ?? 0) * 1000) / 10,
  }))

  const fcfs = selected.results.fcfs
  const prio = selected.results.priority

  return (
    <div className="stack">
      <p className="notice amber">
        <AlertTriangle /> Synthetic experimental evidence from{' '}
        <code>{evidence.source_file}</code> ({evidence.version}, seed{' '}
        {evidence.comparisons[0]?.seed ?? 1729}). Not actual humanitarian outcomes or live
        deliveries. Allocation proposals require human approval.
      </p>

      <div className="pillars">
        <div className="panel pad stack-tight">
          <small className="muted">Scarce stock critical coverage</small>
          <strong className="teal">Priority 12 / 12 vs FCFS 3 / 12</strong>
          <small>
            25% → 100% critical fulfillment (+75 percentage points); overall units equal (28 / 47).
          </small>
        </div>
        <div className="panel pad stack-tight">
          <small className="muted">Tight vehicle load budget (12 units)</small>
          <strong className="amber">Priority 6 / 12 critical · 6 total vs 11</strong>
          <small>
            Honest trade-off: serving heavy critical water packs (2 load units) reduces total packages
            from 11 (FCFS) to 6 (Priority).
          </small>
        </div>
        <div className="panel pad stack-tight">
          <small className="muted">Equal-performance &amp; unreachable cases</small>
          <strong>3 scenarios identical</strong>
          <small>
            Sufficient supply, food-only shortage, and unreachable Willow Bend (0 / 12 for both) show
            routing and inventory ceilings.
          </small>
        </div>
      </div>

      <section className="panel">
        <div className="panel-head">
          <h2>
            <Scale />
            Critical &amp; overall fulfillment across all 6 recorded runs
          </h2>
          <span className="count">{evidence.comparisons[0]?.trials_per_method ?? 101} trials/run</span>
        </div>
        <div className="pad stack">
          <div className="h-72" aria-label="Grouped bar chart comparing FCFS and Priority fulfillment percentages">
            <ResponsiveContainer width="100%" height="100%" minWidth={0}>
              <BarChart data={chartData} margin={{ top: 8, right: 16, left: 18, bottom: 16 }}>
                <CartesianGrid vertical={false} stroke="#263447" />
                <XAxis
                  dataKey="name"
                  tick={{ fontSize: 10.5, fill: '#b8c7dc' }}
                  interval={0}
                  angle={-15}
                  textAnchor="end"
                  height={56}
                />
                <YAxis
                  domain={[0, 100]}
                  unit="%"
                  tick={{ fontSize: 11, fill: '#abbad1' }}
                  width={44}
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
                <Bar dataKey="fcfsCritical" name="FCFS critical %" fill="#ffc065" radius={[3, 3, 0, 0]} isAnimationActive={false} />
                <Bar dataKey="priorityCritical" name="Priority critical %" fill="#43dfc6" radius={[3, 3, 0, 0]} isAnimationActive={false} />
                <Bar dataKey="fcfsOverall" name="FCFS overall %" fill="#647c99" radius={[3, 3, 0, 0]} isAnimationActive={false} />
                <Bar dataKey="priorityOverall" name="Priority overall %" fill="#77baff" radius={[3, 3, 0, 0]} isAnimationActive={false} />
              </BarChart>
            </ResponsiveContainer>
          </div>
          <div className="table-wrap" tabIndex={0} role="region" aria-label="Experimental comparison matrix">
            <table>
              <thead>
                <tr>
                  <th>Scenario</th>
                  <th>Critical (FCFS / Prio)</th>
                  <th>Overall (FCFS / Prio)</th>
                  <th>Unmet (FCFS / Prio)</th>
                  <th>Stock conserved</th>
                  <th>Median µs (FCFS / Prio)</th>
                  <th aria-label="Select" />
                </tr>
              </thead>
              <tbody>
                {evidence.comparisons.map((c) => {
                  const f = c.results.fcfs
                  const p = c.results.priority
                  return (
                    <tr key={c.scenario}>
                      <td>
                        <b className={c.scenario === selected.scenario ? 'teal' : undefined}>
                          {SCENARIO_LABELS[c.scenario] ?? words(c.scenario)}
                        </b>
                        <small>{SCENARIO_NOTES[c.scenario]}</small>
                      </td>
                      <td>
                        {f.critical.simulated_fulfilled}/{f.critical.demand} ·{' '}
                        <b className="teal">{p.critical.simulated_fulfilled}/{p.critical.demand}</b>
                      </td>
                      <td>
                        {f.overall.simulated_fulfilled}/{f.overall.demand} ·{' '}
                        {p.overall.simulated_fulfilled}/{p.overall.demand}
                      </td>
                      <td>
                        {f.overall.unmet} · {p.overall.unmet}
                      </td>
                      <td>{f.stock_conserved && p.stock_conserved ? 'Yes (both)' : 'Check'}</td>
                      <td>
                        {(f.median_allocation_ns / 1000).toFixed(1)} /{' '}
                        {(p.median_allocation_ns / 1000).toFixed(1)}
                      </td>
                      <td>
                        <button
                          type="button"
                          className="btn btn-small btn-outline"
                          onClick={() => setSelectedId(c.scenario)}
                        >
                          {c.scenario === selected.scenario ? 'Selected' : 'Inspect'}
                        </button>
                      </td>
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
              <FlaskConical />
              {SCENARIO_LABELS[selected.scenario] ?? words(selected.scenario)} · Outcomes
            </h2>
            <span className="count">Cap {selected.capacity}</span>
          </div>
          <div className="pad stack">
            <p>{SCENARIO_NOTES[selected.scenario]}</p>
            <dl className="facts">
              <dt>Snapshot SHA-256</dt>
              <dd>{selected.snapshot_sha256.slice(0, 14)}…</dd>
              <dt>Closed roads</dt>
              <dd>{selected.closed_road_ids.map(code).join(', ') || 'None'}</dd>
              <dt>Load used (FCFS / Priority)</dt>
              <dd>
                {fcfs.load_used} / {selected.capacity} · {prio.load_used} / {selected.capacity}
              </dd>
              <dt>Critical escalations</dt>
              <dd>
                FCFS {fcfs.critical_escalations} · Priority {prio.critical_escalations}
              </dd>
            </dl>
            <div className="table-wrap" tabIndex={0} role="region" aria-label="Per-SKU inventory conservation">
              <table>
                <thead>
                  <tr>
                    <th>SKU</th>
                    <th>Available</th>
                    <th>FCFS alloc / rem</th>
                    <th>Priority alloc / rem</th>
                    <th>Conserved</th>
                  </tr>
                </thead>
                <tbody>
                  {Object.keys(fcfs.by_sku).map((sku) => {
                    const fs = fcfs.by_sku[sku as keyof typeof fcfs.by_sku]
                    const ps = prio.by_sku[sku as keyof typeof prio.by_sku]
                    return (
                      <tr key={sku}>
                        <td>{words(sku)}</td>
                        <td>{fs.available}</td>
                        <td>
                          {fs.simulated_fulfilled} / {fs.remaining}
                        </td>
                        <td>
                          {ps.simulated_fulfilled} / {ps.remaining}
                        </td>
                        <td className="teal">{fs.conserved && ps.conserved ? 'Verified' : 'No'}</td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
            <div className="stack-tight">
              <h3>Priority policy decision trace</h3>
              {prio.outcomes.map((o) => (
                <div key={o.village_id + o.sku} className="meter-card">
                  <div className="between">
                    <b>
                      {villageName(o.village_id)} · {words(o.sku)}
                    </b>
                    <span className={o.critical ? 'red' : 'muted'}>
                      {o.proposed} proposed · {o.unmet} unmet
                    </span>
                  </div>
                  <small>{o.reasons.join(' ')}</small>
                </div>
              ))}
            </div>
          </div>
        </section>

        <section className="panel">
          <div className="panel-head">
            <h2>
              <Gauge />
              Methodology, runtime scope &amp; verification
            </h2>
          </div>
          <div className="pad stack">
            <div className="stack-tight">
              <h3>Experimental conditions</h3>
              <small>
                Both methods receive identical immutable snapshots per pair (seed 1729). Priority marks
                score ≥ 0.80 or emergency review critical and performs an initial 1-unit critical coverage
                pass before descending score, longest wait, and arrival order.
              </small>
              <small>
                Heuristics provide no global optimality guarantee. Package counts cannot be summed into
                humanitarian impact or people helped.
              </small>
            </div>
            <div className="stack-tight">
              <h3>Timing measurement scope</h3>
              <small>
                {evidence.timing}. Reported medians (40–56 µs) cover Python allocation, input validation,
                and explanation generation only — excluding snapshot loading, routing, I/O, database
                transactions, and network latency.
              </small>
            </div>
            <div className="stack-tight">
              <h3>Verification ledger (distinguished by scope)</h3>
              <ul className="segments">
                <li>
                  <span>
                    <CheckCircle2 className="teal inline mr-1" /> Python intelligence &amp; decision suites
                  </span>
                  <small>194 unit/algorithm tests passed</small>
                </li>
                <li>
                  <span>
                    <CheckCircle2 className="teal inline mr-1" /> Browser offline &amp; PWA persistence
                  </span>
                  <small>Verified via Playwright + loopback test double</small>
                </li>
                <li>
                  <span>
                    <ShieldCheck className="amber inline mr-1" /> Live FastAPI sync &amp; reservations
                  </span>
                  <small>Pending Himanshu backend integration</small>
                </li>
              </ul>
            </div>
            <details>
              <summary>Exported JSON digest &amp; provenance</summary>
              <small>
                Source: {evidence.source_file} · SHA-256: <code>{evidence.source_sha256}</code>
              </small>
            </details>
          </div>
        </section>
      </div>
    </div>
  )
}
