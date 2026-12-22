// Only public app files. No API, user content, credentials or query strings.
const prefix = 'orbit-public-shell-'
// Local web/tray clients can always read the current assets directly from
// WSL. Only an HTTPS device needs an offline shell during a connection loss.
const remote = self.location.protocol === 'https:'
const shellCache = prefix + 'v2'
self.addEventListener('notificationclick', event => {
  event.notification.close()
  event.waitUntil((async () => {
    const [client] = await self.clients.matchAll({type:'window'})
    if (!client) {
      const id=event.notification.data?.id
      return self.clients.openWindow(/^[a-f0-9]{32}$/.test(id)?'/#job='+id:'/')
    }
    client.postMessage({type:'open-job',id:event.notification.data?.id})
    return client.focus()
  })())
})
const icons = ['/orbit.svg', '/icon-192.png', '/icon-512.png', '/manifest.webmanifest']
const asset = /^\/assets\/[\w-]+-[\w-]{6,}\.(?:js|css)$/
const fresh = { cache: 'no-store', credentials: 'omit', redirect: 'error' }

async function saveShell(response) {
  if (!response.ok || response.redirected || !response.headers.get('Content-Type')?.includes('text/html')) return
  const html = await response.clone().text()
  const bundles = [...html.matchAll(/(?:src|href)="([^"]+)"/g)].map(m => m[1]).filter(path => asset.test(path))
  if (!html.includes('id="root"') || !bundles.some(path => path.endsWith('.js'))) return
  const cache = await caches.open(shellCache)
  const keep = new Set([...icons, ...bundles])
  const previous = await cache.match('/')
  if (previous && await previous.text() === html) return
  // Publish the HTML last, after all matching hashed assets are available.
  await cache.addAll([...keep].map(path => new Request(path, fresh)))
  await cache.put('/', response)
  for (const key of await cache.keys()) {
    const path = new URL(key.url).pathname
    if (path !== '/' && !keep.has(path)) await cache.delete(key)
  }
}

self.addEventListener('install', event => {
  event.waitUntil((async()=>{
    if(remote)await fetch('/', fresh).then(saveShell)
    await self.skipWaiting()
  })())
})

self.addEventListener('activate', event => {
  event.waitUntil((async () => {
    for (const key of await caches.keys()) {
      if (key.startsWith(prefix) && (!remote || key !== shellCache)) await caches.delete(key)
    }
    await self.clients.claim()
  })())
})

let pending = Promise.resolve()
self.addEventListener('fetch', event => {
  if(!remote)return
  const req = event.request
  if (req.method !== 'GET' || req.headers.has('Authorization') || req.headers.has('X-Orbit')) return
  const { origin, pathname, search } = new URL(req.url)
  if (origin !== self.location.origin || search) return
  const home = req.mode === 'navigate' && (pathname === '/' || pathname === '/index.html')
  if (!home && !icons.includes(pathname) && !asset.test(pathname)) return

  // Always use the deployed build when online. HTTP errors pass through unchanged.
  const online = fetch(req, { cache: 'no-store' })
  if (home) {
    const snapshot = online.then(response => response.clone(), () => null)
    pending = pending.then(() => snapshot).then(copy => copy && saveShell(copy)).catch(() => {})
    event.waitUntil(pending)
  }
  event.respondWith(online.catch(async () => {
    const cached = await (await caches.open(shellCache)).match(home ? '/' : pathname)
    if (cached) return cached
    return new Response('Orbit · 오프라인 · 허브 연결 후 새로고침 필요', {
      status: 503, headers: { 'Content-Type': 'text/plain; charset=utf-8' },
    })
  }))
})
