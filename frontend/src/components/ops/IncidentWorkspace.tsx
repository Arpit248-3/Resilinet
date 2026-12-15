import { useMemo, useState } from 'react'
import { Activity, AlertTriangle, BrainCircuit, Search, ShieldAlert } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { LiveSosAnalyzer } from '@/components/ops/LiveSosAnalyzer'
import { disaster } from '@/api/operational'
import { buildAdvisoryClusters } from '@/lib/candidateClusters'
import {
  cmd,
  percent,
  readable,
  short,
  uuid,
  type Board,
  type IncidentAssessmentDetail,
  type OpsIncident,
  type ReportDetailResult,
} from '@/types/operations'

export function AiExplanationCard({
  incident,
  intel,
}: {
  incident: OpsIncident
  intel: IncidentAssessmentDetail
}) {
  const latestOut = intel.history.find((h) => h.status === 'active') ?? intel.history[0]
  const perReport = Array.from(
    intel.history
      .reduce((acc, row) => {
        const key = row.event_id ?? row.job_id
        if (!acc.has(key)) acc.set(key, row)
        return acc
      }, new Map<string, (typeof intel.history)[number]>())
      .values(),
  )
  const allNeeds = Array.from(new Set(perReport.flatMap((h) => h.output?.needs ?? [])))
  const allCategories = Array.from(new Set(perReport.flatMap((h) => h.output?.categories ?? [])))
  const allMissing = Array.from(new Set(perReport.flatMap((h) => h.output?.missing_inputs ?? [])))
  const allUnknown = Array.from(new Set(perReport.flatMap((h) => h.output?.unknown_fields ?? [])))
  const allContradictions = Array.from(
    new Set(perReport.flatMap((h) => h.output?.contradictions ?? [])),
  )
  const allReviewReasons = Array.from(
    new Set(perReport.flatMap((h) => h.output?.review_reasons ?? [])),
  )
  const out = latestOut?.output

  return (
    <div className="ops-ai-box stack-tight">
      <div className="between flex-wrap gap-2">
        <strong className="teal">
          Operational AI assessment · v{intel.incident_version} · Evidence rev {intel.evidence_revision}
        </strong>
        <span className={`ops-tag ${intel.emergency_review ? 'red' : 'teal'}`}>
          {intel.emergency_review ? 'Emergency review override' : 'Standard review'}
        </span>
      </div>

      {intel.emergency_review && (
        <small className="red">
          High-urgency cue triggers mandatory human screening independent of numeric score or confidence.
        </small>
      )}

      {allNeeds.length > 0 && (
        <div className="ops-tags">
          {allNeeds.map((n) => (
            <span key={n} className="ops-tag teal">
              Need: {readable(n)}
            </span>
          ))}
          {allCategories.map((c) => (
            <span key={c} className="ops-tag">
              {readable(c)}
            </span>
          ))}
        </div>
      )}

      <div className="ops-fact-row">
        <span>
          Priority score: <b>{percent(intel.priority_score ?? incident.priority_score)}</b>
          {out?.score_min != null && out?.score_max != null && (
            <> (bounds {percent(out.score_min)}–{percent(out.score_max)})</>
          )}
        </span>
        <span>
          Urgency cue: <b>{percent(intel.urgency_score ?? incident.urgency_score)}</b> (heuristic, not clinical triage)
        </span>
        <span>
          Evidence confidence: <b>{percent(intel.confidence_score ?? incident.confidence_score)}</b> (corroboration, not truth probability)
        </span>
        <span>
          Affected population: <b>{intel.people_estimate ?? incident.estimated_people ?? 'Unknown'}</b>
        </span>
      </div>

      {allMissing.length > 0 && (
        <small className="amber">
          Missing priority inputs (never zero-filled): {allMissing.map(readable).join(', ')}
        </small>
      )}
      {allContradictions.length > 0 && (
        <small className="amber">
          Contradictions retained for review: {allContradictions.join(' · ')}
        </small>
      )}
      {allReviewReasons.length > 0 && (
        <small className="amber">Review triggers: {allReviewReasons.join(' · ')}</small>
      )}
      {intel.override && (
        <small className="teal">
          Human override ({short(intel.override.actor_id)}): {intel.override.reason}
          {intel.override_stale ? ' · Stale after new evidence' : ''}
        </small>
      )}

      {latestOut && (
        <small className="muted">
          Provenance: {latestOut.nlp_version} / {latestOut.evidence_version} / {latestOut.priority_version} · Snapshot {short(latestOut.snapshot_fingerprint)}
        </small>
      )}

      <details>
        <summary>Supporting extraction &amp; rule details</summary>
        <div className="stack-tight" style={{ marginTop: 8 }}>
          {allUnknown.length > 0 && (
            <small className="muted">Unknown fields: {allUnknown.map(readable).join(', ')}</small>
          )}
          {out?.reasons && out.reasons.length > 0 && (
            <small className="muted">Rule explanations: {out.reasons.join(' · ')}</small>
          )}
          {out?.limitations && <small className="muted">Limitations: {out.limitations}</small>}
        </div>
      </details>
    </div>
  )
}

export function IncidentWorkspace({
  data,
  disabled,
  mode,
  selectedIncidentId,
  onSelectIncident,
  intelByIncident,
  openIntel,
  onInspectIncident,
  onIntelUpdated,
  onRun,
  requestApi,
  onRefresh,
  onOpenSection,
}: {
  data: Board
  disabled: boolean
  mode: 'overview' | 'operations' | 'incidents' | 'intelligence'
  selectedIncidentId: string
  onSelectIncident: (incidentId: string) => void
  intelByIncident: Record<string, IncidentAssessmentDetail>
  openIntel: Record<string, boolean>
  onInspectIncident: (incidentId: string) => Promise<void>
  onIntelUpdated?: (incidentId: string, d: IncidentAssessmentDetail) => void
  onRun: (fn: () => Promise<void>) => Promise<void>
  requestApi: <T>(url: string, body?: object, method?: string) => Promise<T>
  onRefresh: () => Promise<void>
  onOpenSection?: (hash: string) => void
}) {
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState<'all' | 'review' | 'unassigned'>('all')
  const [reportDetails, setReportDetails] = useState<Record<string, ReportDetailResult>>({})
  const [openDetails, setOpenDetails] = useState<Record<string, boolean>>({})
  const [dismissedClusters, setDismissedClusters] = useState<Record<string, boolean>>({})
  const stock = data.inventory[0]

  const candidateClusters = useMemo(
    () =>
      buildAdvisoryClusters(data.reports, reportDetails).filter(
        (c) => !dismissedClusters[c.clusterId],
      ),
    [data.reports, dismissedClusters, reportDetails],
  )

  const filteredIncidents = useMemo(() => {
    const q = query.trim().toLowerCase()
    return data.incidents.filter((i) => {
      if (filter === 'review' && (i.state === 'reported' || i.stale || (i.urgency_score ?? 0) >= 0.8)) {
        // Keep items needing review
      } else if (filter === 'review') {
        return false
      }
      if (!q) return true
      return i.incident_id.toLowerCase().includes(q) || i.state.toLowerCase().includes(q)
    })
  }, [data.incidents, filter, query])

  const sortedReports = useMemo(() => {
    const q = query.trim().toLowerCase()
    return [...data.reports]
      .filter((r) => {
        if (filter === 'unassigned' && r.incident_id) return false
        if (!q) return true
        return (
          r.event_id.toLowerCase().includes(q) ||
          r.processing.toLowerCase().includes(q) ||
          (r.incident_id ?? 'unassigned').toLowerCase().includes(q)
        )
      })
      .sort((a, b) => Number(Boolean(a.incident_id)) - Number(Boolean(b.incident_id)))
  }, [data.reports, filter, query])

  const unassignedCount = data.reports.filter((r) => !r.incident_id).length
  const expandedWorkspace = mode === 'incidents' || mode === 'intelligence'

  const renderIncidentCard = (i: OpsIncident) => {
    const intel = intelByIncident[i.incident_id]
    const isSelected = selectedIncidentId === i.incident_id
    return (
      <div
        key={i.incident_id}
        className={`ops-row stack-tight${isSelected && expandedWorkspace ? ' ops-row-selected' : ''}`}
      >
        <div className="between flex-wrap gap-2">
          <div>
            <b>
              {short(i.incident_id)} · {readable(i.state)} · {i.reports} reports
            </b>
            <p>
              Urgency {percent(i.urgency_score)} · Confidence {percent(i.confidence_score)} · Priority{' '}
              {percent(i.priority_score)}
            </p>
            <small>
              Estimated people · {i.estimated_people ?? 'Unknown'}
              {i.stale ? ' · Reassessment required' : ''}
            </small>
          </div>
          <div className="ops-actions">
            {expandedWorkspace && (
              <Button
                type="button"
                size="sm"
                variant={isSelected ? 'default' : 'outline'}
                onClick={() => onSelectIncident(i.incident_id)}
              >
                {isSelected ? 'Selected' : 'Select'}
              </Button>
            )}
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={disabled}
              onClick={() => onRun(() => onInspectIncident(i.incident_id))}
            >
              <BrainCircuit />
              {openIntel[i.incident_id] ? 'Hide AI details' : 'Inspect AI intelligence'}
            </Button>
          </div>
        </div>

        {(openIntel[i.incident_id] || mode === 'intelligence') && intel && (
          <AiExplanationCard incident={i} intel={intel} />
        )}

        {i.state !== 'reported' && (
          <details>
            <summary>Adjust priority override</summary>
            <form
              className="stack"
              onSubmit={(event) => {
                event.preventDefault()
                const form = new FormData(event.currentTarget)
                void onRun(async () => {
                  await requestApi('/incidents/' + i.incident_id + '/override', {
                    ...cmd(i.version),
                    zone_id: String(form.get('zone')) || null,
                    priority_score: Number(form.get('priority')) / 100,
                    confidence_score: i.confidence_score,
                    urgency_score: i.urgency_score,
                    people_estimate: form.get('people') ? Number(form.get('people')) : i.estimated_people,
                    reason: String(form.get('reason')),
                    emergency_review: Boolean(form.get('emergency_review')),
                  })
                  await onRefresh()
                  const freshIntel = await requestApi<IncidentAssessmentDetail>(
                    '/incidents/' + i.incident_id + '/assessment',
                  )
                  onIntelUpdated?.(i.incident_id, freshIntel)
                })
              }}
            >
              <label>
                Zone
                <select name="zone" defaultValue={data.zones[0]?.zone_id ?? ''}>
                  {data.zones.map((z) => (
                    <option key={z.zone_id} value={z.zone_id}>
                      {z.name}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Override priority (%)
                <input
                  type="number"
                  required
                  min="0"
                  max="100"
                  defaultValue={i.priority_score !== null ? Math.round(i.priority_score * 100) : 85}
                  name="priority"
                />
              </label>
              <label>
                People estimate (optional)
                <input
                  type="number"
                  min="0"
                  defaultValue={i.estimated_people ?? ''}
                  name="people"
                />
              </label>
              <label className="ops-inline-check">
                <input
                  type="checkbox"
                  name="emergency_review"
                  defaultChecked={(i.urgency_score ?? 0) >= 0.8}
                />
                Emergency human-review override
              </label>
              <label>
                Override reason
                <input name="reason" minLength={3} required />
              </label>
              <Button type="submit" disabled={disabled}>
                Record priority override
              </Button>
            </form>
          </details>
        )}

        {stock && i.state === 'reported' && (
          <details>
            <summary>Review needs</summary>
            <form
              className="stack"
              onSubmit={(event) => {
                event.preventDefault()
                const form = new FormData(event.currentTarget)
                void onRun(async () => {
                  const result = await requestApi<{ version: number }>(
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
                    await requestApi('/incidents/' + i.incident_id + '/override', {
                      ...cmd(result.version),
                      zone_id: form.get('zone'),
                      priority_score: Number(form.get('priority')) / 100,
                      confidence_score: i.confidence_score,
                      urgency_score: i.urgency_score,
                      reason: form.get('reason'),
                      emergency_review: (i.urgency_score ?? 0) >= 0.8,
                    })
                  } finally {
                    await onRefresh()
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
    )
  }

  const renderReportsList = (defaultOpen: boolean) => (
    <details open={defaultOpen}>
      <summary>Report evidence ({data.reports.length})</summary>
      <div className="stack-tight" style={{ marginTop: 8 }}>
        {sortedReports.length === 0 ? (
          <p className="muted">No reports match the current filter.</p>
        ) : (
          sortedReports.map((r) => {
            const highUrgency = r.emergency_review ?? (r.urgency_score ?? 0) >= 0.8
            const lowCorroboration = r.confidence_score !== null && r.confidence_score < 0.6
            const competingCorrection = r.processing === 'review'
            const categoryTags = Array.from(new Set([...(r.needs ?? []), ...(r.categories ?? [])]))
            return (
              <div key={r.event_id} className="ops-row stack-tight">
                <b>
                  {short(r.event_id)} · {readable(r.processing)} {r.late && '· Delayed'}
                </b>
                {r.received_at && (
                  <small className="muted">Received {new Date(r.received_at).toLocaleString()}</small>
                )}
                <p>
                  Urgency {percent(r.urgency_score)} · Confidence {percent(r.confidence_score)}
                </p>
                <div className="ops-tags">
                  <span className="ops-tag">Processing: {readable(r.processing)}</span>
                  {highUrgency && <span className="ops-tag red">Emergency review cue</span>}
                  {r.requires_review && <span className="ops-tag amber">Human review required</span>}
                  {lowCorroboration && <span className="ops-tag amber">Low corroboration</span>}
                  {competingCorrection && (
                    <span className="ops-tag amber">
                      Competing correction review (server resolve pending v0.2)
                    </span>
                  )}
                  {categoryTags.map((tag) => (
                    <span key={tag} className="ops-tag teal">
                      {readable(tag)}
                    </span>
                  ))}
                </div>
                {r.summary ? (
                  <small className="muted">Summary: {r.summary}</small>
                ) : (
                  !r.incident_id && (
                    <small className="muted">
                      Emergency summary and resource categories require incident triage or authorized report preview.
                    </small>
                  )
                )}
                {r.zone_name || r.landmark ? (
                  <small className="muted">
                    Area: {[r.zone_name, r.landmark].filter(Boolean).join(' · ')}
                    {r.location_status ? ` (${readable(r.location_status)})` : ''}
                  </small>
                ) : (
                  !r.incident_id && (
                    <small className="muted">
                      Zone/landmark withheld until linked; private prose and raw coordinates stay restricted.
                    </small>
                  )
                )}
                {r.review_reasons && r.review_reasons.length > 0 && (
                  <small className="amber">Review triggers: {r.review_reasons.join(' · ')}</small>
                )}
                <small>{r.incident_id ? 'Linked to ' + short(r.incident_id) : 'Unassigned'}</small>
                {!r.incident_id && (
                  <div className="ops-actions">
                    <Button
                      disabled={disabled}
                      onClick={() =>
                        onRun(async () => {
                          await requestApi(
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
                          await onRefresh()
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
                          onRun(async () => {
                            await requestApi(
                              '/reports/' + r.event_id + '/incident',
                              {
                                schema_version: 1,
                                change_id: uuid(),
                                incident_id: i.incident_id,
                                expected_version: r.link_version,
                              },
                              'PUT',
                            )
                            await onRefresh()
                          })
                        }
                      >
                        Link to {short(i.incident_id)}
                      </Button>
                    ))}
                  </div>
                )}
                {mode === 'incidents' && (
                  <div className="stack-tight">
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      disabled={disabled}
                      onClick={() => {
                        if (openDetails[r.event_id]) {
                          setOpenDetails((prev) => ({ ...prev, [r.event_id]: false }))
                          return
                        }
                        void onRun(async () => {
                          const det = await requestApi<ReportDetailResult>(
                            `/reports/${r.event_id}?disaster_id=${disaster}`,
                          )
                          setReportDetails((prev) => ({ ...prev, [r.event_id]: det }))
                          setOpenDetails((prev) => ({ ...prev, [r.event_id]: true }))
                        })
                      }}
                    >
                      {openDetails[r.event_id] ? 'Hide operational detail' : 'Load operational detail'}
                    </Button>
                    {openDetails[r.event_id] && reportDetails[r.event_id] && (
                      <div className="ops-ai-box stack-tight">
                        <small>
                          <b>Report prose:</b> {reportDetails[r.event_id].text}
                        </small>
                        <small className="muted">
                          Location status: {readable(reportDetails[r.event_id].location_status)} ·{' '}
                          {reportDetails[r.event_id].location?.latitude != null
                            ? `${reportDetails[r.event_id].location!.latitude!.toFixed(4)}° N, ${reportDetails[r.event_id].location!.longitude!.toFixed(4)}° E (±${Math.round(reportDetails[r.event_id].location!.accuracy_m ?? 0)} m, ${reportDetails[r.event_id].location!.source ?? 'gps'})`
                            : 'No device GPS coordinates attached'}
                        </small>
                      </div>
                    )}
                  </div>
                )}
              </div>
            )
          })
        )}
      </div>
    </details>
  )

  if (mode === 'intelligence') {
    const focusIncident =
      data.incidents.find((i) => i.incident_id === selectedIncidentId) ?? data.incidents[0]
    const focusIntel = focusIncident ? intelByIncident[focusIncident.incident_id] : undefined
    return (
      <div className="stack">
        <div className="ops-two-col">
          <section className="panel pad stack">
            <div className="between flex-wrap gap-2">
              <h2>
                <BrainCircuit /> Incidents for AI inspection
              </h2>
              <span className="count">{data.incidents.length} incidents</span>
            </div>
            {data.incidents.length === 0 ? (
              <p className="muted">
                No incidents created yet. Link an unassigned report under Incidents to trigger group AI analysis.
              </p>
            ) : (
              data.incidents.map(renderIncidentCard)
            )}
          </section>
          <section className="panel pad stack">
            <h2>
              <ShieldAlert /> Explanation &amp; provenance inspector
            </h2>
            {!focusIncident ? (
              <p className="muted">Select or create an incident to view extracted AI intelligence.</p>
            ) : !focusIntel ? (
              <div className="stack">
                <p className="muted">
                  Load the server intelligence history and rule breakdown for incident {short(focusIncident.incident_id)}.
                </p>
                <Button
                  disabled={disabled}
                  onClick={() => onRun(() => onInspectIncident(focusIncident.incident_id))}
                >
                  <BrainCircuit /> Inspect AI intelligence
                </Button>
              </div>
            ) : (
              <AiExplanationCard incident={focusIncident} intel={focusIntel} />
            )}
          </section>
        </div>
        <LiveSosAnalyzer disabled={disabled} onRun={onRun} requestApi={requestApi} />
      </div>
    )
  }

  return (
    <section className="panel pad stack">
      <div className="between flex-wrap gap-2">
        <h2>
          <Activity /> Incident review
        </h2>
        <div className="ops-actions">
          {unassignedCount > 0 && (
            <span className="badge amber">
              <AlertTriangle /> {unassignedCount} unassigned report(s)
            </span>
          )}
          {onOpenSection && mode === 'overview' && (
            <Button size="sm" variant="outline" onClick={() => onOpenSection('#incidents')}>
              Full triage workspace
            </Button>
          )}
        </div>
      </div>

      {expandedWorkspace && (
        <div className="between flex-wrap gap-2">
          <div className="search">
            <Search />
            <input
              type="search"
              aria-label="Filter incidents or reports"
              placeholder="Filter ID or status"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </div>
          <div className="ops-actions" role="group" aria-label="Filter triage queue">
            {(
              [
                ['all', 'All'],
                ['review', 'Needs review'],
                ['unassigned', `Unassigned (${unassignedCount})`],
              ] as const
            ).map(([key, labelText]) => (
              <Button
                key={key}
                type="button"
                size="sm"
                variant={filter === key ? 'default' : 'outline'}
                onClick={() => setFilter(key)}
              >
                {labelText}
              </Button>
            ))}
          </div>
        </div>
      )}

      {expandedWorkspace && mode === 'incidents' && candidateClusters.length > 0 && (
        <div className="ops-ai-box stack-tight">
          <div className="between flex-wrap gap-2">
            <strong className="teal">
              Advisory candidate cluster review ({candidateClusters.length})
            </strong>
            <span className="ops-tag amber">Requires coordinator confirmation · Never auto-merged</span>
          </div>
          <small className="muted">
            Grouped provisionally by emergency category, time window, and area/GPS proximity. Counts are
            never automatically summed across witness reports.
          </small>
          {candidateClusters.map((cluster) => (
            <div key={cluster.clusterId} className="ops-row stack-tight">
              <div className="between flex-wrap gap-2">
                <b>
                  {cluster.clusterId} · {cluster.members.length} unassigned SOS reports · cohesion{' '}
                  {Math.round(cluster.cohesionScore * 100)}%
                </b>
                <small className="muted">
                  Window {cluster.timeSpanMinutes}m
                  {cluster.maxDiameterM !== null ? ` · max ${cluster.maxDiameterM} m` : ''}
                </small>
              </div>
              <div className="ops-tags">
                {cluster.areaHints.map((area) => (
                  <span key={area} className="ops-tag">
                    Area: {area}
                  </span>
                ))}
                {cluster.sharedNeeds.map((need) => (
                  <span key={need} className="ops-tag teal">
                    Need: {readable(need)}
                  </span>
                ))}
                {cluster.sharedCategories.map((cat) => (
                  <span key={cat} className="ops-tag">
                    {readable(cat)}
                  </span>
                ))}
              </div>
              {cluster.explanation.map((line) => (
                <small key={line} className="muted">
                  {line}
                </small>
              ))}
              <div className="ops-actions">
                <Button
                  type="button"
                  size="sm"
                  disabled={disabled}
                  onClick={() =>
                    onRun(async () => {
                      const newIncidentId = uuid()
                      await requestApi(
                        '/reports/' + cluster.anchor.event_id + '/incident',
                        {
                          schema_version: 1,
                          change_id: uuid(),
                          incident_id: newIncidentId,
                          create_incident: true,
                          expected_version: cluster.anchor.link_version,
                        },
                        'PUT',
                      )
                      for (const member of cluster.members.slice(1)) {
                        await requestApi(
                          '/reports/' + member.event_id + '/incident',
                          {
                            schema_version: 1,
                            change_id: uuid(),
                            incident_id: newIncidentId,
                            expected_version: member.link_version,
                          },
                          'PUT',
                        )
                      }
                      await onRefresh()
                    })
                  }
                >
                  Confirm cluster → Create incident
                </Button>
                {data.incidents.slice(0, 2).map((inc) => (
                  <Button
                    key={inc.incident_id}
                    type="button"
                    size="sm"
                    variant="outline"
                    disabled={disabled}
                    onClick={() =>
                      onRun(async () => {
                        for (const member of cluster.members) {
                          await requestApi(
                            '/reports/' + member.event_id + '/incident',
                            {
                              schema_version: 1,
                              change_id: uuid(),
                              incident_id: inc.incident_id,
                              expected_version: member.link_version,
                            },
                            'PUT',
                          )
                        }
                        await onRefresh()
                      })
                    }
                  >
                    Link cluster to {short(inc.incident_id)}
                  </Button>
                ))}
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={() =>
                    setDismissedClusters((prev) => ({ ...prev, [cluster.clusterId]: true }))
                  }
                >
                  Dismiss suggestion
                </Button>
              </div>
            </div>
          ))}
        </div>
      )}

      {filteredIncidents.length === 0 ? (
        <p className="muted">No incidents match the current view.</p>
      ) : (
        filteredIncidents.map(renderIncidentCard)
      )}

      {renderReportsList(expandedWorkspace)}
    </section>
  )
}

