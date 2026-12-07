import { Fingerprint, Trash2 } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import * as api from '@/lib/api'
import {
  PasskeyCancelledError,
  createBrowserPasskey,
  isDevicePasskeyPreferred,
  setDevicePasskeyPreferred,
  signalUnknownPasskey,
  syncAcceptedPasskeys,
  usePasskeySupported,
} from '@/lib/passkeys'
import { queryKeys } from '@/lib/queryKeys'
import { defaultDeviceLabel } from '@/lib/utils'
import { Badge } from './ui/badge'
import { Button } from './ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from './ui/card'
import { Input } from './ui/input'
import { Label } from './ui/label'
import { Switch } from './ui/switch'

export default function Passkeys() {
  const queryClient = useQueryClient()
  const supported = usePasskeySupported()
  const [label, setLabel] = useState(() => defaultDeviceLabel())
  const [autoPrompt, setAutoPrompt] = useState(() => isDevicePasskeyPreferred())
  const [busy, setBusy] = useState(false)
  const [removingId, setRemovingId] = useState<number | null>(null)
  const removingIdsRef = useRef<Set<number>>(new Set())
  const [message, setMessage] = useState<string | null>(null)

  const { data } = useQuery({
    queryKey: queryKeys.passkeys,
    queryFn: async () => (await api.getPasskeys()) ?? { rp_id: null, user_id: '', passkeys: [] },
  })

  useEffect(() => {
    if (!data?.rp_id || !data.user_id) return
    const ids = data.passkeys.filter((p) => p.rp_id === data.rp_id).map((p) => p.credential_id)
    void syncAcceptedPasskeys(data.rp_id, data.user_id, ids)
  }, [data])

  async function handleAdd() {
    const trimmed = label.trim()
    if (!trimmed) {
      setMessage('Enter a name for this passkey.')
      return
    }
    setMessage(null)
    setBusy(true)
    let createdId: string | null = null
    let rpId: string | null = null
    try {
      const options = await api.passkeyRegisterBegin()
      rpId = options.rp.id
      const credential = await createBrowserPasskey(options)
      createdId = credential.id
      await api.passkeyRegisterFinish(trimmed, credential)
      setDevicePasskeyPreferred(true)
      setAutoPrompt(true)
      await queryClient.invalidateQueries({ queryKey: queryKeys.passkeys })
      toast.success('Passkey saved')
    } catch (err: unknown) {
      if (err instanceof PasskeyCancelledError) {
        return
      }
      if (createdId && rpId) {
        void signalUnknownPasskey(rpId, createdId)
      }
      setMessage(err instanceof Error ? err.message : 'Could not add passkey.')
    } finally {
      setBusy(false)
    }
  }

  async function handleRemove(id: number) {
    if (removingIdsRef.current.has(id)) return
    removingIdsRef.current.add(id)
    setRemovingId(id)
    setMessage(null)
    try {
      await api.deletePasskey(id)
      if ((data?.passkeys.length ?? 0) <= 1) {
        setDevicePasskeyPreferred(false)
        setAutoPrompt(false)
      }
      await queryClient.invalidateQueries({ queryKey: queryKeys.passkeys })
      toast.success('Passkey removed')
    } catch (err: unknown) {
      setMessage(err instanceof Error ? err.message : 'Could not remove passkey.')
    } finally {
      removingIdsRef.current.delete(id)
      setRemovingId((cur) => (cur === id ? null : cur))
    }
  }

  function handleAutoPromptChange(checked: boolean) {
    setDevicePasskeyPreferred(checked)
    setAutoPrompt(checked)
  }

  const canRegister = supported === true && Boolean(data?.rp_id)

  return (
    <Card>
      <CardHeader>
        <CardTitle as="h2" className="flex items-center gap-2">
          <Fingerprint className="h-4 w-4 text-muted-foreground" aria-hidden="true" />
          Passkeys
        </CardTitle>
        <CardDescription>
          Unlock with fingerprint, face ID, or a hardware security key. Password and TOTP stay
          available as fallback.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {supported === false && (
          <p className="text-sm text-muted-foreground">
            This browser context does not support WebAuthn passkeys.
          </p>
        )}

        {supported === true && data && !data.rp_id && (
          <p className="text-sm text-muted-foreground">
            Open Billa-Gates through an HTTPS domain name (or localhost) to add a passkey.
          </p>
        )}

        {canRegister && (
          <div className="flex flex-col gap-2 sm:flex-row sm:items-end">
            <div className="flex-1 space-y-1.5">
              <Label htmlFor="passkey-name">Passkey name</Label>
              <Input
                id="passkey-name"
                type="text"
                maxLength={64}
                value={label}
                onChange={(e) => setLabel(e.target.value)}
              />
            </div>
            <Button type="button" onClick={handleAdd} disabled={busy}>
              Add passkey
            </Button>
          </div>
        )}

        {message && <p className="text-sm text-destructive">{message}</p>}

        {supported === true && data && data.passkeys.length > 0 && (
          <div className="flex items-center justify-between gap-4 rounded-lg border border-border px-3 py-2.5">
            <div className="space-y-0.5">
              <div id="passkey-auto-prompt-label" className="text-sm font-medium">
                Prompt automatically on this device
              </div>
              <p className="text-xs text-muted-foreground">
                Open the passkey prompt right away on the sign-in screen in this browser.
              </p>
            </div>
            <Switch
              checked={autoPrompt}
              onCheckedChange={handleAutoPromptChange}
              aria-labelledby="passkey-auto-prompt-label"
            />
          </div>
        )}

        {data && data.passkeys.length > 0 && (
          <ul className="divide-y divide-border rounded-lg border border-border">
            {data.passkeys.map((pk) => (
              <li
                key={pk.id}
                className="flex flex-wrap items-center justify-between gap-2 px-3 py-2.5 text-sm"
              >
                <div className="min-w-0 space-y-0.5">
                  <div className="flex items-center gap-2">
                    <span className="font-medium">{pk.label}</span>
                    {pk.backed_up && <Badge variant="secondary">Synced</Badge>}
                  </div>
                  <div className="text-xs text-muted-foreground">
                    Host: {pk.rp_id} · Added {new Date(pk.created_at).toLocaleDateString()} ·{' '}
                    {pk.last_used_at
                      ? `Last used ${new Date(pk.last_used_at).toLocaleDateString()}`
                      : 'Never used'}
                  </div>
                </div>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  disabled={removingId === pk.id}
                  onClick={() => handleRemove(pk.id)}
                  aria-label={`Remove ${pk.label}`}
                >
                  <Trash2 className="h-4 w-4" aria-hidden="true" />
                  <span className="ml-1">Remove</span>
                </Button>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  )
}
