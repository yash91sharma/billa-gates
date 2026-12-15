import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  getCurrentPushSubscription,
  isPushSupported,
  sha256Hex,
  subscribeBrowserPush,
  unsubscribeBrowserPush,
  urlBase64ToUint8Array,
} from './push'

const origServiceWorker = Object.getOwnPropertyDescriptor(navigator, 'serviceWorker')
const origPushManager = Object.getOwnPropertyDescriptor(window, 'PushManager')
const origNotification = Object.getOwnPropertyDescriptor(window, 'Notification')

function restoreBrowserGlobals() {
  if (origServiceWorker) {
    Object.defineProperty(navigator, 'serviceWorker', origServiceWorker)
  } else {
    delete (navigator as unknown as Record<string, unknown>).serviceWorker
  }
  if (origPushManager) {
    Object.defineProperty(window, 'PushManager', origPushManager)
  } else {
    delete (window as unknown as Record<string, unknown>).PushManager
  }
  if (origNotification) {
    Object.defineProperty(window, 'Notification', origNotification)
  } else {
    delete (window as unknown as Record<string, unknown>).Notification
  }
}

afterEach(() => {
  restoreBrowserGlobals()
  vi.restoreAllMocks()
})

describe('urlBase64ToUint8Array', () => {
  it('decodes base64url strings with URL-safe characters and missing padding', () => {
    // "foo?" in standard base64 is "Zm9vPw==", base64url without padding is "Zm9vPw"
    const bytes = urlBase64ToUint8Array('Zm9vPw')
    expect(Array.from(bytes)).toEqual([0x66, 0x6f, 0x6f, 0x3f])

    // 0xfb 0xff -> "+/8=" in base64 -> "-_8" in base64url
    const high = urlBase64ToUint8Array('-_8')
    expect(Array.from(high)).toEqual([0xfb, 0xff])
  })
})

describe('sha256Hex', () => {
  it('computes lowercase 64-char hex SHA-256 digest', async () => {
    const hash = await sha256Hex('abc')
    expect(hash).toBe('ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad')
  })
})

describe('isPushSupported', () => {
  it('returns false when PushManager or Notification is missing', () => {
    delete (window as unknown as Record<string, unknown>).PushManager
    expect(isPushSupported()).toBe(false)
  })

  it('returns true when serviceWorker, PushManager, and Notification are present', () => {
    Object.defineProperty(navigator, 'serviceWorker', { configurable: true, value: {} })
    Object.defineProperty(window, 'PushManager', { configurable: true, value: function () {} })
    Object.defineProperty(window, 'Notification', { configurable: true, value: function () {} })
    expect(isPushSupported()).toBe(true)
  })
})

describe('push subscription lifecycle', () => {
  function installPushEnv(opts: {
    permission?: NotificationPermission
    existingSub?: PushSubscription | null
    subscribeResult?: PushSubscription
  }) {
    const getSubscription = vi.fn().mockResolvedValue(opts.existingSub ?? null)
    const subscribe = vi.fn().mockResolvedValue(opts.subscribeResult)
    Object.defineProperty(navigator, 'serviceWorker', {
      configurable: true,
      value: {
        ready: Promise.resolve({
          pushManager: { getSubscription, subscribe },
        }),
      },
    })
    Object.defineProperty(window, 'PushManager', { configurable: true, value: function () {} })
    Object.defineProperty(window, 'Notification', {
      configurable: true,
      value: {
        requestPermission: vi.fn().mockResolvedValue(opts.permission ?? 'granted'),
      },
    })
    return { getSubscription, subscribe }
  }

  it('returns null from getCurrentPushSubscription when unsupported', async () => {
    delete (window as unknown as Record<string, unknown>).PushManager
    expect(await getCurrentPushSubscription()).toBeNull()
  })

  it('throws when notification permission is not granted', async () => {
    installPushEnv({ permission: 'denied' })
    await expect(subscribeBrowserPush('Zm9vPw')).rejects.toThrow(/permission was not granted/i)
  })

  it('reuses an existing push subscription when present', async () => {
    const existingSub = {
      endpoint: 'https://push.example/existing',
      toJSON: () => ({
        endpoint: 'https://push.example/existing',
        keys: { p256dh: 'p-key', auth: 'a-key' },
      }),
    } as unknown as PushSubscription
    const { subscribe } = installPushEnv({ existingSub })

    const result = await subscribeBrowserPush('Zm9vPw')
    expect(subscribe).not.toHaveBeenCalled()
    expect(result).toEqual({
      endpoint: 'https://push.example/existing',
      keys: { p256dh: 'p-key', auth: 'a-key' },
    })
  })

  function subscriptionFor(endpoint: string, serverKey: string | null) {
    return {
      endpoint,
      options: {
        applicationServerKey: serverKey ? urlBase64ToUint8Array(serverKey).buffer : null,
      },
      unsubscribe: vi.fn().mockResolvedValue(true),
      toJSON: () => ({ endpoint, keys: { p256dh: `${endpoint}-p`, auth: `${endpoint}-a` } }),
    }
  }

  it('reuses an existing subscription made with the same server key', async () => {
    const existing = subscriptionFor('https://push.example/same', 'Zm9vPw')
    const { subscribe } = installPushEnv({
      existingSub: existing as unknown as PushSubscription,
    })

    const res = await subscribeBrowserPush('Zm9vPw')
    expect(subscribe).not.toHaveBeenCalled()
    expect(existing.unsubscribe).not.toHaveBeenCalled()
    expect(res.endpoint).toBe('https://push.example/same')
  })

  it('replaces a subscription made with a different server key', async () => {
    // After the VAPID keypair is regenerated, the push service answers every
    // send for the old subscription with 403 — which the backend never prunes —
    // so the device would show as subscribed and never receive an alert.
    const stale = subscriptionFor('https://push.example/stale', 'b2xkLWtleQ')
    const fresh = subscriptionFor('https://push.example/fresh', 'Zm9vPw')
    const { subscribe } = installPushEnv({
      existingSub: stale as unknown as PushSubscription,
      subscribeResult: fresh as unknown as PushSubscription,
    })

    const res = await subscribeBrowserPush('Zm9vPw')
    expect(stale.unsubscribe).toHaveBeenCalledTimes(1)
    expect(subscribe).toHaveBeenCalledTimes(1)
    expect(res.endpoint).toBe('https://push.example/fresh')
  })

  it('creates a new push subscription when none exists and throws if incomplete', async () => {
    const newSub = {
      toJSON: () => ({
        endpoint: 'https://push.example/new',
        keys: { p256dh: 'new-p', auth: 'new-a' },
      }),
    } as unknown as PushSubscription
    const { subscribe } = installPushEnv({ subscribeResult: newSub })

    const res = await subscribeBrowserPush('Zm9vPw')
    expect(subscribe).toHaveBeenCalledWith({
      userVisibleOnly: true,
      applicationServerKey: expect.any(Uint8Array),
    })
    expect(res.endpoint).toBe('https://push.example/new')

    const brokenSub = {
      toJSON: () => ({ endpoint: 'https://push.example/broken', keys: {} }),
    } as unknown as PushSubscription
    installPushEnv({ subscribeResult: brokenSub })
    await expect(subscribeBrowserPush('Zm9vPw')).rejects.toThrow(/incomplete push subscription/i)
  })

  it('unsubscribes the current subscription when present', async () => {
    const unsubscribe = vi.fn().mockResolvedValue(true)
    const existingSub = { unsubscribe } as unknown as PushSubscription
    installPushEnv({ existingSub })
    await unsubscribeBrowserPush()
    expect(unsubscribe).toHaveBeenCalledTimes(1)
  })
})
