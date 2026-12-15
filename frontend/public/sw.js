/*
 * Billa-Gates service worker.
 *
 * Deliberately conservative:
 *  - Network-only for everything except immutable, content-hashed build assets
 *    under /static/assets/. Never caches API requests or navigations.
 *  - Handles end-to-end encrypted Web Push notifications and safe in-app
 *    navigation on click (blocking protocol-relative and backslash redirects).
 */

const CACHE_NAME = 'billa-gates-assets-v1'

// Vite fingerprints these with a content hash, so a given URL is immutable and
// safe to cache forever. Anything else falls through to the network untouched.
const HASHED_ASSET_PREFIX = '/static/assets/'

// `index-abc123.js` → `index|js`: what stays the same across builds of one
// asset. Null for a name that does not look like `<name>-<hash>.<ext>`.
function assetIdentity(pathname) {
  const file = pathname.slice(pathname.lastIndexOf('/') + 1)
  const dot = file.lastIndexOf('.')
  const dash = file.lastIndexOf('-', dot)
  if (dot <= 0 || dash <= 0) return null
  return `${file.slice(0, dash)}|${file.slice(dot + 1)}`
}

// The cache name never changes, so each release's bundles would otherwise stay
// cached forever. Once a new build of an asset is stored, drop the old ones.
async function dropPreviousBuilds(cache, url) {
  const identity = assetIdentity(url.pathname)
  if (!identity) return
  for (const request of await cache.keys()) {
    const other = new URL(request.url)
    if (other.href !== url.href && assetIdentity(other.pathname) === identity) {
      await cache.delete(request)
    }
  }
}

function safePushPath(raw) {
  if (typeof raw !== 'string') return '/'
  if (!raw.startsWith('/') || raw.startsWith('//') || raw.includes('\\') || /\s/.test(raw)) {
    return '/'
  }
  return raw
}

function parsePushPayload(rawText) {
  let title = 'Billa-Gates'
  let body = ''
  let path = '/'
  if (rawText) {
    try {
      const parsed = JSON.parse(rawText)
      if (typeof parsed.title === 'string' && parsed.title.length > 0) title = parsed.title
      if (typeof parsed.body === 'string') body = parsed.body
      path = safePushPath(parsed.path)
    } catch {
      // Keep default fallback fields on malformed payloads.
    }
  }
  return {
    title,
    options: {
      body,
      icon: '/static/icon-192.png',
      badge: '/static/badge-96.png',
      data: { path },
    },
  }
}

async function openNotificationTarget(clientsApi, scopeUrl, rawPath) {
  const origin = new URL(scopeUrl).origin
  const parsed = new URL(safePushPath(rawPath), scopeUrl)
  const target = parsed.origin === origin ? parsed.href : new URL('/', scopeUrl).href
  const list = await clientsApi.matchAll({ type: 'window', includeUncontrolled: true })
  for (const client of list) {
    if (new URL(client.url).origin === origin) {
      try {
        if ('navigate' in client && typeof client.navigate === 'function') {
          await client.navigate(target)
        }
        await client.focus()
        return
      } catch {
        // navigate() rejects for a window this worker does not control (after a
        // hard reload, say). Open the target instead of doing nothing.
        break
      }
    }
  }
  await clientsApi.openWindow(target)
}

self.addEventListener('install', () => {
  // Activate this worker as soon as it finishes installing.
  self.skipWaiting()
})

self.addEventListener('activate', (event) => {
  event.waitUntil(
    (async () => {
      // Drop any caches from older worker versions.
      const keys = await caches.keys()
      await Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
      await self.clients.claim()
    })()
  )
})

self.addEventListener('fetch', (event) => {
  const { request } = event

  // Only ever consider GETs of our own immutable, hashed static assets.
  // Everything else — API requests, navigations, cross-origin — is left
  // entirely to the browser's default network handling (no interception).
  if (request.method !== 'GET') return

  let url
  try {
    url = new URL(request.url)
  } catch {
    return
  }

  if (url.origin !== self.location.origin) return
  if (!url.pathname.startsWith(HASHED_ASSET_PREFIX)) return

  // Cache-first for immutable assets; populate the cache on first miss.
  event.respondWith(
    (async () => {
      const cache = await caches.open(CACHE_NAME)
      const cached = await cache.match(request)
      if (cached) return cached

      const response = await fetch(request)
      if (response && response.ok) {
        cache
          .put(request, response.clone())
          .then(() => dropPreviousBuilds(cache, url))
          .catch(() => {})
      }
      return response
    })()
  )
})

self.addEventListener('push', (event) => {
  const rawText = event.data ? event.data.text() : null
  const { title, options } = parsePushPayload(rawText)
  event.waitUntil(self.registration.showNotification(title, options))
})

self.addEventListener('notificationclick', (event) => {
  event.notification.close()
  const path = event.notification.data ? event.notification.data.path : '/'
  event.waitUntil(openNotificationTarget(self.clients, self.registration.scope, path))
})
