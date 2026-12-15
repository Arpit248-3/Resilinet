import {expect,test,type Page} from '@playwright/test'
import type {Event} from '../src/api/contracts'
import field from '../src/fixtures/field.json' with {type:'json'}

const path='**/__exercise/api/v1/sync/events'
const citizen='/#citizen'
const actor=field.actor_id
const incident=field.incident_id
const record=(page:Page)=>page.locator('summary')
async function save(page:Page,message:string) {
  await page.getByLabel('Where are you?').selectOption({label:'Mill Bank'})
  await page.getByLabel('What happened?').fill(message)
  await page.getByText('Save SOS to device').click()
  await expect(page.getByText(/Saved locally ·/).first()).toBeVisible()
}

test('migration keeps Phase 4 local-only reports private until explicitly enabled',async({page})=>{
  await page.goto('/mark.svg')
  const id=await page.evaluate(async field=>{
    const req=indexedDB.open('resilinet-flood-demo',10)
    const id=crypto.randomUUID(), now=new Date().toISOString()
    const event={event_id:id,schema_version:1,kind:'report.created',observed_at:now,
      payload:{text:'Old local exercise',locale:'en-IN',village_id:field.villages[0].id}}
    await new Promise<void>((resolve,reject)=>{
      req.onupgradeneeded=()=>{
        const t=req.result.createObjectStore('outbox',{keyPath:'event_id'})
        t.createIndex('[actor_id+incident_id]',['actor_id','incident_id'])
        t.add({event_id:id,actor_id:field.actor_id,incident_id:field.incident_id,queued_at:now,
          event,state:'queued',attempts:0,committed_at:null,error_code:null})
      }
      req.onerror=()=>reject(req.error)
      req.onsuccess=()=>{req.result.close();resolve()}
    })
    return id
  },field)
  const sent:Event[]=[]
  await page.route(path,async route=>{
    sent.push(...route.request().postDataJSON().events)
    await route.continue()
  })
  await page.goto(citizen)
  await expect(record(page)).toContainText('Saved locally')
  await record(page).click()
  await expect(page.getByText('Old local exercise')).toBeVisible()
  await expect(page.getByText('Retry now')).toBeDisabled()
  expect(sent).toHaveLength(0)
  await page.getByText('Enable test sync for this report').click()
  await expect(record(page)).toContainText('Received by server')
  expect(sent.map(e=>e.event_id)).toEqual([id])
})

test('an interrupted in-flight claim is recovered by a new page',async({page,context})=>{
  let resume!:()=>void
  const resumePromise=new Promise<void>(resolve=>{resume=resolve})
  const sent:string[]=[]
  await context.route(path,async route=>{
    sent.push(route.request().postData()!)
    if(sent.length===1){
      await resumePromise
      await route.abort().catch(()=>{})
    }else await route.continue()
  })
  await page.goto(citizen)
  await save(page,'Interrupted by a reload')
  await expect(record(page)).toContainText('Synchronizing')
  await expect.poll(()=>sent.length).toBe(1)
  await page.close()
  resume()
  const other=await context.newPage()
  await other.goto(citizen)
  await expect(record(other)).toContainText('Received by server')
  expect(sent).toEqual([sent[0],sent[0]])
})

test('storage failure retains text and does not signal success',async({page})=>{
  await page.addInitScript(()=>{
    IDBObjectStore.prototype.add=function(){
      throw new DOMException('Test storage failure','QuotaExceededError')
    }
  })
  await page.goto(citizen)
  await page.getByLabel('Where are you?').selectOption({label:'Mill Bank'})
  await page.getByLabel('What happened?').fill('Test report still visible')
  await page.getByText('Save SOS to device').click()
  await expect(page.getByRole('alert')).toContainText('Could not save')
  await expect(page.getByLabel('What happened?')).toHaveValue('Test report still visible')
  await expect(record(page)).toHaveCount(0)
})

test('authenticated API mode pauses on 401 and only resumes for the original scope',async({page})=>{
  const posts:{authorization:string;events:Event[]}[]=[]
  const auth=async(name:string)=>{
    await page.getByLabel('Username').fill(name)
    await page.getByLabel('Password').fill('fixture-test')
    await page.getByRole('button',{name:'Sign in',exact:true}).click()
  }
  await page.route('**/service/api/v1/auth/token',route=>{
    const {username}=route.request().postDataJSON()
    return route.fulfill({json:{token_type:'bearer',access_token:username,role:'citizen',expires_in:900,
      incident_id:incident,actor_id:username==='other'?field.villages[0].id:actor}})
  })
  await page.route('**/service/api/v1/sync/events',route=>{
    const req=route.request()
    const {events}=req.postDataJSON()
    posts.push({authorization:req.headers().authorization,events})
    if(posts.length===1)return route.fulfill({status:401})
    return route.fulfill({json:{acks:events.map((event:Event)=>({event_id:event.event_id,
      status:'committed',committed_at:'2026-12-14T09:00:00Z',error:null}))}})
  })
  const apiPort=Number(process.env.PLAYWRIGHT_API_PORT||Number(process.env.PLAYWRIGHT_PORT||4173)+1)
  await page.goto(`http://127.0.0.1:${apiPort}/#citizen`)
  await page.getByRole('checkbox').check()
  await auth('first')
  await save(page,'Only the intended account can send')
  await expect(page.getByText('Sign in again to synchronize')).toBeVisible()
  await page.reload()
  await expect(page.getByText('Sign in again to synchronize')).toBeVisible()
  await record(page).click()
  await expect(page.locator('blockquote')).toHaveCount(0)
  await auth('other')
  await expect(page.getByRole('alert')).toContainText('original account')
  expect(posts).toHaveLength(1)
  await auth('renewed')
  await expect(record(page)).toContainText('Received by server')
  expect(posts.map(p=>p.authorization)).toEqual(['Bearer first','Bearer renewed'])
  expect(posts[0].events).toEqual(posts[1].events)
  const stored=await page.evaluate(()=>JSON.stringify([localStorage,sessionStorage]))
  expect(stored).not.toMatch(/fixture-test|renewed|Only the intended/)
})

test('more than 50 queued records are sent in bounded ordered batches without leaking other actors',async({page,context})=>{
  const batches:Event[][]=[]
  await page.route(path,async route=>{
    batches.push(route.request().postDataJSON().events)
    await route.continue()
  })
  await page.goto(citizen)
  await expect(page.getByText('Ready offline')).toBeVisible()
  await context.setOffline(true)
  await page.evaluate(async field=>{
    const req=indexedDB.open('resilinet-flood-demo')
    const now='2026-12-14T10:30:00.000Z'
    await new Promise<void>((resolve,reject)=>{
      req.onsuccess=()=>{
        const db=req.result
        const tx=db.transaction('outbox','readwrite')
        tx.oncomplete=()=>{db.close();resolve()}
        tx.onerror=()=>reject(tx.error)
        for(let n=0;n<54;n++){
          const event_id=crypto.randomUUID()
          const event={event_id,schema_version:1,kind:'report.created',observed_at:now,
            payload:{text:'Batch '+n,locale:'en-IN',village_id:field.villages[0].id}}
          tx.objectStore('outbox').add({event_id,event,queued_at:now,
            actor_id:n===52?crypto.randomUUID():field.actor_id,
            incident_id:n===53?crypto.randomUUID():field.incident_id,
            state:'queued',attempts:0,committed_at:null,error_code:null,local_only:false})
        }
      }
    })
  },field)
  await page.reload()
  await expect(record(page)).toHaveCount(52)
  await context.setOffline(false)
  await expect(page.getByText(/52 received/)).toBeVisible()
  expect(batches.map(b=>b.length)).toEqual([50,2])
  const ids=batches.flat().map(e=>e.event_id)
  expect(ids).toEqual([...ids].sort())
  expect(new Set(ids).size).toBe(ids.length)
})
