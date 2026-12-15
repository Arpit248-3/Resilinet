import {chromium,test,expect,type Page} from '@playwright/test'
import mixed from '../../contracts/examples/sync-mixed.json' with {type:'json'}
import {validateAcks} from '../src/api/sync'
import {ReportEvent,type Event} from '../src/api/contracts'
import type {Entry} from '../src/outbox'

const endpoint='**/__exercise/api/v1/sync/events'
const citizen='/#citizen'
const summary=(page:Page)=>page.locator('.record summary')
const storeName='resilinet-flood-demo'
const instant='2026-12-14T11:25:48.415Z'

async function entries(page:Page) {
  return page.evaluate(name=>new Promise<Entry[]>((resolve,reject)=>{
    const open=indexedDB.open(name)
    open.onerror=()=>reject(open.error)
    open.onsuccess=()=>{
      const db=open.result
      const get=db.transaction('outbox','readonly').objectStore('outbox').getAll()
      get.onerror=()=>reject(get.error)
      get.onsuccess=()=>{resolve(get.result);db.close()}
    }
  }),storeName)
}
async function openOffline(page:Page){
  await page.goto(citizen)
  await expect(page.getByText('Ready offline')).toBeVisible()
  await page.context().setOffline(true)
  await expect(page.getByText('Network offline',{exact:true})).toBeVisible()
}
async function report(page:Page,message='Exercise · trapped by floodwater'){
  await page.getByLabel('Where are you?').selectOption({label:'Willow Bend'})
  await page.getByLabel('What happened?').fill(message)
  await page.getByRole('button',{name:'Save SOS to device'}).click()
  await expect(page.getByText(/No responder has been dispatched/)).toBeVisible()
}
const success=(event:Event)=>({event_id:event.event_id,status:'committed',committed_at:instant,error:null})
const failure=(code:string)=>({code,request_id:mixed.actor_id,message:'Exercise only',details:[]})
const reject=(e:Event,code:string)=>({event_id:e.event_id,status:code==='state_conflict'?'conflict':'rejected',
  committed_at:null,error:failure(code)})

test('shared mixed fixture maps out-of-order acknowledgements by id only',()=>{
  const events=mixed.request.events.map(e=>ReportEvent.parse(e))
  const acks=validateAcks(events,{acks:[...mixed.response.acks].reverse()})
  expect(events.map(e=>acks.get(e.event_id)?.status)).toEqual(['replayed','conflict','committed','rejected'])
  expect(()=>validateAcks(events,{acks:events.map(e=>({...success(e),committed_at:null}))})).toThrow()
  expect(()=>validateAcks(events,{acks:events.map(e=>({...success(e),error:failure('not_found')}))})).toThrow()
})

test('offline browser restart',async({},info)=>{
  const profile=info.outputPath('p')
  const port=Number(process.env.PLAYWRIGHT_PORT||4173)
  const url=`http://127.0.0.1:${port}/#citizen`
  let context=await chromium.launchPersistentContext(profile,{headless:true})
  try{
    let page=await context.newPage()
    await page.goto(url)
    await expect(page.getByText('Ready offline')).toBeVisible()
    expect(await page.evaluate(()=>isSecureContext)).toBe(true)
    await context.setOffline(true)
    await report(page)
    const [before]=await entries(page)
    expect(before.state).toBe('queued')
    await context.close()
    context=await chromium.launchPersistentContext(profile,{headless:true,offline:true})
    page=await context.newPage()
    const navigation=await page.goto(url)
    expect(navigation?.fromServiceWorker()).toBe(true)
    await expect(page.getByText('Ready offline')).toBeVisible()
    await expect(summary(page)).toContainText('Pending synchronization')
    expect(await entries(page)).toEqual([before])
    await context.setOffline(false)
    await expect(summary(page)).toContainText('Received by server')
    expect((await entries(page))[0].event).toEqual(before.event)
    const keys=await page.evaluate(async()=>Promise.all((await caches.keys()).map(async n=>
      (await (await caches.open(n)).keys()).map(req=>req.method+' '+new URL(req.url).pathname))))
    expect(keys.flat()).toContain('GET /index.html')
    expect(keys.flat().every(k=>/^GET \/(assets\/|index.html|manifest.webmanifest|mark.svg)/.test(k))).toBe(true)
    expect(keys.flat().some(k=>k.includes('/api/')||k.includes('__exercise'))).toBe(false)
  } finally { await context.close() }
})

test('lost response after commit retries identical body and gets original replay receipt',async({page})=>{
  const bodies:string[]=[]
  const receipts:{status:string;committed_at:string}[]=[]
  await page.route(endpoint,async route=>{
    const request=route.request()
    bodies.push(request.postData()!)
    expect(request.headers()['authorization']).toBe('Bearer exercise-citizen')
    const res=await route.fetch()
    receipts.push((await res.json()).acks[0])
    if(bodies.length===1)await route.abort('failed')
    else await route.fulfill({response:res})
  })
  await page.goto(citizen)
  await report(page)
  await expect(page.getByText('Server unreachable')).toBeVisible()
  const [pending]=await entries(page)
  expect(pending).toMatchObject({attempts:1,state:'queued',committed_at:null,error_code:'network'})
  expect(pending.next_attempt_at).toBeTruthy()
  await page.getByText('Retry now').click()
  await expect(summary(page)).toContainText('Received by server')
  expect(bodies).toEqual([bodies[0],bodies[0]])
  expect(JSON.parse(bodies[0])).toEqual({events:[pending.event]})
  expect(receipts.map(r=>r.status)).toEqual(['committed','replayed'])
  expect(receipts[0].committed_at).toEqual(receipts[1].committed_at)
  expect((await entries(page))[0]).toMatchObject({attempts:2,receipt:'replayed',committed_at:receipts[0].committed_at,error_code:null})
  await page.reload()
  await expect(summary(page)).toContainText('Received by server')
  expect(bodies).toHaveLength(2)
})

test('incomplete, duplicate and foreign acknowledgements leave the whole batch pending',async({page,context})=>{
  const batches:Event[][]=[]
  await page.route(endpoint,async route=>{
    const events:Event[]=route.request().postDataJSON().events
    batches.push(events)
    const acks=events.map(success)
    if(batches.length===1)acks.pop()
    if(batches.length===2)acks[1]=acks[0]
    if(batches.length===3)acks[1].event_id=mixed.incident_id
    await route.fulfill({json:{acks}})
  })
  await openOffline(page)
  await report(page,'First')
  await report(page,'Second')
  await context.setOffline(false)
  for(let n=1;n<=3;n++){
    await expect.poll(async()=>(await entries(page)).filter(e=>e.error_code==='invalid_response'&&e.attempts===n&&e.state==='queued').length).toBe(2)
    expect((await entries(page)).every(e=>e.committed_at===null)).toBe(true)
    await page.getByText('Retry now').click()
  }
  await expect(page.getByText(/2 received/)).toBeVisible()
  expect(batches).toHaveLength(4)
  for(const batch of batches)expect(batch).toEqual(batches[0])
})

test('per-event success, conflict, validation and review survive reload without terminal retry',async({page,context})=>{
  let calls=0
  await page.route(endpoint,async route=>{
    calls++
    const events:Event[]=route.request().postDataJSON().events
    const acks=events.map(e=>{
      switch(e.payload.text){
        case 'conflict':return reject(e,'state_conflict')
        case 'invalid':return reject(e,'validation_error')
        case 'missing':return reject(e,'not_found')
        default:return success(e)
      }
    })
    await route.fulfill({json:{acks:acks.reverse()}})
  })
  await openOffline(page)
  for(const msg of ['valid','conflict','invalid','missing'])await report(page,msg)
  await context.setOffline(false)
  await expect(page.getByText(/3 awaiting review · 1 received/)).toBeVisible()
  await page.reload()
  for(const status of ['Received by server','Conflict','Failed validation','Awaiting review']){
    await expect(summary(page).filter({hasText:status})).toHaveCount(1)
  }
  await expect(page.getByText('Retry now')).toBeDisabled()
  expect((await entries(page)).filter(e=>e.state==='needs_review'&&e.committed_at===null)).toHaveLength(3)
  expect(calls).toBe(1)
})

test('HTTP 422 isolates invalid inputs from good neighbours',async({page,context})=>{
  const sizes:number[]=[]
  await page.route(endpoint,async route=>{
    const events:Event[]=route.request().postDataJSON().events
    sizes.push(events.length)
    if(events.some(e=>e.payload.text==='bad'))await route.fulfill({status:422,json:failure('validation_error')})
    else await route.fulfill({json:{acks:events.map(success)}})
  })
  await openOffline(page)
  await report(page,'bad')
  await report(page,'good')
  await context.setOffline(false)
  await expect(page.getByText(/1 awaiting review · 1 received/)).toBeVisible()
  expect(sizes).toEqual([2,1,1])
  for(const row of await entries(page)) expect(row.state).toBe(row.event.payload.text==='bad'?'needs_review':'acknowledged')
})

test('online network with unavailable backend backs off and retries automatically',async({page})=>{
  const attempts:number[]=[]
  await page.route(endpoint,async route=>{
    attempts.push(Date.now())
    if(attempts.length===1)await route.fulfill({status:503,json:failure('temporarily_unavailable')})
    else await route.continue()
  })
  await page.goto(citizen)
  await report(page)
  await expect(page.getByText('Sync unavailable')).toBeVisible()
  await expect(page.getByText('Network online')).toBeVisible()
  const [row]=await entries(page)
  expect(row.state).toBe('queued')
  expect(row.next_attempt_at).toBeTruthy()
  await expect(summary(page)).toContainText('Received by server')
  expect(attempts).toHaveLength(2)
  expect(attempts[1]-attempts[0]).toBeGreaterThanOrEqual(2400)
})

test('a timeout retains the event and overlapping tabs do not double-send',async({page,context})=>{
  const calls:string[]=[]
  let release!:()=>void
  const held=new Promise<void>(resolve=>{release=resolve})
  await context.route(endpoint,async route=>{
    calls.push(route.request().postData()!)
    if(calls.length===1){await held;await route.abort().catch(()=>{})}
    else await route.continue()
  })
  await page.goto(citizen)
  await report(page)
  await expect(summary(page)).toContainText('Synchronizing')
  const tab=await context.newPage()
  await tab.goto(citizen)
  await expect(summary(tab)).toContainText('Synchronizing')
  await expect(tab.getByRole('button',{name:'Synchronizing'})).toBeDisabled()
  await expect(page.getByText('Server timed out')).toBeVisible({timeout:15000})
  release()
  expect(calls).toHaveLength(1)
  await tab.getByText('Retry now').click()
  await expect(summary(page)).toContainText('Received by server')
  expect(calls).toEqual([calls[0],calls[0]])
  expect((await entries(page))[0].attempts).toBe(2)
})

test('multiple offline SOS reports keep unique UUIDs across offline reload and cache all routes',async({page,context})=>{
  await page.goto(citizen)
  await expect(page.getByText('Ready offline')).toBeVisible()
  await context.setOffline(true)
  await report(page,'First offline message')
  await report(page,'Second offline message')
  await report(page,'Third offline message')
  const saved=await entries(page)
  expect(saved).toHaveLength(3)
  const ids=saved.map(r=>r.event_id)
  expect(new Set(ids).size).toBe(3)
  await page.reload()
  await expect(page.getByText('Ready offline')).toBeVisible()
  await expect(summary(page)).toHaveCount(3)
  expect((await entries(page)).map(r=>r.event_id)).toEqual(ids)
  for(const [slug,heading] of [['command','Command center'],['intelligence','Intelligence center'],['logistics','Resources & logistics'],['verification','Relief verification'],['citizen','Report an emergency']]){
    await page.goto('/#'+slug)
    await expect(page.getByRole('heading',{level:1})).toHaveText(heading)
  }
  await context.setOffline(false)
  await expect(page.getByText(/3 received/)).toBeVisible()
  expect((await entries(page)).map(r=>r.event_id)).toEqual(ids)
})

test('consented offline GPS capture persists across reload and plots on WGS84 geographic map',async({page,context,baseURL})=>{
  const external:string[]=[]
  const origin=(baseURL??'http://127.0.0.1:4173').replace(/\/$/,'')+'/'
  page.on('request',r=>{
    if(/^https?:/.test(r.url())&&!r.url().startsWith(origin))external.push(r.url())
  })
  await context.grantPermissions(['geolocation'])
  await context.setGeolocation({latitude:12.9125,longitude:77.5231,accuracy:18})
  await openOffline(page)
  await page.getByRole('button',{name:'Capture device GPS'}).click()
  await expect(page.getByText(/12\.91250° N, 77\.52310° E/)).toBeVisible()
  await report(page,'Offline GPS test at north bank')
  await page.reload()
  await expect(page.getByText('Ready offline')).toBeVisible()
  await summary(page).click()
  await expect(page.getByText(/Device GPS · 12\.91250° N, 77\.52310° E/)).toBeVisible()
  const saved=await entries(page)
  expect(saved).toHaveLength(1)
  expect(saved[0].gps?.accuracy_m).toBe(18)
  expect(ReportEvent.safeParse(saved[0].event).success).toBe(true)

  // Verify geographic map renders citizen GPS pin without external tile calls while offline
  await page.goto('/#command')
  await page.getByRole('button',{name:'Switch to WGS84 geographic view'}).click()
  await expect(page.getByText(/WGS84 geographic plot · Fictional routes/)).toBeVisible()
  await expect(page.getByText(/Citizen GPS \(1\)/)).toBeVisible()
  expect(external).toEqual([])
})
