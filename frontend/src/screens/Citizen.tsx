import { type FormEvent, useEffect, useState } from 'react'
import {
  CheckCircle2,
  CloudUpload,
  Droplets,
  HeartPulse,
  House,
  LifeBuoy,
  MapPin,
  ShieldAlert,
  Utensils,
} from 'lucide-react'
import { directory, enqueue } from '@/outbox'
import { demo } from '@/api/client'
import type { CitizenSync } from '@/useCitizenSync'
import {Account, Connection, Requests, label} from '@/components/SyncPanel'
import { Button } from '@/components/ui/button'

const needs = [
  { name: 'Rescue', icon: LifeBuoy },
  { name: 'Medical', icon: HeartPulse },
  { name: 'Water', icon: Droplets },
  { name: 'Food', icon: Utensils },
  { name: 'Shelter', icon: House },
]
export function Citizen({sync,shell}:{sync:CitizenSync;shell:string}) {
  const [categories, choose] = useState<string[]>([])
  const [description, write] = useState('')
  const [population, setPopulation] = useState('')
  const [village, select] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [saved, setSaved] = useState('')
  const queue = sync.queue
  const recent = queue.items?.find(r=>r.event_id===saved)
  const text = [
    description,
    categories.length ? 'Needs: ' + categories.join(', ') + '.' : '',
    population ? population + ' people affected.' : '',
  ]
    .filter(Boolean)
    .join('\n')
  const showQueue = () => document.getElementById('queue')?.focus()
  useEffect(() => {
    if (location.hash.endsWith('/queue')) showQueue()
  }, [])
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
      const id = await enqueue(text, village,sync.scope)
      choose([])
      write('')
      setPopulation('')
      select('')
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
      <div className="between">
        <h1>Report an emergency</h1>
        <span className="source">{demo?'Test server':'Flood exercise'}</span>
      </div>
      <p className="notice amber">
        {demo?'Fictional reports only. This exercise syncs with a local test server.':'Exercise only. Online reports sync with the configured server.'} Saving on this device does not contact emergency services or use device-to-device mesh radio.
      </p>
      <Connection sync={sync} shell={shell}/>
      {!demo&&<Account sync={sync}/>}
      {sync.scope && <>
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
