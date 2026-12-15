import { useState } from 'react'
import {
  Activity,
  ArrowRight,
  Boxes,
  BrainCircuit,
  ChevronRight,
  CircleAlert,
  CloudUpload,
  Construction,
  History,
  ListOrdered,
  RadioTower,
  Search,
  Siren,
  TriangleAlert,
  WifiOff,
  type LucideIcon,
} from 'lucide-react'
import { type Operations, demo } from '@/api/client'
import { clock, code, go, pct, words } from '@/lib/utils'
import { Priority, SiteDetail } from '@/components/Details'
import { RegionMap, type GpsCapture } from '@/components/RegionMap'
import { Button } from '@/components/ui/button'

type Alert = { icon: LucideIcon; color: string; title: string; copy: string; action: () => void }
function alerts(ops: Operations, open: (id: string) => void): Alert[] {
  const items: Alert[] = []
  for (const r of ops.active.filter((r) => r.emergency)) {
    items.push({
      color: 'red',
      icon: TriangleAlert,
      title: 'Emergency review required',
      copy: r.village.name + ' · ' + r.text,
      action: () => open(r.village_id),
    })
  }
  for (const zone of ops.potential_silent_zones) {
    const v = ops.villages.find((v) => v.id === zone.village_id)!
    items.push({
      color: 'purple',
      icon: WifiOff,
      title: 'Silent zone · ' + v.name,
      copy:
        pct(v.hazard_severity) +
        ' hazard exposure and ' +
        pct(v.connectivity_estimate) +
        ' estimated connectivity.',
      action: () => go('intelligence', v.id),
    })
  }
  if (ops.closed.length)
    items.push({
      color: 'amber',
      icon: Construction,
      title: ops.closed.length + ' road closures',
      copy:
        ops.closed
          .map((r) => ops.name(r.source_node_id) + ' to ' + ops.name(r.destination_node_id))
          .join(' and ') + '.',
      action: () => go('logistics'),
    })
  for (const r of ops.active.filter((r) => r.detail?.evidence?.contradictory)) {
    items.push({
      color: 'amber',
      icon: CircleAlert,
      title: 'Conflicting evidence',
      copy: r.village.name + ' · Check dissenting observations.',
      action: () => go('intelligence', r.id),
    })
  }
  return items
}

function Timeline({ ops }: { ops: Operations }) {
  const events = [
    ...ops.cases.map((r) => ({
      id: r.id,
      at: r.observed_at,
      title: 'SOS reported · ' + r.village.name,
      color: r.emergency ? 'red' : 'teal',
    })),
    ...ops.blockages.map((b) => ({
      id: b.id,
      at: b.observed_at,
      title: 'Road ' + code(b.road_id) + ' reported blocked',
      color: 'amber',
    })),
  ].sort((a, b) => b.at.localeCompare(a.at))
  return (
    <section className="panel">
      <div className="panel-head">
        <h2>
          <History />
          Operational timeline
        </h2>
        <small>UTC</small>
      </div>
      <ol className="timeline">
        {events.map((e) => (
          <li key={e.id}>
            <time dateTime={e.at} title={e.at}>
              {clock(e.at)}
            </time>
            <i className={e.color} />
            {e.title}
          </li>
        ))}
      </ol>
      {!events.length && <p className="pad muted">No observations yet.</p>}
    </section>
  )
}

export function Command({
  ops,
  available,
  pending,
  gpsPoints = [],
}: {
  ops: Operations
  available: number
  pending: number | string
  gpsPoints?: GpsCapture[]
}) {
  const [selected, open] = useState('')
  const [query, search] = useState('')
  const [onlyCritical, setOnlyCritical] = useState(false)
  const [villageFilter, setVillageFilter] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const [expanded, setExpanded] = useState(false)
  const warnings = alerts(ops, open)
  const critical = ops.active.filter((r) => r.emergency)
  const rows = ops.active.filter(
    (r) =>
      (!onlyCritical || r.emergency) &&
      (!villageFilter || r.village_id === villageFilter) &&
      (!statusFilter || r.status === statusFilter) &&
      [r.village.name, r.text, r.id, r.detail?.sos.analysis.needs.join(' ')]
        .join(' ')
        .toLowerCase()
        .includes(query.trim().toLowerCase()),
  )
  const totalDemand = ops.demands.reduce((sum, d) => sum + d.quantity, 0)
  const metrics = [
    {
      text: 'Active incidents',
      value: ops.active.length,
      icon: Activity,
      tone: 'teal',
      link: '#incidents',
    },
    {
      text: 'Critical emergencies',
      value: demo ? critical.length : '—',
      icon: Siren,
      tone: 'red',
      link: '#intelligence',
    },
    {
      text: 'Silent zones',
      value: ops.potential_silent_zones.length,
      icon: RadioTower,
      tone: 'purple',
      link: '#intelligence/' + (ops.potential_silent_zones[0]?.village_id ?? ''),
    },
    {
      text: 'Available units',
      value: available,
      icon: Boxes,
      tone: 'blue',
      link: '#logistics',
      note: totalDemand ? totalDemand + ' demanded' : undefined,
    },
    {
      text: 'Pending sync',
      value: pending,
      icon: CloudUpload,
      tone: 'amber',
      link: demo ? '#citizen/queue' : '',
      note: demo ? 'Local test server' : undefined,
    },
  ]
  return (
    <div className="stack command">
      <div className="status-strip">
        <span>
          <i className={demo ? 'amber' : 'teal'} />
          {demo
            ? `Synthetic flood-v1 (${clock(ops.as_of)} UTC) · Responder telemetry & live sync pending backend`
            : `Connected to configured API snapshot (${clock(ops.as_of)} UTC)`}
        </span>
        {totalDemand > 0 && (
          <span className="muted">
            Inventory: {ops.inventory.map((i) => i.on_hand - i.reserved + ' ' + words(i.sku).toLowerCase()).join(' · ')} vs{' '}
            {totalDemand} units requested
          </span>
        )}
      </div>
      <div className="metrics panel">
        {metrics.map(({ text, value, icon: Icon, tone, link, note }) => (
          <a
            key={text}
            href={link || undefined}
            onClick={(e) => {
              if (link === '#incidents') {
                e.preventDefault()
                document.getElementById('incidents')?.focus()
              }
            }}
          >
            <span className={'symbol ' + tone}>
              <Icon />
            </span>
            <div>
              <span>{text}</span>
              <strong className={tone === 'red' || tone === 'purple' ? tone : ''}>{value}</strong>
              {note && <small>{note}</small>}
            </div>
          </a>
        ))}
      </div>
      <div className="split">
        <RegionMap ops={ops} selectedId={selected} gpsPoints={gpsPoints} onSelect={open} />
        <section className="panel alerts">
          <div className="panel-head">
            <h2>
              <BrainCircuit />
              Intelligence alerts
            </h2>
            <span className="count">{warnings.length}</span>
          </div>
          <div className="alert-scroll">
            {warnings
              .slice(0, expanded ? undefined : 4)
              .map(({ icon: Icon, color, title, copy, action }, i) => (
                <button key={i} onClick={action} className="alert">
                  <span className={'symbol ' + color}>
                    <Icon />
                  </span>
                  <span>
                    <strong>{title}</strong>
                    <small>{copy}</small>
                  </span>
                  <ChevronRight />
                </button>
              ))}
            {!warnings.length && <p className="pad muted">No intelligence alerts in this snapshot.</p>}
          </div>
          {warnings.length > 4 && (
            <button className="more" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
              {expanded ? 'Show fewer alerts' : 'View all ' + warnings.length + ' alerts'}
              <ArrowRight />
            </button>
          )}
        </section>
      </div>
      <div className="split">
        <section id="incidents" tabIndex={-1} className="panel incidents">
          <div className="panel-head">
            <h2>
              <ListOrdered />
              Prioritized incidents
            </h2>
            <div className="flex gap-2 items-center flex-wrap">
              {demo && (
                <Button
                  size="sm"
                  variant={onlyCritical ? 'default' : 'outline'}
                  aria-pressed={onlyCritical}
                  onClick={() => setOnlyCritical(!onlyCritical)}
                >
                  {onlyCritical ? 'Showing critical' : 'Critical (' + critical.length + ')'}
                </Button>
              )}
              <select
                className="compact-select"
                aria-label="Filter by village"
                value={villageFilter}
                onChange={(e) => setVillageFilter(e.target.value)}
              >
                <option value="">All villages</option>
                {ops.villages.map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.name}
                  </option>
                ))}
              </select>
              <select
                className="compact-select"
                aria-label="Filter by status"
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
              >
                <option value="">All statuses</option>
                <option value="received">Received</option>
                <option value="triaged">Triaged</option>
                <option value="resolved">Resolved</option>
              </select>
              <label className="search">
                <Search />
                <input
                  type="search"
                  value={query}
                  onChange={(e) => search(e.target.value)}
                  placeholder="Search"
                  aria-label="Find incident"
                />
              </label>
            </div>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Location</th>
                  <th>Need</th>
                  <th>Review</th>
                  <th>Priority / 100</th>
                  <th>Status</th>
                  <th aria-label="Details" />
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.id} onClick={() => open(r.village_id)}>
                    <td>
                      <button className="text-left">
                        <b>{r.village.name}</b>
                        <small>SOS-{code(r.id)}</small>
                      </button>
                    </td>
                    <td>{r.detail?.sos.analysis.needs.map(words).join(', ') ?? 'Unknown'}</td>
                    <td>
                      <Priority item={r} />
                    </td>
                    <td>
                      <b>{r.priority?.toFixed(1) ?? '—'}</b>
                    </td>
                    <td>{words(r.status)}</td>
                    <td>
                      <ChevronRight />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {!rows.length && (
            <div className="pad">
              {query || onlyCritical || villageFilter || statusFilter ? (
                <Button
                  variant="ghost"
                  onClick={() => {
                    search('')
                    setOnlyCritical(false)
                    setVillageFilter('')
                    setStatusFilter('')
                  }}
                >
                  No matches · Clear search &amp; filters
                </Button>
              ) : (
                'No active reports in this snapshot.'
              )}
            </div>
          )}
        </section>
        <Timeline ops={ops} />
      </div>
      {selected && <SiteDetail ops={ops} id={selected} close={() => open('')} />}
    </div>
  )
}
