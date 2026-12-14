import { Radio, ShieldAlert } from 'lucide-react'
import { Button } from '@/components/ui/button'
import {
  cmd,
  percent,
  zoneClassificationLabel,
  zoneTone,
  type Board,
  type ZoneAssessmentDetail,
} from '@/types/operations'

export function SilentZoneWorkspace({
  data,
  zoneDetails,
  disabled,
  compact = false,
  onRun,
  requestApi,
  onRefresh,
  onOpenSection,
}: {
  data: Board
  zoneDetails: ZoneAssessmentDetail[]
  disabled: boolean
  compact?: boolean
  onRun: (fn: () => Promise<void>) => Promise<void>
  requestApi: <T>(url: string, body?: object, method?: string) => Promise<T>
  onRefresh: () => Promise<void>
  onOpenSection?: (hash: string) => void
}) {
  const silentZones = data.zones.filter((z) => z.outreach_candidate)

  if (compact) {
    return (
      <section className="panel pad stack-tight">
        <div className="between flex-wrap gap-2">
          <h2>
            <Radio className="purple" /> Silent-zone alerts
          </h2>
          {onOpenSection && (
            <Button size="sm" variant="outline" onClick={() => onOpenSection('#silent-zones')}>
              Silent zones ({data.zones.length})
            </Button>
          )}
        </div>
        {silentZones.length === 0 ? (
          <small className="muted">No disconnected silent-zone candidates flagged currently.</small>
        ) : (
          silentZones.map((z) => {
            const zd =
              zoneDetails.find((a) => a.zone_id === z.zone_id && !a.stale) ??
              zoneDetails.find((a) => a.zone_id === z.zone_id)
            return (
              <div key={z.zone_id} className="ops-row stack-tight">
                <div className="between flex-wrap gap-2">
                  <b className="purple">{z.name} · Investigate</b>
                  <span className="ops-tag purple">
                    {z.estimated_risk ?? 'unknown'} · {z.freshness ?? 'unassessed'}
                  </span>
                </div>
                <small className="muted">
                  {zd?.recommended_action ??
                    'Ask the coordinator for an alternate-channel welfare check.'}
                </small>
              </div>
            )
          })
        )}
      </section>
    )
  }

  return (
    <section className="panel pad stack">
      <div className="between flex-wrap gap-2">
        <h2>
          <Radio className="purple" /> Silent-zone review
        </h2>
        <Button
          variant="outline"
          disabled={disabled}
          onClick={() =>
            onRun(async () => {
              await requestApi('/zones/assess', { schema_version: 1 })
              await onRefresh()
            })
          }
        >
          Reassess zones
        </Button>
      </div>

      <p className="notice purple">
        <ShieldAlert /> Missing reports establish neither safety nor confirmed casualties. Disconnected
        high-hazard zones require alternate-channel outreach.
      </p>

      {data.zones.map((z) => {
        const zd =
          zoneDetails.find((a) => a.zone_id === z.zone_id && !a.stale) ??
          zoneDetails.find((a) => a.zone_id === z.zone_id)
        const tone = zoneTone(z)
        return (
          <div key={z.name} className="ops-row stack-tight">
            <div className="between flex-wrap gap-2">
              <b className={z.outreach_candidate ? 'purple' : ''}>
                {z.name} · {z.outreach_candidate ? 'Investigate' : zoneClassificationLabel(z.classification, z.outreach_candidate)}
              </b>
              <div className="ops-tags">
                <span className={`ops-tag ${tone}`}>
                  {zoneClassificationLabel(z.classification, z.outreach_candidate)}
                </span>
                <span className="ops-tag">Risk: {z.estimated_risk ?? 'Unknown'}</span>
                <span className="ops-tag">Freshness: {z.freshness ?? 'Unassessed'}</span>
                {zd && zd.confidence !== null && (
                  <span className="ops-tag">Coverage: {percent(zd.confidence)}</span>
                )}
              </div>
            </div>

            {zd?.recommended_action && <p>{zd.recommended_action}</p>}
            <small className="muted">
              {z.observed_at ? `As assessed · ${new Date(z.observed_at).toLocaleString()}` : 'Not assessed yet'}
              {zd?.stale ? ' · Stale after telemetry update' : ''}
            </small>

            {zd && zd.reason_codes.length > 0 && (
              <details>
                <summary>Reasoning &amp; telemetry factors ({zd.reason_codes.length})</summary>
                <small className="muted block" style={{ marginTop: 6 }}>
                  {zd.reason_codes.join(' · ')}
                </small>
              </details>
            )}

            <details>
              <summary>Update telemetry</summary>
              <form
                className="stack"
                onSubmit={(event) => {
                  event.preventDefault()
                  const form = new FormData(event.currentTarget)
                  const connStatus = String(form.get('connectivity_status')) as
                    | 'unknown'
                    | 'confirmed_loss'
                    | 'degraded'
                    | 'connected'
                  const popRaw = String(form.get('population_estimate')).trim()
                  const hazRaw = String(form.get('hazard_severity')).trim()
                  const connRaw = String(form.get('connectivity_estimate')).trim()
                  const covRaw = String(form.get('evidence_coverage')).trim()
                  void onRun(async () => {
                    await requestApi(
                      '/zones/' + z.zone_id + '/telemetry',
                      {
                        ...cmd(zd?.zone_version ?? 1),
                        connectivity_status: connStatus,
                        connectivity_estimate:
                          connStatus === 'unknown' || !connRaw ? null : Number(connRaw),
                        hazard_severity: hazRaw ? Number(hazRaw) : null,
                        population_estimate: popRaw ? Number(popRaw) : null,
                        evidence_coverage: covRaw ? Number(covRaw) : null,
                        last_observation_at: new Date().toISOString(),
                      },
                      'PUT',
                    )
                    await onRefresh()
                  })
                }}
              >
                <label>
                  Connectivity status
                  <select name="connectivity_status" defaultValue="degraded">
                    <option value="unknown">Unknown (not assumed offline)</option>
                    <option value="confirmed_loss">Confirmed communications loss</option>
                    <option value="degraded">Degraded connectivity</option>
                    <option value="connected">Connected</option>
                  </select>
                </label>
                <label>
                  Connectivity estimate (0–1, blank if unknown)
                  <input
                    type="number"
                    step="0.01"
                    min="0"
                    max="1"
                    name="connectivity_estimate"
                    defaultValue="0.1"
                  />
                </label>
                <label>
                  Hazard severity (0–1)
                  <input
                    type="number"
                    step="0.01"
                    min="0"
                    max="1"
                    name="hazard_severity"
                    defaultValue="0.85"
                  />
                </label>
                <label>
                  Population estimate
                  <input type="number" min="1" name="population_estimate" defaultValue="1200" />
                </label>
                <label>
                  Evidence coverage (0–1)
                  <input
                    type="number"
                    step="0.01"
                    min="0"
                    max="1"
                    name="evidence_coverage"
                    defaultValue="0.2"
                  />
                </label>
                <Button type="submit" disabled={disabled}>
                  Save zone telemetry
                </Button>
              </form>
            </details>
          </div>
        )
      })}
    </section>
  )
}
