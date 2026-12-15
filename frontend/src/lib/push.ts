/** Browser Web Push helpers (RFC 8030 / VAPID + Web Crypto SHA-256). */

export function isPushSupported(): boolean {
  return (
    typeof window !== 'undefined' &&
    'serviceWorker' in navigator &&
    'PushManager' in window &&
    'Notification' in window
  )
}

export function urlBase64ToUint8Array(base64Url: string): Uint8Array<ArrayBuffer> {
  const padding = '='.repeat((4 - (base64Url.length % 4)) % 4)
  const base64 = (base64Url + padding).replace(/-/g, '+').replace(/_/g, '/')
  const raw = atob(base64)
  const buffer = new ArrayBuffer(raw.length)
  const bytes = new Uint8Array(buffer)
  for (let i = 0; i < raw.length; i += 1) {
    bytes[i] = raw.charCodeAt(i)
  }
  return bytes
}

export async function sha256Hex(value: string): Promise<string> {
  const encoded = new TextEncoder().encode(value)
  const digest = await crypto.subtle.digest('SHA-256', encoded)
  return Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, '0'))
    .join('')
}

export async function getCurrentPushSubscription(): Promise<PushSubscription | null> {
  if (!isPushSupported()) return null
  const reg = await navigator.serviceWorker.ready
  return reg.pushManager.getSubscription()
}

/** True only when the browser reports the subscription's key and it differs. */
function madeWithDifferentKey(sub: PushSubscription, serverKey: Uint8Array): boolean {
  const key = sub.options?.applicationServerKey
  if (!key) return false
  const bytes = new Uint8Array(key)
  return bytes.length !== serverKey.length || bytes.some((b, i) => b !== serverKey[i])
}

export async function subscribeBrowserPush(vapidPublicKey: string): Promise<{
  endpoint: string
  keys: { p256dh: string; auth: string }
}> {
  const permission = await Notification.requestPermission()
  if (permission !== 'granted') {
    throw new Error('Notification permission was not granted.')
  }
  const reg = await navigator.serviceWorker.ready
  const serverKey = urlBase64ToUint8Array(vapidPublicKey)
  let existing = await reg.pushManager.getSubscription()
  // A subscription is bound to the key it was made with. After the server's
  // VAPID keypair is regenerated, the push service refuses every send for the
  // old one with 403 (which is not pruned), so reusing it leaves a device that
  // shows as subscribed and never gets an alert.
  if (existing && madeWithDifferentKey(existing, serverKey)) {
    await existing.unsubscribe()
    existing = null
  }
  const sub =
    existing ??
    (await reg.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: serverKey,
    }))
  const json = sub.toJSON()
  if (!json.endpoint || !json.keys?.p256dh || !json.keys?.auth) {
    throw new Error('Browser returned an incomplete push subscription.')
  }
  return {
    endpoint: json.endpoint,
    keys: { p256dh: json.keys.p256dh, auth: json.keys.auth },
  }
}

export async function unsubscribeBrowserPush(): Promise<void> {
  const sub = await getCurrentPushSubscription()
  if (sub) {
    await sub.unsubscribe()
  }
}
