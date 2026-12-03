import { Fingerprint } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Navigate, useLocation, useNavigate } from 'react-router-dom'
import billaLogo from '@/assets/billa.png'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Separator } from '@/components/ui/separator'
import * as api from '@/lib/api'
import { safeReturnPath, setTabToken } from '@/lib/auth'
import {
  PasskeyCancelledError,
  getBrowserPasskey,
  signalUnknownPasskey,
  usePasskeySupported,
} from '@/lib/passkeys'

export default function LoginPage() {
  const navigate = useNavigate()
  const location = useLocation()
  const queryClient = useQueryClient()
  const passkeySupported = usePasskeySupported()

  const [password, setPassword] = useState('')
  const [totpCode, setTotpCode] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)

  const returnTo = safeReturnPath((location.state as { from?: unknown } | null)?.from)

  const { data: authState } = useQuery({
    queryKey: ['authState'],
    queryFn: api.getAuthState,
    retry: false,
  })

  if (authState?.setup_required) {
    return <Navigate to="/setup" replace />
  }
  if (authState?.logged_in) {
    return <Navigate to={returnTo} replace />
  }

  async function handlePasskeyLogin() {
    setError(null)
    setPending(true)
    let rpId = ''
    let credentialId = ''
    try {
      const options = await api.passkeyLoginBegin()
      rpId = options.rpId
      const credential = await getBrowserPasskey(options)
      credentialId = credential.id
      const result = await api.passkeyLoginFinish(credential)
      setTabToken(result.tab_token)
      queryClient.setQueryData(['authState'], {
        setup_required: false,
        logged_in: true,
        has_passkeys: result.has_passkeys,
        idle_timeout_seconds: result.idle_timeout_seconds,
        expires_at: result.expires_at,
      })
      navigate(returnTo, { replace: true })
    } catch (err: unknown) {
      if (err instanceof PasskeyCancelledError) {
        return
      }
      const status = (err as { status?: number } | null)?.status
      if (status === 404 && rpId && credentialId) {
        void signalUnknownPasskey(rpId, credentialId)
      }
      setError(err instanceof Error ? err.message : 'Passkey sign in failed.')
    } finally {
      setPending(false)
    }
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault()
    setError(null)
    setPending(true)
    try {
      const result = await api.login(password, totpCode.trim())
      setTabToken(result.tab_token)
      queryClient.setQueryData(['authState'], {
        setup_required: false,
        logged_in: true,
        has_passkeys: result.has_passkeys,
        idle_timeout_seconds: result.idle_timeout_seconds,
        expires_at: result.expires_at,
      })
      navigate(returnTo, { replace: true })
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Sign in failed.')
    } finally {
      setPending(false)
    }
  }

  const showPasskeyButton = Boolean(authState?.has_passkeys && passkeySupported)

  return (
    <div className="flex min-h-screen items-center justify-center bg-background p-4">
      <Card className="w-full max-w-sm">
        <CardHeader className="text-center">
          <img
            src={billaLogo}
            alt="Billa-Gates"
            className="mx-auto mb-2 h-14 w-14 [image-rendering:pixelated]"
          />
          <CardTitle as="h2">Billa-Gates</CardTitle>
          <CardDescription>
            {showPasskeyButton
              ? 'Unlock with your passkey, or use password and authenticator code.'
              : 'Unlock with your admin password and authenticator code.'}
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          {showPasskeyButton && (
            <>
              <Button
                type="button"
                className="w-full"
                onClick={handlePasskeyLogin}
                disabled={pending}
              >
                <Fingerprint className="mr-2 h-4 w-4" aria-hidden="true" />
                Use a passkey
              </Button>
              <div className="relative flex items-center py-1">
                <Separator className="flex-1" />
                <span className="px-2 text-xs text-muted-foreground">or password &amp; TOTP</span>
                <Separator className="flex-1" />
              </div>
            </>
          )}

          <form onSubmit={handleSubmit} className="space-y-4">
            <div className="space-y-1.5">
              <Label htmlFor="login-password">Password</Label>
              <Input
                id="login-password"
                type="password"
                autoComplete="current-password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="login-totp">Authenticator code</Label>
              <Input
                id="login-totp"
                type="text"
                inputMode="numeric"
                autoComplete="one-time-code"
                maxLength={8}
                required
                value={totpCode}
                onChange={(e) => setTotpCode(e.target.value)}
              />
            </div>

            {error && <p className="text-sm text-destructive">{error}</p>}

            <Button
              type="submit"
              variant={showPasskeyButton ? 'outline' : 'default'}
              className="w-full"
              disabled={pending}
            >
              Sign in
            </Button>
          </form>
        </CardContent>
      </Card>
    </div>
  )
}
