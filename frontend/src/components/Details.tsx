import { ArrowRight, MapPin } from 'lucide-react'
import { type Case, type Operations } from '@/api/client'
import { clock, code, go, pct, words } from '@/lib/utils'
import { Sheet } from './ui/sheet'
import { Button } from './ui/button'

export function Priority({ item }: { item: Case }) {
  return (
    <span className={'badge ' + (item.emergency ? 'red' : item.priority == null ? 'muted' : 'amber')}>
      <i />
      {item.emergency
        ? 'Critical review'
        : item.detail
          ? words(item.detail.priority.category)
          : item.priority == null
            ? 'Unassessed'
            : 'Scored'}
    </span>
  )
}
export function IncidentDetail({ item }: { item: Case }) {
  return (
    <div className="stack">
      <div className="between">
        <Priority item={item} />
        <span className="muted">
          SOS-{code(item.id)} · {clock(item.observed_at)} UTC
        </span>
      </div>
      <blockquote>{item.text}</blockquote>
      <dl className="facts">
        <dt>Report status</dt>
        <dd>{words(item.status)}</dd>
        <dt>Extracted needs</dt>
        <dd>{item.detail?.sos.analysis.needs.map(words).join(', ') || 'Unknown'}</dd>
        <dt>People reported</dt>
        <dd>{item.detail?.sos.analysis.people_estimate ?? 'Unknown'}</dd>
        <dt>Need priority</dt>
        <dd>{item.priority == null ? 'Unscored' : item.priority.toFixed(2) + ' / 100'}</dd>
        <dt>Evidence support</dt>
        <dd>
          {item.assessment ? pct(item.assessment.evidence_confidence) + ' · heuristic' : 'Unavailable'}
        </dd>
      </dl>
      {item.detail?.evidence?.contradictory && (
        <p className="notice amber">Conflicting observations. Review the sources before acting.</p>
      )}
      {item.detail && (
        <p className={item.emergency ? 'notice red' : undefined}>
          {item.detail.priority.recommended_action}
        </p>
      )}
    </div>
  )
}
export function SiteDetail({ ops, id, close }: { ops: Operations; id: string; close: () => void }) {
  const site = ops.sites.find((s) => s.id === id)!
  const village = ops.villages.find((v) => v.id === id)
  const shelter = ops.shelters.find((v) => v.id === id)
  const reports = ops.cases.filter((r) => r.village_id === id)
  const zone = ops.potential_silent_zones.find((z) => z.village_id === id)
  const route = ops.routes[id]
  return (
    <Sheet title={site.name} close={close}>
      <div className="pad stack">
        <div className="stack-tight">
          <p className="inline-meta">
            <MapPin />
            {site.location.latitude.toFixed(4)}° N · {site.location.longitude.toFixed(4)}° E
          </p>
          <small className="muted">
            Original fixture coordinates preserved. Schematic map positions are illustrative only.
          </small>
        </div>
        {reports.map((item) => (
          <section className="stack" key={item.id}>
            <IncidentDetail item={item} />
            <Button onClick={() => go('intelligence', item.id)}>
              Review intelligence <ArrowRight />
            </Button>
          </section>
        ))}
        {village && (
          <dl className="facts">
            <dt>Population estimate</dt>
            <dd>{village.population_estimate}</dd>
            <dt>Hazard exposure</dt>
            <dd>{pct(village.hazard_severity)}</dd>
            <dt>Estimated connectivity</dt>
            <dd>{pct(village.connectivity_estimate)}</dd>
            {route && (
              <>
                <dt>Access from depot</dt>
                <dd className={route.status === 'unreachable' ? 'red' : 'teal'}>
                  {route.status === 'unreachable'
                    ? 'Unreachable'
                    : (route.distance_m! / 1000).toFixed(2) + ' km · ' + route.road_ids.length + ' legs'}
                </dd>
              </>
            )}
          </dl>
        )}
        {zone && (
          <>
            <h3 className="purple">Potential silent zone</h3>
            <p>{ops.zones[id]?.verification_task ?? zone.reasons.join(' ')}</p>
            <Button onClick={() => go('intelligence', id)}>
              Investigate zone <ArrowRight />
            </Button>
          </>
        )}
        {shelter && <p>Listed shelter capacity · {shelter.capacity} people. Occupancy unknown.</p>}
        {ops.inventory
          .filter((i) => i.depot_id === id)
          .map((i) => (
            <p key={i.sku}>
              {words(i.sku)} · {i.on_hand} on hand at snapshot
            </p>
          ))}
        {!shelter && (
          <Button
            variant="outline"
            onClick={() => {
              close()
              go('logistics', village?.id)
            }}
          >
            View logistics <ArrowRight />
          </Button>
        )}
      </div>
    </Sheet>
  )
}
