import { useState } from 'react'
import { Bar, BarChart, CartesianGrid, LabelList, ResponsiveContainer, XAxis, YAxis } from 'recharts'
import {
  BrainCircuit,
  ChartNoAxesColumn,
  FileSearch,
  RadioTower,
  ScanText,
  ShieldAlert,
  Waypoints,
} from 'lucide-react'
import { type Operations, type Case } from '@/api/client'
import { clock, code, go, pct, words } from '@/lib/utils'
import { IncidentDetail } from '@/components/Details'
import { Button } from '@/components/ui/button'

function Factors({ item }: { item: Case }) {
  const priority = item.detail?.priority
  return (
    <section className="panel">
      <div className="panel-head">
        <h2>
          <ChartNoAxesColumn />
          Need priority
        </h2>
        {item.priority != null && <b className="teal">{item.priority.toFixed(2)} / 100</b>}
      </div>
      <div className="pad stack">
        {priority ? (
          <>
            <p>Weighted contribution in points · {words(priority.category)} priority</p>
            <div aria-hidden className="h-60">
              <ResponsiveContainer width="100%" height="100%" minWidth={0}>
                <BarChart
                  accessibilityLayer={false}
                  data={priority.factors}
                  layout="vertical"
                  margin={{ right: 45 }}
                >
                  <CartesianGrid horizontal={false} stroke="#2b3a4f" />
                  <XAxis
                    type="number"
                    domain={[0, 30]}
                    tick={{ fontSize: 11, fill: '#abbad1' }}
                    tickLine={false}
                    axisLine={false}
                  />
                  <YAxis
                    type="category"
                    dataKey="name"
                    width={108}
                    tick={{ fontSize: 12, fill: '#c7d5ea' }}
                    tickLine={false}
                    axisLine={false}
                  />
                  <Bar
                    dataKey="contribution"
                    fill="#42d6bf"
                    radius={3}
                    barSize={12}
                    isAnimationActive={false}
                  >
                    <LabelList
                      position="right"
                      dataKey="contribution"
                      fill="#fff"
                      fontSize={12}
                      formatter={(n) => Number(n).toFixed(2)}
                    />
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Factor</th>
                    <th>Value</th>
                    <th>Weight</th>
                    <th>Points</th>
                  </tr>
                </thead>
                <tbody>
                  {priority.factors.map((f) => (
                    <tr key={f.code}>
                      <td>{words(f.name)}</td>
                      <td>{f.value.toFixed(2)}</td>
                      <td>{pct(f.weight)}</td>
                      <td>{f.contribution.toFixed(2)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="muted">
              Experimental weights. Urgency, vulnerability, demand and wait use Phase 3 synthetic inputs.
              They can differ from the SOS text. Evidence support carries no priority weight.
            </p>
            <details>
              <summary>Factor sources</summary>
              {priority.factors.map((f) => (
                <p key={f.code}>
                  {words(f.name)} · {f.provenance.replaceAll('_', ' ')}
                </p>
              ))}
            </details>
          </>
        ) : (
          <p>{item.assessment?.priority_reasons.join(' ') || 'No priority data available.'}</p>
        )}
      </div>
    </section>
  )
}

function Evidence({ item }: { item: Case }) {
  const evidence = item.detail?.evidence
  return (
    <section className="panel">
      <div className="panel-head">
        <h2>
          <Waypoints />
          Evidence review
        </h2>
      </div>
      <div className="pad stack">
        {evidence ? (
          <>
            {evidence.contradictory && (
              <p className="notice amber">
                <ShieldAlert /> Contradiction flagged. Check the opposing observation with the source.
              </p>
            )}
            <p>
              {evidence.fresh_supporting_sources} independent supporting sources ·{' '}
              {evidence.stale_ids.length} stale observation
            </p>
            <ul className="observations">
              {evidence.originals.map((o) => (
                <li key={o.id}>
                  <span>
                    {words(o.source)}{' '}
                    <small>
                      {o.observed_at.slice(0, 10)} · {clock(o.observed_at)} UTC
                    </small>
                  </span>
                  <span className={o.supports_claim ? 'teal' : 'amber'}>
                    {o.supports_claim ? 'Supports' : 'Disputes'}
                    {evidence.stale_ids.includes(o.id) ? ' · stale' : ''}
                  </span>
                </li>
              ))}
            </ul>
            <p className="muted">
              Repeated source keys count together. This heuristic has no probability calibration and
              depends on reliable source grouping.
            </p>
          </>
        ) : (
          <p>
            {item.assessment?.evidence_reasons.join(' ') ||
              'No scoped source signals available. Evidence support is unknown.'}
          </p>
        )}
      </div>
    </section>
  )
}

function Investigation({ ops, id }: { ops: Operations; id: string }) {
  const v = ops.villages.find((v) => v.id === id)!
  const z = ops.zones[id]
  const reports = ops.cases.filter((r) => r.village_id === id).length
  return (
    <div className="split">
      <section className="panel">
        <div className="panel-head">
          <h2>
            <RadioTower />
            {v.name}
          </h2>
          <span className="badge purple">Potential silent zone</span>
        </div>
        <div className="pad stack">
          <p className="notice purple">
            {z
              ? words(z.investigation_priority) + ' investigation. ' + z.verification_task
              : 'Review outreach options with the coordinator.'}
          </p>
          <dl className="facts">
            <dt>Hazard exposure</dt>
            <dd>{pct(v.hazard_severity)}</dd>
            <dt>Connectivity estimate</dt>
            <dd>{pct(v.connectivity_estimate)}</dd>
            <dt>Population estimate</dt>
            <dd>{v.population_estimate}</dd>
            <dt>Reports received</dt>
            <dd>{reports}</dd>
            <dt>Reports per 1,000</dt>
            <dd>{((1000 * reports) / v.population_estimate).toFixed(2)}</dd>
            <dt>Observation freshness</dt>
            <dd>{z ? words(z.freshness) + ' at snapshot' : 'Unknown'}</dd>
          </dl>
          <p>
            Silence alone cannot establish safety or casualties. Expected reporting is unknown without a
            comparable reference.
          </p>
          <Button onClick={() => go('logistics', id)}>Review access routes</Button>
        </div>
      </section>
      <section className="panel">
        <div className="panel-head">
          <h2>
            <FileSearch />
            Detection reasons
          </h2>
        </div>
        <ul className="pad stack">
          {ops.potential_silent_zones
            .find((s) => s.village_id === id)
            ?.reasons.map((reason) => (
              <li key={reason}>{reason.replaceAll('_', ' ')}</li>
            ))}
        </ul>
      </section>
    </div>
  )
}

export default function Intelligence({ ops, focus }: { ops: Operations; focus?: string }) {
  const [showAll, setAll] = useState(false)
  const entries = [
    ...ops.cases.map((c) => ({ id: c.id, label: c.village.name + ' · SOS-' + code(c.id) })),
    ...ops.potential_silent_zones.map((z) => ({
      id: z.village_id,
      label: ops.name(z.village_id) + ' · Silent zone',
    })),
  ]
  if (!entries.length)
    return <p className="state">No reports or investigation flags in this snapshot.</p>
  const id = entries.find((e) => e.id === focus)?.id ?? entries[0].id
  const item = ops.cases.find((c) => c.id === id)
  const sos = item?.detail?.sos
  return (
    <div className="stack">
      <div className="selector">
        <label>
          Review
          <select
            value={id}
            onChange={(e) => {
              setAll(false)
              go('intelligence', e.target.value)
            }}
          >
            {entries.map((e) => (
              <option value={e.id} key={e.id}>
                {e.label}
              </option>
            ))}
          </select>
        </label>
        <Button variant="outline" onClick={() => go('command')}>
          Back to command
        </Button>
      </div>
      {!item ? (
        <Investigation ops={ops} id={id} />
      ) : (
        <div className="two">
          <div className="stack">
            <section className="panel">
              <div className="panel-head">
                <h2>
                  <ScanText />
                  Original report · {item.village.name}
                </h2>
              </div>
              <div className="pad">
                <IncidentDetail item={item} />
              </div>
            </section>
            <section className="panel">
              <div className="panel-head">
                <h2>
                  <BrainCircuit />
                  Extracted information
                </h2>
              </div>
              <div className="pad stack">
                {sos ? (
                  <>
                    <div className="flex gap-2 flex-wrap">
                      {sos.categories.map((c) => (
                        <span className="badge teal" key={c}>
                          {words(c)}
                        </span>
                      ))}
                    </div>
                    {sos.findings.slice(0, showAll ? undefined : 3).map((f, i) => (
                      <div key={i}>
                        <b>
                          {words(f.field)} · {words(f.status)}
                        </b>
                        <p>“{f.snippet}”</p>
                        <small>{f.reason}</small>
                      </div>
                    ))}
                    {sos.findings.length > 3 && (
                      <Button variant="outline" onClick={() => setAll(!showAll)}>
                        {showAll ? 'Fewer findings' : 'Show all findings'}
                      </Button>
                    )}
                    <p>
                      <b>Missing information</b>
                      <br />
                      {sos.unknown_fields.map(words).join(', ') || 'None flagged'}
                    </p>
                    <p className="muted">
                      {sos.method} · {sos.limitations}
                    </p>
                  </>
                ) : (
                  <p>Detailed extraction unavailable in this snapshot.</p>
                )}
              </div>
            </section>
          </div>
          <div className="stack">
            <Factors item={item} />
            <Evidence item={item} />
          </div>
        </div>
      )}
    </div>
  )
}
