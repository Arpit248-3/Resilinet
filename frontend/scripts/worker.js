// Replaced at build time, never served as an unversioned development worker.
const prefix = 'resilinet-shell-'
const revision = '__REVISION__'
const name = prefix + revision
const paths = new Set(__STATIC_PATHS__)

self.addEventListener('install', (event) => {
  // An incomplete install must leave the current version usable. Wait for old
  // tabs to close before activating a new version and deleting older chunks.
  event.waitUntil(caches.open(name).then((cache) =>
    cache.addAll([...paths].map((path)=> new Request(path,{
      cache:'reload', credentials:'omit', redirect:'error'
    })))))
})
self.addEventListener('activate', (event) => {
  event.waitUntil((async()=>{
    for(const key of await caches.keys()) {
      if(key.startsWith(prefix) && key!==name) await caches.delete(key)
    }
    await self.clients.claim()
  })())
})
self.addEventListener('fetch', (event) => {
  const {request} = event
  if (request.method !== 'GET' || request.headers.has('authorization') || request.headers.has('range')) return
  const url = new URL(request.url)
  if (url.origin !== self.location.origin) return
  const shell = request.mode === 'navigate' && (url.pathname === '/' || url.pathname === '/index.html')
  const path = shell ? '/index.html' : url.pathname
  if (!paths.has(path) || (!shell && url.search)) return
  event.respondWith((async()=>{
    const cache = await caches.open(name)
    return (await cache.match(path)) ?? fetch(request)
  })())
})
self.addEventListener('message',event=>{
  if(event.data === 'skip-waiting'){
    event.waitUntil(self.skipWaiting())
    return
  }
  if(event.data !== 'check-shell' || !event.ports[0]) return
  event.waitUntil((async()=>{
    const cache=await caches.open(name)
    const stored=new Set((await cache.keys()).map(r=>new URL(r.url).pathname))
    event.ports[0].postMessage([...paths].every(path=>stored.has(path)))
  })())
})
