import { type FormEvent, useEffect, useState } from 'react'
import {
  CheckCircle2,
  CloudUpload,
  Crosshair,
  Download,
  Droplets,
  HeartPulse,
  House,
  LifeBuoy,
  MapPin,
  QrCode,
  ShieldAlert,
  Users,
  Utensils,
} from 'lucide-react'
import { directory, enqueue, type DeviceGps } from '@/outbox'
import { disaster,exerciseMode } from '@/api/operational'
import { demo } from '@/api/client'
import type { CitizenSync } from '@/useCitizenSync'
import { ReceiptQrTools } from '@/components/ops/ReceiptQrTools'
import {Account, Connection, Requests, label} from '@/components/SyncPanel'
import { Button } from '@/components/ui/button'
import { clock } from '@/lib/utils'

const needs = [
  { name: 'Rescue', icon: LifeBuoy },
  { name: 'Medical', icon: HeartPulse },
  { name: 'Water', icon: Droplets },
  { name: 'Food', icon: Utensils },
  { name: 'Shelter', icon: House },
]
export function Citizen({
  sync,
  shell,
  canInstall,
  onInstall,
}: {
  sync: CitizenSync
  shell: string
  canInstall?: boolean
  onInstall?: () => Promise<void>
}) {
  const [categories, choose] = useState<string[]>([])
  const [description, write] = useState('')
  const [population, setPopulation] = useState('')
  const [village, select] = useState('')
  const [gps, setGps] = useState<DeviceGps | null>(null)
  const [includeGpsText, setIncludeGpsText] = useState(!disaster)
  const [gpsBusy, setGpsBusy] = useState(false)
  const [gpsNote, setGpsNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [saved, setSaved] = useState('')
  const [citizenTab, setCitizenTab] = useState<'sos' | 'qr' | 'corroboration'>('sos')
  const queue = sync.queue
  const recent = queue.items?.find(r=>r.event_id===saved)
  const gpsLine =
    gps && includeGpsText && !disaster
      ? `GPS: ${gps.latitude.toFixed(5)}, ${gps.longitude.toFixed(5)} (±${Math.round(gps.accuracy_m)}m @ ${gps.captured_at}).`
      : ''
  const text = [
    description,
    categories.length ? 'Needs: ' + categories.join(', ') + '.' : '',
    population ? population + ' people affected.' : '',
    gpsLine,
  ]
    .filter(Boolean)
    .join('\n')
  const showQueue = () => {
    setCitizenTab('sos')
    setTimeout(() => document.getElementById('queue')?.focus(), 0)
  }
  useEffect(() => {
    if (location.hash.endsWith('/queue')) showQueue()
  }, [])
  function captureGps() {
    if (gpsBusy) return
    if (!('geolocation' in navigator)) {
      setGpsNote('Browser geolocation unavailable — manual area selection above remains active.')
      return
    }
    setGpsBusy(true)
    setGpsNote('Requesting device location permission…')
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        const next: DeviceGps = {
          latitude: pos.coords.latitude,
          longitude: pos.coords.longitude,
          accuracy_m: Number.isFinite(pos.coords.accuracy) ? Math.round(pos.coords.accuracy) : 0,
          captured_at: new Date(pos.timestamp || Date.now()).toISOString().replace(/\.\d+Z$/, 'Z'),
        }
        setGps(next)
        setIncludeGpsText(true)
        setGpsNote('')
        setGpsBusy(false)
      },
      (err) => {
        const reason =
          err.code === 1
            ? 'Location permission declined — manual area selection above works normally.'
            : err.code === 3
              ? 'GPS fix timed out — keep manual area selection above.'
              : 'Device location unavailable — use manual area selection above.'
        setGpsNote(reason)
        setGpsBusy(false)
      },
      { enableHighAccuracy: true, timeout: 8000, maximumAge: 60000 },
    )
  }
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (busy||!sync.scope) return
    setSaved('')
    if (!village) return setError('Choose your location before saving.')
    if (!description.trim()) return setError('Describe what happened before saving.')
    if (text.length > 4000)
      return setError('Shorten the message to fit 4,000 characters including selected details.')
    setError('')
    setBusy(true)
    try {
      const id = await enqueue(text, village, sync.scope, disaster&&!includeGpsText?null:gps)
      choose([])
      write('')
      setPopulation('')
      select('')
      setGps(null)
      setIncludeGpsText(!disaster)
      setGpsNote('')
      setSaved(id)
    } catch {
      setError(
        'Could not save. Check browser storage and use HTTPS or localhost. Your message is still here.',
      )
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="citizen stack">
      <div className="between flex-wrap gap-2">
        <h1>Report an emergency</h1>
        <div className="flex items-center gap-2">
          {canInstall && onInstall && (
            <Button type="button" size="sm" variant="outline" onClick={() => void onInstall()}>
              <Download />
              Install app
            </Button>
          )}
          <span className="source">{disaster?(exerciseMode?'Synthetic drill':'Guest SOS'):demo?'Test server':'Flood exercise'}</span>
        </div>
      </div>
      <p className="notice amber">
        {disaster?(exerciseMode?'Synthetic drill. Use fictional reports only.':'Guest reports sync with the operation when online.'):demo?'Fictional reports only. This exercise syncs with a local test server.':'Exercise only. Online reports sync with the configured server.'} Saving on this device does not contact emergency services or use device-to-device mesh radio.
      </p>
      <Connection sync={sync} shell={shell}/>
      <div className="tab-bar" role="tablist" aria-label="Citizen workspace tools">
        <button
          type="button"
          role="tab"
          aria-selected={citizenTab === 'sos'}
          className={'btn btn-small ' + (citizenTab === 'sos' ? 'btn-primary' : 'btn-outline')}
          onClick={() => setCitizenTab('sos')}
        >
          <ShieldAlert /> SOS &amp; My Requests
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={citizenTab === 'qr'}
          className={'btn btn-small ' + (citizenTab === 'qr' ? 'btn-primary' : 'btn-outline')}
          onClick={() => setCitizenTab('qr')}
        >
          <QrCode /> Verify QR receipt
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={citizenTab === 'corroboration'}
          className={'btn btn-small ' + (citizenTab === 'corroboration' ? 'btn-primary' : 'btn-outline')}
          onClick={() => setCitizenTab('corroboration')}
        >
          <Users /> Corroboration
        </button>
      </div>
      {citizenTab === 'qr' && (
        <section className="panel pad stack min-w-0">
          <div className="stack-tight">
            <h2>Verify signed relief delivery QR receipt</h2>
            <small className="muted">
              Scan, upload, or paste a delivery receipt QR offline using this device&apos;s cached trusted
              Ed25519 keys. Signature checks server record integrity only; inspect supplies before signing
              physical confirmation.
            </small>
          </div>
          <ReceiptQrTools
            online={sync.online}
            defaultDisasterId={disaster || 'cd5601cb-79ba-4cc4-91c0-7dcaeeee0001'}
            compact
          />
        </section>
      )}
      {citizenTab === 'corroboration' && (
        <section className="panel pad stack">
          <div className="stack-tight">
            <h2>Independent community corroboration</h2>
            <p className="notice amber">
              Lightweight citizen upvoting is disabled by design until dedicated v0.2 backend
              deduplication contracts (<code>POST /api/disasters/&#123;id&#125;/reports/&#123;event_id&#125;/corroborate</code>) are
              approved — anonymous vote counters cannot prove independent witnesses.
            </p>
            <small className="muted">
              How corroboration works today: every separate synced SOS report with unique client UUID
              and timestamp feeds the backend <code>source-decay-v1</code> fusion &amp;{' '}
              <code>candidate-cluster-v1</code> triage pipeline, where coordinators review opposing and
              supporting reports without altering your original submission.
            </small>
          </div>
          <div className="meter-card stack-tight">
            <strong>Submit a separate witness / status update (real synced SOS)</strong>
            <small className="muted">
              Pre-fills a new device-queued report with its own UUID so corrections or counter-observations
              are durably preserved alongside earlier messages.
            </small>
            <div className="flex gap-2 flex-wrap">
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => {
                  write('Corroborating witness update: conditions match earlier flooded area report.')
                  setCitizenTab('sos')
                }}
              >
                Confirm flooded / urgent conditions
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => {
                  write('Condition update: road / situation changed since earlier report — ')
                  setCitizenTab('sos')
                }}
              >
                Report changed or opposing conditions
              </Button>
            </div>
          </div>
        </section>
      )}
      {citizenTab === 'sos' && !disaster&&!demo&&<Account sync={sync}/>}
      {citizenTab === 'sos' && sync.scope && <>
      <button className="between queue-link" onClick={showQueue}>
        <span>
          <CloudUpload /> My requests
        </span>
        {queue.error ? 'Unavailable' : (queue.pending ?? '…') + ' pending'}
      </button>
      <form
        onSubmit={submit}
        className="panel pad stack"
        onChange={() => {
          setSaved('')
          setError('')
        }}
      >
        <fieldset disabled={busy} className="stack">
          <label>
            <span>
              <MapPin /> Where are you?
            </span>
            <select value={village} required onChange={(e) => select(e.target.value)}>
              <option value="" disabled>
                Choose your area
              </option>
              {directory.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            What happened?
            <textarea
              rows={3}
              maxLength={4000}
              required
              value={description}
              onChange={(e) => write(e.target.value)}
              placeholder="Describe the danger and any nearby landmark."
            />
          </label>
          <fieldset>
            <legend>
              What do you need? <small>Optional</small>
            </legend>
            <div className="choices">
              {needs.map(({ name, icon: Icon }) => (
                <button
                  key={name}
                  type="button"
                  aria-pressed={categories.includes(name)}
                  onClick={() => {
                    setSaved('')
                    choose(
                      categories.includes(name)
                        ? categories.filter((n) => n !== name)
                        : [...categories, name],
                    )
                  }}
                >
                  <Icon />
                  {name}
                </button>
              ))}
            </div>
          </fieldset>
          <label>
            People affected <small>Optional</small>
            <input
              type="number"
              inputMode="numeric"
              min="1"
              step="1"
              max="9007199254740991"
              value={population}
              onChange={(e) => setPopulation(e.target.value)}
              placeholder="Leave blank if unsure"
            />
          </label>
          <div className="meter-card">
            <div className="between flex-wrap gap-2">
              <span>
                <Crosshair className="inline mr-1" /> Device GPS <small className="muted">Optional</small>
              </span>
              <div className="flex gap-2">
                <Button type="button" size="sm" variant="outline" disabled={gpsBusy} onClick={captureGps}>
                  {gpsBusy ? 'Locating…' : gps ? 'Update GPS' : 'Capture device GPS'}
                </Button>
                {gps && (
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    onClick={() => {
                      setGps(null)
                      setGpsNote('')
                    }}
                  >
                    Remove GPS
                  </Button>
                )}
              </div>
            </div>
            {gps ? (
              <div className="stack-tight">
                <small className="teal">
                  {gps.latitude.toFixed(5)}° N, {gps.longitude.toFixed(5)}° E · ±{Math.round(gps.accuracy_m)} m ·{' '}
                  {clock(gps.captured_at)} UTC
                </small>
                <label className="flex gap-2 items-center">
                  <input
                    type="checkbox"
                    checked={includeGpsText}
                    onChange={(e) => setIncludeGpsText(e.target.checked)}
                  />
                  {disaster?'Send this precise GPS fix with the report':'Include rounded GPS coordinates in report text'}
                </label>
              </div>
            ) : (
              <small className="muted">
                {gpsNote || 'Works offline via browser GPS with manual area selection as fallback.'}
              </small>
            )}
          </div>
          <small className="muted">
            Voice notes and photo attachments are planned for a future release after server media contracts are agreed.
          </small>
          <Button type="submit" variant="destructive" className="sos" disabled={busy || queue.error}>
            <ShieldAlert />
            {busy ? 'Saving…' : 'Save SOS to device'}
          </Button>
        </fieldset>
        {error && (
          <p role="alert" className="red">
            {error}
          </p>
        )}
        {saved && (
          <p role="status" className="notice teal">
            <CheckCircle2 /> Saved locally · {saved.slice(0, 8)} · {recent?label(recent):'Pending synchronization'}. No responder has been dispatched by this app.
          </p>
        )}
      </form>
      <Requests sync={sync}/>
      </>}
    </div>
  )
}
