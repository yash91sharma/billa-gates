import { useRef, useState, type FormEvent } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Navigate, useNavigate } from 'react-router-dom'
import billaLogo from '@/assets/billa.png'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import * as api from '@/lib/api'
import { applyAuthSession } from '@/lib/auth'
import { queryKeys } from '@/lib/queryKeys'
import type { SetupBeginOut } from '@/lib/types'

export default function SetupPage() {
  const navigate = useNavigate()
  const queryClient = useQueryClient()

  const [token, setToken] = useState('')
  const [totpSetup, setTotpSetup] = useState<SetupBeginOut | null>(null)
  const [password, setPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [totpCode, setTotpCode] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const pendingRef = useRef(false)

  const { data: authState } = useQuery({
    queryKey: queryKeys.authState,
    queryFn: api.getAuthState,
    retry: false,
  })

  if (authState && !authState.setup_required) {
    return <Navigate to={authState.logged_in ? '/' : '/login'} replace />
  }

  async function handleBegin(e: FormEvent) {
    e.preventDefault()
    if (pendingRef.current) return
    pendingRef.current = true
    setError(null)
    setPending(true)
    try {
      const result = await api.setupBegin(token.trim())
      setTotpSetup(result)
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Could not verify setup token.')
    } finally {
      pendingRef.current = false
      setPending(false)
    }
  }

  async function handleFinish(e: FormEvent) {
    e.preventDefault()
    if (pendingRef.current) return
    setError(null)
    if (password.length < 12) {
      setError('Password must be at least 12 characters.')
      return
    }
    if (password !== confirmPassword) {
      setError('Passwords do not match.')
      return
    }
    pendingRef.current = true
    setPending(true)
    try {
      const result = await api.setupFinish(token.trim(), password, totpCode.trim())
      applyAuthSession(queryClient, result)
      navigate('/', { replace: true })
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Could not finish setup.')
    } finally {
      pendingRef.current = false
      setPending(false)
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-background p-4">
      <Card className="w-full max-w-md">
        <CardHeader className="text-center">
          <img
            src={billaLogo}
            alt="Billa-Gates"
            className="mx-auto mb-2 h-14 w-14 [image-rendering:pixelated]"
          />
          <CardTitle as="h2">First-time setup</CardTitle>
          <CardDescription>
            {totpSetup
              ? 'Scan the QR code in your authenticator app, then set an admin password.'
              : 'Enter the one-time setup token from the container log (docker logs billa-gates).'}
          </CardDescription>
        </CardHeader>
        <CardContent>
          {!totpSetup ? (
            <form onSubmit={handleBegin} className="space-y-4">
              <div className="space-y-1.5">
                <Label htmlFor="setup-token">Setup token</Label>
                <Input
                  id="setup-token"
                  type="password"
                  autoComplete="off"
                  required
                  value={token}
                  onChange={(e) => setToken(e.target.value)}
                />
              </div>
              {error && <p className="text-sm text-destructive">{error}</p>}
              <Button type="submit" className="w-full" disabled={pending}>
                Continue
              </Button>
            </form>
          ) : (
            <form onSubmit={handleFinish} className="space-y-4">
              <div className="flex flex-col items-center gap-2 rounded-md border border-border bg-card p-3">
                <img
                  src={`data:image/svg+xml;charset=utf-8,${encodeURIComponent(totpSetup.qr_svg)}`}
                  alt="TOTP QR code"
                  className="h-44 w-44"
                />
                <code className="break-all text-xs text-muted-foreground">
                  {totpSetup.totp_secret}
                </code>
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="setup-password">Password</Label>
                <Input
                  id="setup-password"
                  type="password"
                  autoComplete="new-password"
                  minLength={12}
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="setup-password-confirm">Confirm password</Label>
                <Input
                  id="setup-password-confirm"
                  type="password"
                  autoComplete="new-password"
                  minLength={12}
                  required
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="setup-totp">Authenticator code</Label>
                <Input
                  id="setup-totp"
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
              <Button type="submit" className="w-full" disabled={pending}>
                Complete setup
              </Button>
            </form>
          )}
        </CardContent>
      </Card>
    </div>
  )
}
