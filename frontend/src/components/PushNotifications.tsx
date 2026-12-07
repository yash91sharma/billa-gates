import { Bell, Send, Trash2 } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import * as api from '@/lib/api'
import {
  getCurrentPushSubscription,
  isPushSupported,
  sha256Hex,
  subscribeBrowserPush,
  unsubscribeBrowserPush,
} from '@/lib/push'
import { queryKeys } from '@/lib/queryKeys'
import { defaultDeviceLabel } from '@/lib/utils'
import { Badge } from './ui/badge'
import { Button } from './ui/button'
import { Input } from './ui/input'
import { Label } from './ui/label'

export default function PushNotifications() {
  const queryClient = useQueryClient()
  const supported = isPushSupported()
  const [label, setLabel] = useState(() => defaultDeviceLabel())
  const [currentHash, setCurrentHash] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [removingId, setRemovingId] = useState<number | null>(null)
  const removingIdsRef = useRef<Set<number>>(new Set())
  const [statusMessage, setStatusMessage] = useState<string | null>(null)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)

  const { data } = useQuery({
    queryKey: queryKeys.pushState,
    queryFn: async () => (await api.getPushState()) ?? { vapid_public_key: '', subscriptions: [] },
  })

  useEffect(() => {
    if (!supported) return
    let active = true
    void getCurrentPushSubscription()
      .then((sub) => (sub ? sha256Hex(sub.endpoint) : null))
      .then((hash) => {
        if (active) setCurrentHash(hash)
      })
      .catch(() => {
        // Ignore unavailable SW in non-HTTPS contexts.
      })
    return () => {
      active = false
    }
  }, [supported, data])

  const permissionDenied =
    supported && typeof Notification !== 'undefined' && Notification.permission === 'denied'

  const thisDeviceSubscribed = Boolean(
    currentHash && data?.subscriptions.some((s) => s.endpoint_hash === currentHash)
  )

  async function handleEnable() {
    if (!data?.vapid_public_key) return
    const trimmed = label.trim()
    if (!trimmed) {
      setErrorMessage('Enter a device name first.')
      return
    }
    setStatusMessage(null)
    setErrorMessage(null)
    setBusy(true)
    try {
      const sub = await subscribeBrowserPush(data.vapid_public_key)
      await api.addPushSubscription({ ...sub, label: trimmed })
      setCurrentHash(await sha256Hex(sub.endpoint))
      await queryClient.invalidateQueries({ queryKey: queryKeys.pushState })
      setStatusMessage('Notifications enabled on this device.')
    } catch (err: unknown) {
      setErrorMessage(err instanceof Error ? err.message : 'Could not enable notifications.')
    } finally {
      setBusy(false)
    }
  }

  async function handleRemove(id: number, endpointHash: string) {
    if (removingIdsRef.current.has(id)) return
    removingIdsRef.current.add(id)
    setRemovingId(id)
    setStatusMessage(null)
    setErrorMessage(null)
    try {
      await api.deletePushSubscription(id)
      if (currentHash && endpointHash === currentHash) {
        await unsubscribeBrowserPush().catch(() => {})
        setCurrentHash(null)
      }
      await queryClient.invalidateQueries({ queryKey: queryKeys.pushState })
    } catch (err: unknown) {
      setErrorMessage(err instanceof Error ? err.message : 'Could not remove device.')
    } finally {
      removingIdsRef.current.delete(id)
      setRemovingId((cur) => (cur === id ? null : cur))
    }
  }

  async function handleSendTest() {
    setStatusMessage(null)
    setErrorMessage(null)
    setBusy(true)
    try {
      await api.sendTestPush()
      setStatusMessage('Test notification delivered.')
    } catch (err: unknown) {
      setErrorMessage(err instanceof Error ? err.message : 'Failed to send test notification.')
    } finally {
      setBusy(false)
    }
  }

  const subscriptions = data?.subscriptions ?? []

  return (
    <div className="space-y-4">
      {!supported && (
        <p className="text-sm text-muted-foreground">
          Web Push is not available in this browser tab. On iOS, add Billa-Gates to the Home Screen
          first.
        </p>
      )}

      {permissionDenied && (
        <p className="text-sm text-muted-foreground">
          Browser notifications are blocked in site permissions. Re-allow them in browser settings
          to enable alerts on this device.
        </p>
      )}

      {supported && !permissionDenied && !thisDeviceSubscribed && (
        <div className="flex flex-col gap-2 sm:flex-row sm:items-end">
          <div className="flex-1 space-y-1.5">
            <Label htmlFor="push-device-name">Device name</Label>
            <Input
              id="push-device-name"
              type="text"
              maxLength={64}
              value={label}
              onChange={(e) => setLabel(e.target.value)}
            />
          </div>
          <Button type="button" onClick={handleEnable} disabled={busy || !data?.vapid_public_key}>
            <Bell className="mr-1.5 h-4 w-4" aria-hidden="true" />
            Enable on this device
          </Button>
        </div>
      )}

      {subscriptions.length > 0 && (
        <ul className="divide-y divide-border rounded-lg border border-border">
          {subscriptions.map((sub) => (
            <li
              key={sub.id}
              className="flex flex-wrap items-center justify-between gap-2 px-3 py-2.5 text-sm"
            >
              <div className="min-w-0 space-y-0.5">
                <div className="flex items-center gap-2">
                  <span className="font-medium">{sub.label}</span>
                  {currentHash && sub.endpoint_hash === currentHash && (
                    <Badge variant="secondary">This device</Badge>
                  )}
                </div>
                <div className="text-xs text-muted-foreground">
                  Added {new Date(sub.created_at).toLocaleDateString()}
                </div>
              </div>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                disabled={removingId === sub.id}
                onClick={() => handleRemove(sub.id, sub.endpoint_hash)}
                aria-label={`Remove ${sub.label}`}
              >
                <Trash2 className="h-4 w-4" aria-hidden="true" />
                <span className="ml-1">Remove</span>
              </Button>
            </li>
          ))}
        </ul>
      )}

      <div>
        <Button
          type="button"
          variant="outline"
          onClick={handleSendTest}
          disabled={busy || subscriptions.length === 0}
        >
          <Send className="mr-1.5 h-4 w-4" aria-hidden="true" />
          Send test notification
        </Button>
      </div>

      {statusMessage && <p className="text-sm text-success-subtle-foreground">{statusMessage}</p>}
      {errorMessage && <p className="text-sm text-destructive">{errorMessage}</p>}
    </div>
  )
}
