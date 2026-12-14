import type { Connect, Plugin } from 'vite'
import { z } from 'zod'
import { randomUUID } from 'node:crypto'
import field from '../src/fixtures/field.json' with {type:'json'}
import { ReportEvent, type Event } from '../src/api/contracts.ts'

// Loopback-only volatile test double. Never mounted at the real API path.
// Committed receipts last for this test server process only.
export function exerciseServer():Plugin {
  function mount({middlewares}:{middlewares:Connect.Server}) {
    const ledger = new Map<string,{body:string;at:string}>()
    const batch = z.strictObject({events:z.array(ReportEvent).min(1).max(50)})
    function problem(code:string) {
      return {code,request_id:randomUUID(),message:'Synthetic exercise only',details:[]}
    }
    function accept(event:Event){
      const {event_id,payload}=event
      const body=JSON.stringify(event)
      const existing=ledger.get(event_id)
      if(existing && existing.body!==body) return {event_id,status:'conflict',committed_at:null,error:problem('state_conflict')}
      if(!field.villages.some(v=>v.id===payload.village_id)) return {event_id,status:'rejected',committed_at:null,error:problem('not_found')}
      if(existing) return {event_id,status:'replayed',committed_at:existing.at,error:null}
      const at=new Date().toISOString()
      ledger.set(event_id,{body,at})
      return {event_id,status:'committed',committed_at:at,error:null}
    }
    middlewares.use('/__exercise/api/v1/sync/events',async(req,res)=>{
      function reply(status:number,body:unknown){
        res.writeHead(status,{'Content-Type':'application/json','Cache-Control':'no-store'})
        res.end(JSON.stringify(body))
      }
      if(!['127.0.0.1','::1','::ffff:127.0.0.1'].includes(req.socket.remoteAddress??''))return reply(403,problem('forbidden'))
      if(req.method!=='POST'||req.headers.authorization!=='Bearer exercise-citizen')return reply(401,problem('unauthorized'))
      let raw=''
      try{
        req.setEncoding('utf8')
        for await (const chunk of req){
          raw+=chunk
          if(raw.length>1500000)return reply(422,problem('validation_error'))
        }
        const {events}=batch.parse(JSON.parse(raw))
        if(new Set(events.map(e=>e.event_id)).size!==events.length) return reply(422,problem('validation_error'))
        reply(200,{acks:events.map(accept)})
      }catch{
        reply(422,problem('validation_error'))
      }
    })
  }
  return {name:'local-exercise-receipts',configureServer:mount,configurePreviewServer:mount}
}
