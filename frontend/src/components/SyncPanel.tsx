import { useState, type FormEvent } from 'react'
import { CloudUpload, RefreshCw, Wifi, WifiOff } from 'lucide-react'
import { disaster,guestStatus } from '@/api/operational'
import { demo } from '@/api/client'
import { SyncError } from '@/api/sync'
import { directory, includeLegacy, type Entry } from '@/outbox'
import { clock, day } from '@/lib/utils'
import type { CitizenSync } from '@/useCitizenSync'
import { Button } from './ui/button'

const failure:Record<string,string>={
  network:'Cannot reach the server. Your report is still on this device.',
  interrupted:'An earlier attempt was interrupted.',
  unavailable:'The sync service is unavailable.',
  timeout:'Server response timed out. The receipt is unknown.',
  auth:'Authorization required. Resume with the same account.',
  invalid_response:'Incomplete or invalid receipt. No changes were accepted.',
  invalid_batch:'The server rejected a batch. Checking each report separately.',
  state_conflict:'The server found different data for this ID. Ask a coordinator to review.',
  forbidden:'Access denied for this report. Ask a coordinator to review.',
  not_found:'The server could not find the selected location. Check the area.',
  validation_error:'Check the original report before submitting a corrected request.',
}
export function label(row:Entry) {
  if(row.local_only)return 'Saved locally'
  if(row.state==='sending')return 'Synchronizing'
  if(row.state==='acknowledged')return 'Received by server'
  if(row.state==='queued')return 'Pending synchronization'
  if(row.error_code==='state_conflict')return 'Conflict'
  if(row.error_code==='validation_error')return 'Failed validation'
  return 'Awaiting review'
}

function serverStatus(sync:CitizenSync){
  if(!sync.enabled)return 'Test sync requires localhost'
  if(!sync.online)return 'Server not checked offline'
  if(!sync.session)return 'Sign in to sync'
  if(sync.busy)return 'Checking server…'
  switch(sync.last){
    case 'received':return 'Last sync reached server'
    case 'network':return 'Server unreachable'
    case 'timeout':return 'Server timed out'
    case 'invalid_batch':return 'Server rejected data'
    case 'invalid_response':return 'Invalid server response'
    case 'unavailable':return 'Sync unavailable'
    case 'storage':return 'Storage error'
    case 'auth':return 'Authorization required'
    default:return 'Sync untested'
  }
}

export function Connection({sync,shell}:{sync:CitizenSync;shell:string}) {
  const Icon=sync.online?Wifi:WifiOff
  return <div className="connection" role="status">
    <span><Icon/>{sync.online?'Network online':'Network offline'}</span>
    <span>{serverStatus(sync)}</span>
    <span className={shell==='Ready offline'?'teal':'amber'}>{shell}</span>
  </div>
}

export function Account({sync}:{sync:CitizenSync}){
  const [error,setError]=useState('')
  const [busy,setBusy]=useState(false)
  async function login(e:FormEvent<HTMLFormElement>){
    e.preventDefault()
    setBusy(true);setError('')
    const form=e.currentTarget
    const data=new FormData(form)
    try {
      await sync.login(String(data.get('username')),String(data.get('password')),data.has('remember'))
      form.reset()
    } catch(e) {
      setError(e instanceof Error&&e.message==='wrong_account'?'Use the original account or forget this device first.':
        e instanceof Error&&e.message==='directory'?'No local village directory for this incident.':
        e instanceof SyncError && e.code!=='auth'?'Sign-in service unavailable. Try again later.':'Could not verify a citizen account. Check your credentials.')
    } finally {setBusy(false)}
  }
  return <div className="panel pad stack">
    {sync.scope && <div className="between"><span>{sync.session?'Signed in':'Saved account'} · {sync.scope.actor_id.slice(-6)}</span>
      <Button variant="outline" disabled={busy||sync.busy} onClick={()=>sync.forget()}>Sign out & forget</Button></div>}
    {!sync.session&&<form className="stack" onSubmit={login}>
      <h2>{sync.scope?'Sign in again to synchronize':'Sign in to set up this device'}</h2>
      {sync.scope&&<p>Reports can still be saved offline. Only the original account can send them or view their contents.</p>}
      <label>Username<input name="username" autoComplete="username" required/></label>
      <label>Password<input type="password" name="password" autoComplete="current-password" required/></label>
      <label className="flex gap-3 items-center"><input type="checkbox" name="remember" defaultChecked={!!sync.scope}/>Remember this account on a trusted device for offline reporting</label>
      <Button type="submit" disabled={!sync.online||busy}>{busy?'Signing in…':'Sign in'}</Button>
      {error&&<p role="alert" className="amber">{error}</p>}
    </form>}
    <small>Signing out hides local reports. They remain on this device. Keep this browser profile private.</small>
  </div>
}

function RecordRow({row,readable}:{row:Entry;readable:boolean}){
  const [error,setError]=useState(false)
  const [status,setStatus]=useState('')
  const received=row.state==='acknowledged'
  const place=directory.find(v=>v.id===row.event.payload.village_id)?.name
  return <details className="record">
    <summary>
      <span>{readable?place:'Request'} · {row.event_id.slice(0,8)}</span>
      <b className={received?'teal':row.error_code==='state_conflict'?'red':'amber'}>{label(row)}</b>
    </summary>
    <div className="stack">
      <small>Saved on this device · {day(row.queued_at)} · {clock(row.queued_at)} UTC · {row.attempts} sync attempts</small>
      {readable && row.gps && (
        <small className="teal">
          Device GPS · {row.gps.latitude.toFixed(5)}° N, {row.gps.longitude.toFixed(5)}° E (±
          {Math.round(row.gps.accuracy_m)} m @ {clock(row.gps.captured_at)} UTC)
        </small>
      )}
      {readable&&<blockquote className="whitespace-pre-wrap">{row.event.payload.text}</blockquote>}
      {row.local_only && <>
        <p>This earlier demo report was saved for this device only. Only send fictional data.</p>
        <Button variant="outline" onClick={()=>void includeLegacy(row.event_id).catch(()=>setError(true))}>Enable test sync for this report</Button>
        {error&&<p role="alert">Could not update local storage.</p>}
      </>}
      {row.state==='queued'&&!row.local_only&&!row.error_code&&<p className="muted">Stored safely on this device — waiting for a connection to send.</p>}
      {row.committed_at&&<p>{demo&&!disaster?'Test server':'Server'} receipt · {row.receipt==='replayed'?'Original commit confirmed':'Committed'} · {row.committed_at}</p>}
      {row.state==='needs_review'&&<p className="amber">Awaiting review · No automatic retries.</p>}
      {row.error_code&&row.state!=='sending'&&<p>{failure[row.error_code]}</p>}
      {row.next_attempt_at&&<p>Next automatic retry when online · {new Date(row.next_attempt_at).toLocaleTimeString()} or later</p>}
      {disaster&&received&&<><Button variant="outline" onClick={()=>void guestStatus(row).then(setStatus).catch(()=>setStatus('Unavailable'))}>Check private status</Button>
        {status&&<small role="status">Report status · {status}</small>}</>}
      <small>Report ID · {row.event_id}</small>
    </div>
  </details>
}

export function Requests({sync}:{sync:CitizenSync}){
  const {queue}=sync
  const retryable=queue.items?.some(row=>!row.local_only&&row.state==='queued')
  return <section id="queue" tabIndex={-1} className="panel">
    <div className="panel-head">
      <h2><CloudUpload/>My requests</h2>
      <Button variant="outline" disabled={!retryable||!sync.online||!sync.session||sync.busy||!sync.enabled}
        onClick={sync.retry}><RefreshCw/>{sync.busy?'Synchronizing':'Retry now'}</Button>
    </div>
    <p className="pad muted" aria-live="polite">
      {queue.error?'Storage unavailable. Enable browser storage and reload.':
       !queue.items?'Reading local queue…':!queue.items.length?'No requests saved on this device.':
       queue.pending+' pending · '+queue.items.filter(r=>r.state==='needs_review').length+' awaiting review · '+queue.items.filter(r=>r.state==='acknowledged').length+' received'}
    </p>
    <p className="pad muted">
      Local browser storage is not encrypted by ResiliNet and can be cleared by the browser. Do not submit private personal data on shared devices.
    </p>
    <div className="pad" style={{ paddingTop: 0 }}>
      <small className="muted">
        States: Saved locally / Pending synchronization (stored on device) · Synchronizing (uploading) · Received by server (committed) · Awaiting review / Conflict (coordinator review needed — never implies automatic dispatch).
      </small>
    </div>
    {queue.items?.map(row=><RecordRow key={row.event_id} row={row} readable={!!sync.session}/>)}
  </section>
}
