import { disaster, exerciseMode, eventSecret, sendGuest, RequestError } from './api/operational'
import Dexie, { liveQuery, type Table } from 'dexie'
import { useEffect, useState } from 'react'
import { type Event, ReportEvent } from './api/contracts'
import { apiBase, demo } from './api/client'
import { exercise, sameScope, sendBatch, SyncError, timeoutMs, type Ack, type Failure, type Scope, type Session } from './api/sync'
import field from './fixtures/field.json'

export const directory = exerciseMode?field.villages.slice(0,3):field.villages
type State='queued'|'sending'|'acknowledged'|'needs_review'
export type DeviceGps = {
  latitude: number
  longitude: number
  accuracy_m: number
  captured_at: string
}
export type Entry = Scope & {
  event_id:string; event:Event; queued_at:string; state:State
  attempts:number; committed_at:string|null; error_code:string|null
  last_attempt_at:string|null; next_attempt_at:string|null
  claim:string|null; receipt:Ack['status']|null; local_only:boolean; single:boolean
  gps?:DeviceGps|null
  submission?:{capability_token:string,event_id:string,schema_version:1,text:string,captured_at:string,location:object}
}

const db = new Dexie(disaster?'resilinet-operation-'+disaster:demo?'resilinet-flood-demo':'resilinet-citizen-'+apiBase)
const schema={outbox:'event_id, [actor_id+incident_id]'}
db.version(1).stores(schema)
db.version(2).stores(schema).upgrade(tx=>tx.table('outbox').toCollection().modify({
  local_only:true, last_attempt_at:null, next_attempt_at:null, claim:null, receipt:null, single:false,
}))
const table:Table<Entry,string>=db.table('outbox')
function partition(scope:Scope){
  return table.where('[actor_id+incident_id]').equals([scope.actor_id,scope.incident_id])
}

export async function enqueue(text:string,village_id:string,scope:Scope=exercise,gps:DeviceGps|null=null) {
  if(!directory.some(v=>v.id===village_id)||!text.trim())throw Error('Invalid request')
  const event = ReportEvent.parse({event_id:crypto.randomUUID(),schema_version:1,kind:'report.created',
    observed_at:new Date().toISOString(),payload:{text,village_id,locale:'en-IN'}})
  const landmark=directory.find(v=>v.id===village_id)?.name
  const submissionLocation={
    source:gps?'gps':'manual',
    ...(gps?{latitude:gps.latitude,longitude:gps.longitude,accuracy_m:gps.accuracy_m,captured_at:gps.captured_at}:{}),
    ...(landmark?{landmark}:{}),
  }
  await table.add({
    event_id:event.event_id,actor_id:scope.actor_id,incident_id:scope.incident_id,event,
    queued_at:event.observed_at,state:'queued',attempts:0,committed_at:null,error_code:null,
    last_attempt_at:null,next_attempt_at:null,claim:null,receipt:null,local_only:false,single:false,
    gps,
    ...(disaster?{submission:{event_id:event.event_id,schema_version:1 as const,text,captured_at:event.observed_at,
      capability_token:eventSecret(),location:submissionLocation}}:{}),
  })
  return event.event_id
}

export async function includeLegacy(id:string) {
  if(!demo)return
  await partition(exercise).filter(r=>r.event_id===id&&r.state==='queued'&&r.local_only).modify({local_only:false})
}

export function useQueue(enabled:boolean,scope:Scope=exercise) {
  const [items,setItems]=useState<Entry[]>()
  const [error,setError]=useState(false)
  const {actor_id,incident_id}=scope
  useEffect(()=>{
    setItems(undefined)
    setError(false)
    if(!enabled)return
    const sub=liveQuery(()=>partition({actor_id,incident_id}).reverse().sortBy('queued_at'))
      .subscribe({next:setItems,error:()=>setError(true)})
    return ()=>sub.unsubscribe()
  },[enabled,actor_id,incident_id])
  const visible=enabled?items?.filter(row=>sameScope(row,scope)):undefined
  return {items:visible,error,pending:visible?.filter(e=>['queued','sending'].includes(e.state)).length}
}

export function backoff(attempt:number,random=Math.random()){
  const ceiling=Math.min(300000,4000*2**Math.min(7,Math.max(0,attempt-1)))
  return Math.round(ceiling*(.65+.35*random))
}

const leaseMs=timeoutMs+15000
export function dueAt(row:Entry) {
  if(row.local_only)return Infinity
  if(row.state==='sending')return Date.parse(row.last_attempt_at??row.queued_at)+leaseMs
  if(row.state!=='queued'||row.error_code==='auth')return Infinity
  return row.next_attempt_at?Date.parse(row.next_attempt_at):0
}

// Short IndexedDB write transactions bracket the network operation. An
// exclusive browser lock allows immediate recovery after a tab is lost.
// Without Web Locks, reclaim only expired leases. A unique claim fences
// responses from a suspended tab whose lease another tab has reclaimed.
async function claim(scope:Scope,locked:boolean,action:'resume'|'retry'|'recover') {
  return db.transaction('rw',table,async()=>{
    const rows=await partition(scope).toArray()
    const now=Date.now()
    const sending=rows.filter(r=>r.state==='sending'&&!r.local_only)
    if(!locked&&sending.some(r=>dueAt(r)>now))return []
    for(const row of sending){
      await table.update(row.event_id,{state:'queued',claim:null,error_code:'interrupted',next_attempt_at:null})
      row.state='queued'
      row.next_attempt_at=null
      row.error_code='interrupted'
    }
    if(action==='recover')return []
    const ready=rows.filter(r=>!r.local_only&&r.state==='queued'&&(action==='retry'||dueAt(r)<=now))
      .sort((a,b)=>a.queued_at.localeCompare(b.queued_at)||a.event_id.localeCompare(b.event_id))
    const firstSingle=ready.findIndex(r=>r.single)
    const limit=disaster?2:50
    const batch=ready.slice(0,firstSingle===0?1:firstSingle<0?limit:Math.min(limit,firstSingle))
    if(!batch.length)return []
    const claim=crypto.randomUUID()
    for(const row of batch){
      const change={state:'sending' as const,claim,last_attempt_at:new Date(now).toISOString(),
        next_attempt_at:null,attempts:row.attempts+1}
      await table.update(row.event_id,change)
      Object.assign(row,change)
    }
    return batch
  })
}

function outcome(row:Entry,result:Map<string,Ack>|Failure,size:number):Partial<Entry> {
  if(typeof result!=='string'){
    const ack=result.get(row.event_id)!
    return {state:ack.error?'needs_review':'acknowledged',receipt:ack.status,
      committed_at:ack.committed_at,error_code:ack.error?.code??null}
  }
  if(result==='invalid_batch'){
    // Envelope rejection names no event. Isolate each original before
    // classifying a permanent failure, so valid neighbours can still commit.
    return size===1?{state:'needs_review',error_code:'validation_error'}:
      {state:'queued',single:true,error_code:'invalid_batch'}
  }
  return {state:'queued',error_code:result,next_attempt_at:result==='auth'?null:
    new Date(Date.now()+backoff(row.attempts)).toISOString()}
}

export type Attempt='idle'|'busy'|'received'|Failure
export async function synchronize(scope:Scope,session:Session|null,action:'resume'|'retry'|'recover'):Promise<Attempt> {
  const run=async(locked:boolean):Promise<Attempt>=>{
    const canSend=session&&sameScope(scope,session)&&navigator.onLine
    const rows=await claim(scope,locked,canSend?action:'recover')
    if(!rows.length||!session)return 'idle'
    let result:Map<string,Ack>|Failure=new Map()
    let perItem:Partial<Entry>[]|undefined
    try{
      if(disaster)perItem=await sendGuest(rows,backoff)
      else result=await sendBatch(session,rows.map(r=>r.event))
    }catch(error){
      result=error instanceof SyncError?error.code:error instanceof RequestError&&[413,422].includes(error.status)?'invalid_batch':
        error instanceof RequestError?'unavailable':'network'
    }
    await db.transaction('rw',table,async()=>{
      for(const [i,row] of rows.entries()){
        const current=await table.get(row.event_id)
        if(current?.state!=='sending'||current.claim!==row.claim) continue
        await table.update(row.event_id,{claim:null,...(perItem?.[i]??outcome(row,result,rows.length))})
      }
    })
    return typeof result==='string'?result:'received'
  }
  if(!navigator.locks)return run(false)
  const name=[db.name,scope.incident_id,scope.actor_id].join('/')
  return navigator.locks.request(name,{ifAvailable:true},lock=>lock?run(true):Promise.resolve('busy' as const))
}
