import { useCallback, useEffect, useRef, useState } from 'react'
import { guest,disaster } from './api/operational'
import { apiBase, demo } from './api/client'
import { id } from './api/contracts'
import { exercise, loopback, sameScope, signIn, type Scope, type Session } from './api/sync'
import { dueAt, synchronize, useQueue, type Attempt } from './outbox'

const key='resilinet-field:'+apiBase
function remembered():Scope|null {
  if(disaster)return guest
  if(demo)return exercise
  try {
    const {actor_id,incident_id}=JSON.parse(localStorage.getItem(key)??'null')
    if(incident_id===exercise.incident_id && id.safeParse(actor_id).success)return {actor_id,incident_id}
  }catch { /* No trusted account on this device. */ }
  return null
}

export function useCitizenSync(online:boolean){
  const [scope,setScope]=useState<Scope|null>(remembered)
  const [session,setSession]=useState<Session|null>(disaster?guest:demo?exercise:null)
  const [last,setLast]=useState<Attempt|'storage'>('idle')
  const [running,setRunning]=useState(false)
  const [wake,setWake]=useState(0)
  const [revision,refresh]=useState(0)
  const previous=useRef(online)
  const inFlight=useRef(false)
  const renewRef=useRef(false)
  const queue=useQueue(!!scope,scope??exercise)
  const enabled=disaster?window.isSecureContext:!demo||loopback(location.hostname)
  const due=queue.items?.reduce((earliest,row)=>Math.min(earliest,dueAt(row)),Infinity)??Infinity
  const sending=queue.items?.some(r=>r.state==='sending')??false

  const attempt=useCallback(async(action:'resume'|'retry'|'recover')=>{
    if(!scope||inFlight.current||!enabled)return
    inFlight.current=true
    setRunning(true)
    try{
      const result=await synchronize(scope,session,action)
      if(result!=='idle'&&result!=='busy')setLast(result)
      if(result==='auth'&&!demo)setSession(null)
      setWake(Date.now()+(result==='busy'?500:100))
    }catch{
      setLast('storage')
      setWake(Date.now()+15000)
    }finally{
      inFlight.current=false
      setRunning(false)
      refresh(n=>n+1)
    }
  },[scope,session,enabled])

  // The queue, not a React event handler, drives work. This also wakes other
  // tabs on inserts, finished batches and expired fallback leases.
  useEffect(()=>{
    if(!scope||!enabled)return
    const reconnected=online&&!previous.current
    previous.current=online
    if((reconnected||renewRef.current)&&session&&last!=='auth'){
      renewRef.current=false
      setRenew(false)
      void attempt('retry')
    }else void attempt('recover')
  },[scope,online,session,enabled,attempt])

  useEffect(()=>{
    if(!enabled||!scope||running||!Number.isFinite(due))return
    const active=online&&!!session&&last!=='auth'
    if(!active&&!sending)return
    const timer=setTimeout(()=>void attempt(active?'resume':'recover'),
      Math.min(300000,Math.max(0,Math.max(due,wake)-Date.now())))
    return ()=>clearTimeout(timer)
  },[attempt,scope,enabled,online,session,running,due,wake,revision,last,sending])

  useEffect(()=>{
    if(!session||disaster||demo)return
    const timer=setTimeout(()=>{setSession(null);setLast('auth')},
      Math.max(0,Math.min(2147483647,session.expires-Date.now())))
    return ()=>clearTimeout(timer)
  },[session])

  const [renew,setRenew]=useState(false)
  useEffect(()=>{
    if(renew&&session&&!running&&!inFlight.current){
      renewRef.current=false
      setRenew(false)
      void attempt('retry')
    }
  },[renew,session,running,attempt])

  async function login(username:string,password:string,remember:boolean) {
    const next=await signIn(username,password)
    if(scope&&!sameScope(scope,next))throw Error('wrong_account')
    const principal={actor_id:next.actor_id,incident_id:next.incident_id}
    if(remember)localStorage.setItem(key,JSON.stringify(principal))
    else localStorage.removeItem(key)
    setScope(principal)
    setLast('idle')
    setSession(next)
    renewRef.current=true
    setRenew(true)
  }
  function forget(){
    localStorage.removeItem(key)
    setSession(null)
    setScope(null)
    setLast('idle')
  }
  return {scope,session,online,enabled,queue,last,login,forget,
    busy:running||sending,retry:()=>void attempt('retry')}
}
export type CitizenSync=ReturnType<typeof useCitizenSync>
