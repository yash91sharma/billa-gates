import { Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import LoginPage from './LoginPage'
import * as api from '../lib/api'
import { clearTabToken, getTabToken } from '../lib/auth'
import { renderWithProviders, screen, userEvent, waitFor } from '../test/utils'

vi.mock('../lib/api')

describe('LoginPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    clearTabToken()
    vi.mocked(api.getAuthState).mockResolvedValue({
      setup_required: false,
      logged_in: false,
      has_passkeys: false,
      idle_timeout_seconds: 300,
      expires_at: null,
    })
  })

  it('submits password and TOTP code, stores RAM tab token, and navigates home', async () => {
    vi.mocked(api.login).mockResolvedValue({
      setup_required: false,
      logged_in: true,
      has_passkeys: false,
      idle_timeout_seconds: 300,
      expires_at: '2026-12-03T20:00:00Z',
      tab_token: 'login-ram-token',
    })

    const user = userEvent.setup()
    renderWithProviders(
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/" element={<div>Dashboard Home</div>} />
      </Routes>,
      { route: '/login' }
    )

    await waitFor(() => {
      expect(screen.getByLabelText(/^password$/i)).toBeInTheDocument()
    })

    await user.type(screen.getByLabelText(/^password$/i), 'my-super-secure-password')
    await user.type(screen.getByLabelText(/authenticator code/i), '654321')
    await user.click(screen.getByRole('button', { name: /sign in/i }))

    await waitFor(() => {
      expect(screen.getByText('Dashboard Home')).toBeInTheDocument()
    })
    expect(getTabToken()).toBe('login-ram-token')
  })

  it('renders inline error on failed login', async () => {
    vi.mocked(api.login).mockRejectedValue(
      Object.assign(new Error('The password or the TOTP code is not correct'), { status: 401 })
    )

    const user = userEvent.setup()
    renderWithProviders(<LoginPage />, { route: '/login' })

    await waitFor(() => {
      expect(screen.getByLabelText(/^password$/i)).toBeInTheDocument()
    })
    await user.type(screen.getByLabelText(/^password$/i), 'wrong-password-1234')
    await user.type(screen.getByLabelText(/authenticator code/i), '000000')
    await user.click(screen.getByRole('button', { name: /sign in/i }))

    await waitFor(() => {
      expect(screen.getByText(/password or the totp code is not correct/i)).toBeInTheDocument()
    })
  })

  it('shows 1-tap passkey login when has_passkeys is true and browser supports it', async () => {
    const passkeyLib = await import('../lib/passkeys')
    vi.spyOn(passkeyLib, 'usePasskeySupported').mockReturnValue(true)
    vi.spyOn(passkeyLib, 'getBrowserPasskey').mockResolvedValue({
      id: 'cred1234',
      rawId: 'cred1234',
      type: 'public-key',
      response: {
        clientDataJSON: 'cdj',
        authenticatorData: 'ad',
        signature: 'sig',
      },
    })
    vi.mocked(api.getAuthState).mockResolvedValue({
      setup_required: false,
      logged_in: false,
      has_passkeys: true,
      idle_timeout_seconds: 300,
      expires_at: null,
    })
    vi.mocked(api.passkeyLoginBegin).mockResolvedValue({
      challenge: 'ch1234',
      timeout: 60000,
      rpId: 'bg.example.com',
      allowCredentials: [],
      userVerification: 'required',
    })
    vi.mocked(api.passkeyLoginFinish).mockResolvedValue({
      setup_required: false,
      logged_in: true,
      has_passkeys: true,
      idle_timeout_seconds: 300,
      expires_at: '2026-12-03T20:05:00Z',
      tab_token: 'passkey-ram-token',
    })

    const user = userEvent.setup()
    renderWithProviders(
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/" element={<div>Dashboard Home</div>} />
      </Routes>,
      { route: '/login' }
    )

    const btn = await screen.findByRole('button', { name: /use a passkey/i })
    await user.click(btn)

    await waitFor(() => {
      expect(screen.getByText('Dashboard Home')).toBeInTheDocument()
    })
    expect(getTabToken()).toBe('passkey-ram-token')
  })
})
