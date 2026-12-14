import { useEffect, useState } from 'react'

type Shell = 'Checking offline access' | 'Ready offline' | 'Offline cache unavailable' | 'Dev mode · no offline reload'
let installation:Promise<Shell>|undefined

async function install():Promise<Shell>{
  if(!import.meta.env.PROD) return 'Dev mode · no offline reload'
  if(!window.isSecureContext || !('serviceWorker' in navigator)) return 'Offline cache unavailable'
  try {
    await navigator.serviceWorker.register('/sw.js',{updateViaCache:'none'})
    const ready=await navigator.serviceWorker.ready
    const cached=await new Promise<boolean>((resolve)=>{
      const channel=new MessageChannel()
      const timer=setTimeout(()=>{channel.port1.close();resolve(false)},5000)
      channel.port1.onmessage=event=>{
        clearTimeout(timer)
        channel.port1.close()
        resolve(event.data===true)
      }
      if (!ready.active) {
        clearTimeout(timer)
        channel.port1.close()
        resolve(false)
        return
      }
      ready.active.postMessage('check-shell',[channel.port2])
    })
    if(cached) return 'Ready offline'
  } catch { /* Storage rejection must not prevent foreground use. */ }
  return 'Offline cache unavailable'
}

export function useShell() {
  const [status,setStatus]=useState<Shell>('Checking offline access')
  useEffect(()=>{
    installation ??= Promise.race([install(),new Promise<Shell>(resolve=>setTimeout(()=>resolve('Offline cache unavailable'),30000))])
    void installation.then(setStatus)
  },[])
  return status
}
