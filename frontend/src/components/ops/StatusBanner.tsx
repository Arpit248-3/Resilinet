import { RefreshCw, Wifi, WifiOff } from 'lucide-react'
import { Button } from '@/components/ui/button'
import type { Board, DependencyHealth } from '@/types/operations'

export function StatusBanner({
  title,
  online,
  asOf,
  coordinator,
  autoPoll,
  onTogglePoll,
  onRefresh,
  onSignOut,
  disabled,
  loading,
  error,
  message,
  staleHint,
  dependencies,
}: {
  title: string
  online: boolean
  asOf: string
  coordinator: boolean
  autoPoll: boolean
  onTogglePoll: (next: boolean) => void
  onRefresh: () => void
  onSignOut: () => void
  disabled: boolean
  loading: boolean
  error: string
  message: string
  staleHint?: boolean
  dependencies?: DependencyHealth
}) {
  return (
    <div className="stack-tight">
      <div className="ops-topbar between flex-wrap gap-3">
        <div className="flex items-center gap-3 flex-wrap">
          <h1>{title}</h1>
          <span className={`source ${online ? '' : 'amber'}`}>
            {online ? <Wifi /> : <WifiOff />}
            {online ? 'Connected' : 'Offline · Last known only'}
          </span>
          {dependencies && (
            <span
              className={`badge ${
                dependencies.ready && dependencies.worker === 'ready' && dependencies.receipt_worker === 'ready'
                  ? 'teal'
                  : 'amber'
              }`}
              title={`DB: ${dependencies.database} · AI worker: ${dependencies.worker} (${dependencies.worker_queue}) · Signing: ${dependencies.receipt_worker}`}
            >
              AI: {dependencies.worker} · Queue: {dependencies.worker_queue} · Signer: {dependencies.receipt_worker}
            </span>
          )}
          {staleHint && (
            <span className="badge amber">Intelligence or route updates require reassessment</span>
          )}
        </div>
        <div className="ops-actions">
          <small className={online ? 'muted' : 'amber'}>
            {online ? 'Last retrieved' : 'Cached snapshot'} ·{' '}
            {asOf ? new Date(asOf).toLocaleTimeString() : 'Awaiting data'}
          </small>
          {coordinator && (
            <label className="ops-inline-check">
              <input
                type="checkbox"
                checked={autoPoll}
                onChange={(e) => onTogglePoll(e.target.checked)}
              />
              Auto-refresh (10s)
            </label>
          )}
          <Button variant="outline" size="sm" disabled={disabled} onClick={onRefresh}>
            <RefreshCw className={loading ? 'animate-spin' : ''} />
            Refresh
          </Button>
          <Button variant="outline" size="sm" onClick={onSignOut}>
            Sign out
          </Button>
        </div>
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
    </div>
  )
}

export function OpsMetricStrip({
  counts,
  unassignedCount,
  onNavigate,
}: {
  counts: Board['counts']
  unassignedCount: number
  onNavigate?: (hash: string) => void
}) {
  const cells = [
    {
      label: 'Reports',
      value: counts.reports,
      note: unassignedCount > 0 ? `${unassignedCount} unassigned` : 'All linked',
      tone: unassignedCount > 0 ? 'amber' : 'teal',
      href: '#incidents',
    },
    {
      label: 'Incidents',
      value: counts.incidents,
      note: `${counts.high_priority} high priority`,
      tone: counts.high_priority > 0 ? 'red' : 'teal',
      href: '#incidents',
    },
    {
      label: 'Jobs pending',
      value: counts.pending_jobs,
      note: counts.pending_jobs > 0 ? 'Worker processing' : 'AI up to date',
      tone: counts.pending_jobs > 0 ? 'amber' : 'muted',
      href: '#intelligence',
    },
    {
      label: 'Silent zones',
      value: counts.silent_candidates ?? 0,
      note: (counts.silent_candidates ?? 0) > 0 ? 'Outreach needed' : 'Nominal coverage',
      tone: (counts.silent_candidates ?? 0) > 0 ? 'purple' : 'muted',
      href: '#silent-zones',
    },
    {
      label: 'Open assignments',
      value: counts.outstanding_assignments,
      note: `${counts.stale_routes} stale routes`,
      tone: counts.stale_routes > 0 ? 'amber' : 'teal',
      href: '#missions',
    },
    {
      label: 'Deliveries',
      value: counts.deliveries,
      note: `${counts.partial} partial · ${counts.complete} complete`,
      tone: 'teal',
      href: '#verification',
    },
  ]
  return (
    <section className="panel ops-kpi-strip" aria-label="Operational metrics summary">
      {cells.map((c) => (
        <a
          key={c.label}
          href={c.href}
          className="ops-kpi-cell"
          onClick={(e) => {
            if (onNavigate) {
              e.preventDefault()
              onNavigate(c.href)
            }
          }}
        >
          <span className="ops-kpi-label">{c.label}</span>
          <strong className={c.tone}>{c.value}</strong>
          <small>{c.note}</small>
        </a>
      ))}
    </section>
  )
}
