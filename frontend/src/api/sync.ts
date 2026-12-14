import { z } from 'zod'
import { id, timestamp, ReportEvent, type Event } from './contracts'
import { apiBase, demo } from './client'
import field from '../fixtures/field.json' with {type:'json'}

const errorFields={
  request_id:id, message:z.string(),
  details:z.array(z.strictObject({field:z.string(),message:z.string()})),
}
const problem=z.strictObject({...errorFields,code:z.string()})
const ack=z.discriminatedUnion('status',[
  z.strictObject({event_id:id,status:z.enum(['committed','replayed']),committed_at:timestamp,error:z.null()}),
  z.strictObject({event_id:id,status:z.literal('conflict'),committed_at:z.null(),
    error:z.strictObject({...errorFields,code:z.literal('state_conflict')})}),
  z.strictObject({event_id:id,status:z.literal('rejected'),committed_at:z.null(),
    error:z.strictObject({...errorFields,code:z.enum(['forbidden','not_found','validation_error'])})}),
])
const result=z.strictObject({acks:z.array(ack).min(1).max(50)})
const token=z.strictObject({actor_id:id,incident_id:id,access_token:z.string().min(1),role:z.literal('citizen'),
  token_type:z.literal('bearer'),expires_in:z.int().positive()})
export type Ack=z.infer<typeof ack>
export type Scope={actor_id:string;incident_id:string}
export type Session=Scope & {access_token:string;expires:number}
export type Failure='timeout'|'network'|'auth'|'unavailable'|'invalid_response'|'invalid_batch'
export const timeoutMs=10000
export const exercise:Session={
  actor_id:field.actor_id,incident_id:field.incident_id,access_token:'exercise-citizen',expires:Infinity,
}
export const sameScope=(a:Scope,b:Scope)=>a.actor_id===b.actor_id&&a.incident_id===b.incident_id
export class SyncError extends Error {
  constructor(public readonly code:Failure){super(code)}
}

export function validateAcks(events:Event[],body:unknown) {
  const parsed=result.safeParse(body)
  const ids=new Set(events.map(e=>e.event_id))
  if(!parsed.success || ids.size!==events.length || parsed.data.acks.length!==events.length ||
    !parsed.data.acks.every(a=>ids.delete(a.event_id))) throw new SyncError('invalid_response')
  return new Map(parsed.data.acks.map(a=>[a.event_id,a]))
}

export const loopback=(name:string)=>['localhost','127.0.0.1','[::1]'].includes(name)
async function post(path:string,body:unknown,bearer?:string):Promise<unknown> {
  const url=new URL((demo?'/__exercise':apiBase)+'/api/v1/'+path,location.origin)
  if((demo&&!loopback(url.hostname))||(!loopback(url.hostname)&&url.protocol!=='https:'))throw new SyncError('unavailable')
  const controller=new AbortController()
  const timer=setTimeout(()=>controller.abort(),timeoutMs)
  try{
    const response=await fetch(url,{method:'POST',redirect:'error',credentials:'omit',cache:'no-store',
      headers:{'Content-Type':'application/json',...(bearer?{Authorization:'Bearer '+bearer}:{})},
      signal:controller.signal,body:JSON.stringify(body)})
    if(response.status===401||response.status===403)throw new SyncError('auth')
    if(![200,400,422].includes(response.status))throw new SyncError('unavailable')
    const data:unknown=await response.json()
    if(response.status!==200){
      const issue=problem.safeParse(data)
      if(issue.success && ['invalid_request','validation_error'].includes(issue.data.code))throw new SyncError('invalid_batch')
      throw new SyncError('invalid_response')
    }
    return data
  }catch(e){
    if(e instanceof SyncError)throw e
    throw new SyncError(controller.signal.aborted?'timeout':e instanceof SyntaxError?'invalid_response':'network')
  }finally{ clearTimeout(timer) }
}

export async function signIn(username:string,password:string):Promise<Session>{
  if(demo) throw new SyncError('auth')
  const started=Date.now()
  const t=token.parse(await post('auth/token',{username,password}))
  // Only the supplied flood-v1 village directory is provisioned in this client.
  if(t.incident_id!==field.incident_id)throw new Error('directory')
  return {actor_id:t.actor_id,incident_id:t.incident_id,access_token:t.access_token,expires:started+t.expires_in*1000}
}

export async function sendBatch(session:Session,events:Event[]){
  if(session.expires<=Date.now())throw new SyncError('auth')
  if(!events.length || events.length>50 || new Set(events.map(e=>e.event_id)).size!==events.length ||
    events.some(event=>!ReportEvent.safeParse(event).success)) throw new SyncError('invalid_batch')
  const body=await post('sync/events',{events},session.access_token)
  return validateAcks(events,body)
}
