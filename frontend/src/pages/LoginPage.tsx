import { Fingerprint } from 'lucide-react'
import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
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
  isDevicePasskeyPreferred,
  setDevicePasskeyPreferred,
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
  const [passkeyPending, setPasskeyPending] = useState(false)
  const [formPending, setFormPending] = useState(false)

  const abortRef = useRef<AbortController | null>(null)
  const autoTriggeredRef = useRef(false)

  const locationState = location.state as { from?: unknown; loggedOut?: unknown } | null
  const returnTo = safeReturnPath(locationState?.from)
  const justLoggedOut = locationState?.loggedOut === true

  const { data: authState } = useQuery({
    queryKey: ['authState'],
    queryFn: api.getAuthState,
    retry: false,
  })

  const runPasskeyLogin = useCallback(async () => {
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller

    setError(null)
    setPasskeyPending(true)
    let rpId = ''
    let credentialId = ''
    try {
      const options = await api.passkeyLoginBegin()
      if (controller.signal.aborted) return
      rpId = options.rpId
      const credential = await getBrowserPasskey(options, { signal: controller.signal })
      if (controller.signal.aborted) return
      credentialId = credential.id
      const result = await api.passkeyLoginFinish(credential)
      if (controller.signal.aborted) return
      setDevicePasskeyPreferred(true)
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
      if (controller.signal.aborted || err instanceof PasskeyCancelledError) {
        return
      }
      const status = (err as { status?: number } | null)?.status
      if (status === 404 && rpId && credentialId) {
        setDevicePasskeyPreferred(false)
        void signalUnknownPasskey(rpId, credentialId)
      }
      setError(err instanceof Error ? err.message : 'Passkey sign in failed.')
    } finally {
      if (abortRef.current === controller) {
        abortRef.current = null
        setPasskeyPending(false)
      }
    }
  }, [navigate, queryClient, returnTo])

  useEffect(() => {
    if (authState && !authState.has_passkeys) {
      setDevicePasskeyPreferred(false)
    }
  }, [authState])

  useEffect(() => {
    return () => {
      abortRef.current?.abort()
      abortRef.current = null
    }
  }, [])

  const canAutoPrompt =
    Boolean(
      authState &&
      !authState.setup_required &&
      !authState.logged_in &&
      authState.has_passkeys &&
      passkeySupported === true &&
      !justLoggedOut
    ) && isDevicePasskeyPreferred()

  useEffect(() => {
    if (!canAutoPrompt || autoTriggeredRef.current) return

    const trigger = () => {
      if (autoTriggeredRef.current) return
      autoTriggeredRef.current = true
      void runPasskeyLogin()
    }

    if (typeof document !== 'undefined' && document.visibilityState === 'hidden') {
      const onVisible = () => {
        if (document.visibilityState === 'visible') {
          document.removeEventListener('visibilitychange', onVisible)
          trigger()
        }
      }
      document.addEventListener('visibilitychange', onVisible)
      return () => {
        document.removeEventListener('visibilitychange', onVisible)
      }
    }

    trigger()
  }, [canAutoPrompt, runPasskeyLogin])

  if (authState?.setup_required) {
    return <Navigate to="/setup" replace />
  }
  if (authState?.logged_in) {
    return <Navigate to={returnTo} replace />
  }

  function handlePasskeyLogin() {
    autoTriggeredRef.current = true
    void runPasskeyLogin()
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault()
    autoTriggeredRef.current = true
    abortRef.current?.abort()
    abortRef.current = null
    setPasskeyPending(false)
    setError(null)
    setFormPending(true)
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
      setFormPending(false)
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
                disabled={passkeyPending || formPending}
              >
                <Fingerprint className="mr-2 h-4 w-4" aria-hidden="true" />
                {passkeyPending ? 'Waiting for passkey…' : 'Use a passkey'}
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
              disabled={formPending}
            >
              Sign in
            </Button>
          </form>
        </CardContent>
      </Card>
    </div>
  )
}
