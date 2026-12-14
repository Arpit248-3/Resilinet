import { lazy, Suspense, useEffect, useState } from 'react'
import { CalendarDays, Clock3, Database, RefreshCw, Waves } from 'lucide-react'
import { demo, loadOperations, type Operations } from './api/client'
import { useQueue } from './outbox'
import { clock, day } from './lib/utils'
import { Button } from './components/ui/button'
import { Command } from './screens/Command'
import type { GpsCapture } from './components/RegionMap'
import type { navigation } from './navigation'

const Intelligence = lazy(() => import('./screens/Intelligence'))
const Logistics = lazy(() => import('./screens/Logistics'))
const Verification = lazy(() => import('./screens/Verification'))
const Simulation = lazy(() => import('./screens/Simulation'))
const Responder = lazy(() => import('./screens/Responder').then((m) => ({ default: m.Responder })))

export default function Console({
  screen,
  focus,
  rawScreen,
  opsToken,
  opsRole,
}: {
  screen: (typeof navigation)[number]
  focus?: string
  rawScreen?: string
  opsToken?: string
  opsRole?: string
}) {
  const [ops, setOps] = useState<Operations>()
  const [error, setError] = useState('')
  const [token, setToken] = useState('')
  const [revision, refresh] = useState(0)
  const [holds, setHolds] = useState<Record<string, number>>({})
  const queue = useQueue(demo)
  useEffect(() => {
    const ctrl = new AbortController()
    setError('')
    setOps(undefined)
    loadOperations(ctrl.signal, token)
      .then((result) => {
        if (!ctrl.signal.aborted) setOps(result)
      })
      .catch((e) => {
        if (!ctrl.signal.aborted)
          setError(
            e.message?.startsWith('Snapshot request failed')
              ? e.message
              : 'Unable to load or validate the ' +
                  (demo
                    ? 'exercise data.'
                    : 'incident snapshot. Check your connection and API settings.'),
          )
      })
    return () => ctrl.abort()
  }, [revision, token])
  if (error)
    return (
      <section className="state">
        <h1>Workspace unavailable</h1>
        <p role="alert">{error}</p>
        {!demo && (
          <form
            className="stack"
            onSubmit={(e) => {
              e.preventDefault()
              setToken(String(new FormData(e.currentTarget).get('token')))
              refresh((n) => n + 1)
            }}
          >
            <label>
              API bearer token
              <input type="password" required name="token" autoComplete="off" />
            </label>
            <Button type="submit">Load authorized snapshot</Button>
          </form>
        )}
        <Button variant="outline" onClick={() => refresh((n) => n + 1)}>
          <RefreshCw />
          Retry
        </Button>
      </section>
    )
  if (!ops)
    return (
      <div role="status" aria-label="Loading incident snapshot" className="workspace stack">
        <div className="page-head">
          <div className="skeleton skeleton-title" />
          <div className="skeleton skeleton-chip" />
        </div>
        <div className="panel pad stack">
          <div className="skeleton skeleton-line wide" />
          <div className="skeleton skeleton-line" />
        </div>
        <div className="split">
          <div className="panel pad skeleton skeleton-block" />
          <div className="panel pad skeleton skeleton-block" />
        </div>
      </div>
    )
  const stock = ops.inventory.map((i) => ({
    ...i,
    available:
      i.on_hand -
      i.reserved -
      ops.demands
        .filter((d) => d.sku === i.sku)
        .reduce((sum, d) => sum + (holds[d.village_id + d.sku] ?? 0), 0),
  }))
  const available = stock.reduce((sum, i) => sum + i.available, 0)
  const gpsPoints: GpsCapture[] = (queue.items ?? [])
    .filter((entry) => entry.gps != null)
    .map((entry) => ({
      id: entry.event_id,
      label: `SOS-${entry.event_id.slice(0, 4)}`,
      latitude: entry.gps!.latitude,
      longitude: entry.gps!.longitude,
      accuracy_m: entry.gps!.accuracy_m,
      captured_at: entry.gps!.captured_at,
      origin: entry.state === 'acknowledged' ? 'Loopback synced' : 'Device queue',
    }))
  return (
    <div className="workspace">
      <div className="page-head">
        <div className="flex items-center gap-3 flex-wrap">
          <h1>{rawScreen === 'responder' ? 'Responder workspace' : screen.title}</h1>
          <span className="source">
            <Database />
            {demo ? 'Synthetic demo' : 'API snapshot'}
          </span>
        </div>
        <div className="cut">
          {demo && (
            <span>
              <Waves className="blue" />
              Flood response
            </span>
          )}
          <span>
            <CalendarDays />
            {day(ops.as_of)}
          </span>
          <span>
            <Clock3 />
            {clock(ops.as_of)} UTC
          </span>
          <Button
            variant="outline"
            size="icon"
            aria-label="Reload snapshot"
            title="Reload snapshot"
            onClick={() => refresh((n) => n + 1)}
          >
            <RefreshCw />
          </Button>
        </div>
      </div>
      <Suspense
        fallback={
          <div role="status" aria-label={'Opening ' + screen.label} className="stack">
            <div className="panel pad stack">
              <div className="skeleton skeleton-line wide" />
              <div className="skeleton skeleton-line" />
            </div>
            <div className="panel pad skeleton skeleton-block" />
          </div>
        }
      >
        {rawScreen === 'responder' ? (
          <Responder demoMode={demo} villageName={ops.name} />
        ) : (
          <>
            {screen.key === 'command' && (
              <Command
                ops={ops}
                available={available}
                pending={queue.error ? 'Error' : (queue.pending ?? '—')}
                gpsPoints={gpsPoints}
              />
            )}
            {screen.key === 'intelligence' && <Intelligence ops={ops} focus={focus} />}
            {screen.key === 'logistics' && (
              <Logistics ops={ops} focus={focus} stock={stock} holds={holds} setHolds={setHolds} />
            )}
            {screen.key === 'verification' && <Verification ops={ops} />}
            {screen.key === 'simulation' && <Simulation ops={ops} opsToken={opsToken} opsRole={opsRole} />}
          </>
        )}
      </Suspense>
    </div>
  )
}
