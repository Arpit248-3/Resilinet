import { useState } from 'react'
import { Bar, BarChart, CartesianGrid, LabelList, ResponsiveContainer, XAxis, YAxis } from 'recharts'
import {
  BrainCircuit,
  ChartNoAxesColumn,
  Cpu,
  FileSearch,
  RadioTower,
  ScanText,
  ShieldAlert,
  Siren,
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
        {item.priority != null ? (
          <b className="teal">{item.priority.toFixed(2)} / 100</b>
        ) : (
          priority?.score_range && (
            <b className="amber">
              Incomplete · [{priority.score_range[0].toFixed(1)}, {priority.score_range[1].toFixed(1)}]
            </b>
          )
        )}
      </div>
      <div className="pad stack">
        {priority ? (
          <>
            {priority.emergency_review && (
              <p className="notice red">
                <Siren /> Emergency review override active (Urgency{' '}
                {priority.factors[0]?.value?.toFixed(0)}/100 ≥ 80). Coordinator screening is required
                independent of numeric rank.
              </p>
            )}
            <p>
              Weighted contribution in points · {words(priority.category)} priority
              {priority.missing_inputs.length > 0 &&
                ` · Range [${priority.score_range[0].toFixed(1)}, ${priority.score_range[1].toFixed(1)}]`}
            </p>
            <div aria-hidden className="h-60">
              <ResponsiveContainer width="100%" height="100%" minWidth={0}>
                <BarChart
                  accessibilityLayer={false}
                  data={priority.factors.map((f) => ({
                    ...f,
                    contribution: f.contribution ?? 0,
                  }))}
                  layout="vertical"
                  margin={{ left: 4, right: 48 }}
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
                    width={126}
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
            <div className="table-wrap" tabIndex={0} role="region" aria-label="Priority factor breakdown">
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
                      <td>{f.value != null ? f.value.toFixed(2) : 'Missing'}</td>
                      <td>{pct(f.weight)}</td>
                      <td>{f.contribution != null ? f.contribution.toFixed(2) : '—'}</td>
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
  const confidence = evidence?.assessment.confidence ?? item.assessment?.evidence_confidence
  const supportWeight = evidence?.support_weight ?? 0
  const oppositionWeight = evidence?.opposition_weight ?? 0
  const weightScale = Math.max(1, supportWeight + oppositionWeight + 1)
  return (
    <section className="panel">
      <div className="panel-head">
        <h2>
          <Waypoints />
          Evidence review
        </h2>
        {confidence != null && <b className="amber">{(confidence * 100).toFixed(1)}% heuristic</b>}
      </div>
      <div className="pad stack">
        {evidence ? (
          <>
            {evidence.contradictory && (
              <p className="notice amber">
                <ShieldAlert /> Contradiction flagged. Check the opposing observation with the source.
              </p>
            )}
            <div className="meter-card">
              <div className="between">
                <span>Heuristic claim support</span>
                <b>
                  {supportWeight.toFixed(3)} support · {oppositionWeight.toFixed(3)} opposition
                </b>
              </div>
              <div className="meter-track" aria-hidden>
                <div
                  className="meter-fill teal"
                  style={{ width: `${Math.min(100, (supportWeight / weightScale) * 100)}%` }}
                />
                <div
                  className="meter-fill amber"
                  style={{ width: `${Math.min(100, (oppositionWeight / weightScale) * 100)}%` }}
                />
              </div>
              <small>
                Confidence = support / (1 + support + opposition) = {(confidence ?? 0).toFixed(3)} ·
                6-hour decay half-life · Independent of need priority
              </small>
            </div>
            <p>
              {evidence.fresh_supporting_sources} independent supporting sources ·{' '}
              {evidence.stale_ids.length} stale observation
            </p>
            <ul className="observations">
              {evidence.originals.map((o) => {
                const isCorrelated = evidence.correlated_ids.includes(o.id)
                const isStale = evidence.stale_ids.includes(o.id)
                return (
                  <li key={o.id}>
                    <span>
                      {words(o.source)}
                      <small>
                        {o.observed_at.slice(0, 10)} · {clock(o.observed_at)} UTC · key{' '}
                        {o.independent_source_key}
                        {isCorrelated ? ' · correlated group' : ''}
                      </small>
                    </span>
                    <span className={o.supports_claim ? 'teal' : 'amber'}>
                      {o.supports_claim ? 'Supports' : 'Disputes'}
                      {isStale ? ' · stale' : ''}
                    </span>
                  </li>
                )
              })}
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

function ZoneCoverageMatrix({ ops, activeId }: { ops: Operations; activeId: string }) {
  const reviews = ops.villages.map((v) => ({
    village: v,
    review: ops.zoneReviews[v.id],
    reports: ops.cases.filter((c) => c.village_id === v.id).length,
    isSilent: ops.potential_silent_zones.some((z) => z.village_id === v.id),
  }))
  if (!reviews.some((r) => r.review)) return null
  return (
    <section className="panel">
      <div className="panel-head">
        <h2>
          <RadioTower />
          Population-normalized reporting coverage
        </h2>
        <span className="count">{ops.potential_silent_zones.length} silent zones</span>
      </div>
      <div className="table-wrap" tabIndex={0} role="region" aria-label="Population-normalized reporting coverage">
        <table>
          <thead>
            <tr>
              <th>Village</th>
              <th>Reports</th>
              <th>Population</th>
              <th>Reports / 1,000</th>
              <th>Hazard</th>
              <th>Connectivity</th>
              <th>Classification</th>
              <th aria-label="Action" />
            </tr>
          </thead>
          <tbody>
            {reviews.map(({ village, review, reports, isSilent }) => {
              const rate = review?.reports_per_1000 ?? (1000 * reports) / village.population_estimate
              const target =
                ops.cases.find((c) => c.village_id === village.id)?.id ?? village.id
              return (
                <tr key={village.id}>
                  <td>
                    <b className={village.id === activeId ? 'teal' : undefined}>{village.name}</b>
                  </td>
                  <td>{reports}</td>
                  <td>{village.population_estimate}</td>
                  <td>{rate.toFixed(2)}</td>
                  <td className={village.hazard_severity >= 0.8 ? 'red' : undefined}>
                    {pct(village.hazard_severity)}
                  </td>
                  <td className={village.connectivity_estimate <= 0.2 ? 'purple' : undefined}>
                    {pct(village.connectivity_estimate)}
                  </td>
                  <td>
                    <span className={'badge ' + (isSilent ? 'purple' : 'muted')}>
                      <i />
                      {review ? words(review.classification) : isSilent ? 'Silent zone' : 'Active'}
                    </span>
                  </td>
                  <td>
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => go('intelligence', target)}
                    >
                      Inspect
                    </Button>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </section>
  )
}

function Investigation({ ops, id }: { ops: Operations; id: string }) {
  const v = ops.villages.find((v) => v.id === id)!
  const z = ops.zones[id] ?? ops.zoneReviews[id]
  const reports = ops.cases.filter((r) => r.village_id === id).length
  return (
    <div className="stack">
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
              <dt>Classification</dt>
              <dd>{z ? words(z.classification) : 'Potential silent zone'}</dd>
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
              <dt>Reference baseline</dt>
              <dd>{z?.expected_reports != null ? z.expected_reports.toFixed(1) : 'Unavailable'}</dd>
            </dl>
            <p>
              Silence alone cannot establish safety or casualties. Expected reporting is unknown without
              a comparable reference.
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
      <ZoneCoverageMatrix ops={ops} activeId={id} />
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
  const classifier = item?.detail?.classifier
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
        <div className="flex gap-2 flex-wrap">
          {item && ops.potential_silent_zones[0] && (
            <Button
              variant="outline"
              onClick={() => go('intelligence', ops.potential_silent_zones[0].village_id)}
            >
              <RadioTower />
              Silent-zone panel ({ops.potential_silent_zones.length})
            </Button>
          )}
          <Button variant="outline" onClick={() => go('command')}>
            Back to command
          </Button>
        </div>
      </div>
      {!item ? (
        <Investigation ops={ops} id={id} />
      ) : (
        <>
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
              {classifier && (
                <section className="panel">
                  <div className="panel-head">
                    <h2>
                      <Cpu />
                      Local multi-label classifier
                    </h2>
                    <span className="count">{classifier.method}</span>
                  </div>
                  <div className="pad stack">
                    {classifier.abstention ? (
                      <p className="notice amber">
                        Model abstained: {classifier.abstention}
                        {classifier.coverage != null
                          ? ` (${Math.round(classifier.coverage * 100)}% vocabulary coverage)`
                          : ''}
                      </p>
                    ) : (
                      <>
                        <div className="between">
                          <span>Predicted labels (margin ≥ 0.40)</span>
                          <span className="muted">
                            {classifier.coverage != null
                              ? `${Math.round(classifier.coverage * 100)}% vocab coverage`
                              : ''}
                          </span>
                        </div>
                        <div className="flex gap-2 flex-wrap">
                          {classifier.labels.map((label) => (
                            <span className="badge teal" key={label}>
                              {words(label)}
                            </span>
                          ))}
                        </div>
                        <div className="stack-tight">
                          {classifier.margins
                            .filter((m) => m.score > 0.05)
                            .sort((a, b) => b.score - a.score)
                            .map((m) => (
                              <div key={m.label} className="margin-row">
                                <span>{words(m.label)}</span>
                                <div className="meter-track small">
                                  <div
                                    className={
                                      'meter-fill ' + (m.score >= 0.4 ? 'teal' : 'muted-bar')
                                    }
                                    style={{ width: `${Math.min(100, Math.max(4, m.score * 65))}%` }}
                                  />
                                </div>
                                <b>{m.score.toFixed(2)}</b>
                              </div>
                            ))}
                        </div>
                      </>
                    )}
                    <p className="muted">
                      {classifier.limitations}{' '}
                      {classifier.review_reasons.length > 0 &&
                        'Review flags: ' + classifier.review_reasons.join('; ') + '.'}
                    </p>
                  </div>
                </section>
              )}
            </div>
            <div className="stack">
              <Factors item={item} />
              <Evidence item={item} />
            </div>
          </div>
          <ZoneCoverageMatrix ops={ops} activeId={item.village_id} />
        </>
      )}
    </div>
  )
}
