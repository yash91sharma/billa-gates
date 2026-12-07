import { fireEvent } from '@testing-library/react'
import { Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import LoginPage from './LoginPage'
import * as api from '../lib/api'
import { clearTabToken, getTabToken } from '../lib/auth'
import * as passkeyLib from '../lib/passkeys'
import { act, renderWithProviders, screen, userEvent, waitFor } from '../test/utils'

vi.mock('../lib/api')

describe('LoginPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.restoreAllMocks()
    clearTabToken()
    window.localStorage.clear()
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
    expect(passkeyLib.isDevicePasskeyPreferred()).toBe(true)
  })

  it('automatically triggers passkey login on mount when passkey is preferred on this device', async () => {
    passkeyLib.setDevicePasskeyPreferred(true)
    vi.spyOn(passkeyLib, 'usePasskeySupported').mockReturnValue(true)
    const getSpy = vi.spyOn(passkeyLib, 'getBrowserPasskey').mockResolvedValue({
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
      tab_token: 'auto-passkey-token',
    })

    renderWithProviders(
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/" element={<div>Dashboard Home</div>} />
      </Routes>,
      { route: '/login' }
    )

    await waitFor(() => {
      expect(screen.getByText('Dashboard Home')).toBeInTheDocument()
    })
    expect(api.passkeyLoginBegin).toHaveBeenCalledTimes(1)
    expect(getSpy).toHaveBeenCalledWith(
      expect.objectContaining({ challenge: 'ch1234' }),
      expect.objectContaining({ signal: expect.any(AbortSignal) })
    )
    expect(getTabToken()).toBe('auto-passkey-token')
  })

  it('does not auto-trigger passkey right after explicit logout', async () => {
    passkeyLib.setDevicePasskeyPreferred(true)
    vi.spyOn(passkeyLib, 'usePasskeySupported').mockReturnValue(true)
    vi.mocked(api.getAuthState).mockResolvedValue({
      setup_required: false,
      logged_in: false,
      has_passkeys: true,
      idle_timeout_seconds: 300,
      expires_at: null,
    })

    renderWithProviders(
      <Routes>
        <Route path="/login" element={<LoginPage />} />
      </Routes>,
      { route: { pathname: '/login', state: { loggedOut: true } } }
    )

    await screen.findByRole('button', { name: /use a passkey/i })
    expect(api.passkeyLoginBegin).not.toHaveBeenCalled()
  })

  it('silently falls back to the login form when auto-triggered passkey is cancelled', async () => {
    passkeyLib.setDevicePasskeyPreferred(true)
    vi.spyOn(passkeyLib, 'usePasskeySupported').mockReturnValue(true)
    vi.spyOn(passkeyLib, 'getBrowserPasskey').mockRejectedValue(
      new passkeyLib.PasskeyCancelledError()
    )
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

    renderWithProviders(<LoginPage />, { route: '/login' })

    await waitFor(() => {
      expect(api.passkeyLoginBegin).toHaveBeenCalledTimes(1)
    })
    await waitFor(() => {
      expect(screen.getByRole('button', { name: /use a passkey/i })).toBeEnabled()
    })
    expect(screen.queryByText(/failed|cancelled/i)).not.toBeInTheDocument()
  })

  it('clears device passkey preference if server has no passkeys left', async () => {
    passkeyLib.setDevicePasskeyPreferred(true)
    vi.spyOn(passkeyLib, 'usePasskeySupported').mockReturnValue(true)
    vi.mocked(api.getAuthState).mockResolvedValue({
      setup_required: false,
      logged_in: false,
      has_passkeys: false,
      idle_timeout_seconds: 300,
      expires_at: null,
    })

    renderWithProviders(<LoginPage />, { route: '/login' })

    await waitFor(() => {
      expect(passkeyLib.isDevicePasskeyPreferred()).toBe(false)
    })
    expect(api.passkeyLoginBegin).not.toHaveBeenCalled()
  })

  it('waits until document becomes visible before auto-prompting passkey', async () => {
    passkeyLib.setDevicePasskeyPreferred(true)
    vi.spyOn(passkeyLib, 'usePasskeySupported').mockReturnValue(true)
    vi.spyOn(passkeyLib, 'getBrowserPasskey').mockRejectedValue(
      new passkeyLib.PasskeyCancelledError()
    )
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

    let visibility: DocumentVisibilityState = 'hidden'
    Object.defineProperty(document, 'visibilityState', {
      configurable: true,
      get: () => visibility,
    })

    try {
      renderWithProviders(<LoginPage />, { route: '/login' })
      await screen.findByRole('button', { name: /use a passkey/i })
      expect(api.passkeyLoginBegin).not.toHaveBeenCalled()

      visibility = 'visible'
      act(() => {
        document.dispatchEvent(new Event('visibilitychange'))
      })

      await waitFor(() => {
        expect(api.passkeyLoginBegin).toHaveBeenCalledTimes(1)
      })
    } finally {
      Object.defineProperty(document, 'visibilityState', {
        configurable: true,
        get: () => 'visible',
      })
    }
  })

  it('aborts an in-flight auto-prompt when the user signs in with password and TOTP', async () => {
    passkeyLib.setDevicePasskeyPreferred(true)
    vi.spyOn(passkeyLib, 'usePasskeySupported').mockReturnValue(true)

    let capturedSignal: AbortSignal | undefined
    vi.spyOn(passkeyLib, 'getBrowserPasskey').mockImplementation((_opts, cfg) => {
      capturedSignal = cfg?.signal
      return new Promise(() => {})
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
    vi.mocked(api.login).mockResolvedValue({
      setup_required: false,
      logged_in: true,
      has_passkeys: true,
      idle_timeout_seconds: 300,
      expires_at: '2026-12-03T20:05:00Z',
      tab_token: 'pw-ram-token',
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
      expect(capturedSignal).toBeDefined()
    })
    expect(capturedSignal?.aborted).toBe(false)

    await user.type(screen.getByLabelText(/^password$/i), 'my-super-secure-password')
    await user.type(screen.getByLabelText(/authenticator code/i), '654321')
    await user.click(screen.getByRole('button', { name: /sign in/i }))

    await waitFor(() => {
      expect(screen.getByText('Dashboard Home')).toBeInTheDocument()
    })
    expect(capturedSignal?.aborted).toBe(true)
    expect(getTabToken()).toBe('pw-ram-token')
  })

  it('signals unknown credential and clears device preference on 404 passkey finish', async () => {
    passkeyLib.setDevicePasskeyPreferred(true)
    vi.spyOn(passkeyLib, 'usePasskeySupported').mockReturnValue(true)
    const signalSpy = vi.spyOn(passkeyLib, 'signalUnknownPasskey').mockResolvedValue(undefined)
    vi.spyOn(passkeyLib, 'getBrowserPasskey').mockResolvedValue({
      id: 'staleCredId',
      rawId: 'staleCredId',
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
    vi.mocked(api.passkeyLoginFinish).mockRejectedValue(
      Object.assign(new Error('Passkey not found'), { status: 404 })
    )

    renderWithProviders(<LoginPage />, { route: '/login' })

    await waitFor(() => {
      expect(screen.getByText(/passkey not found/i)).toBeInTheDocument()
    })
    expect(signalSpy).toHaveBeenCalledWith('bg.example.com', 'staleCredId')
    expect(passkeyLib.isDevicePasskeyPreferred()).toBe(false)
  })

  it('ignores concurrent form submits while login is in flight', async () => {
    let resolveLogin!: (v: Awaited<ReturnType<typeof api.login>>) => void
    vi.mocked(api.login).mockImplementation(() => new Promise((res) => (resolveLogin = res)))

    const user = userEvent.setup()
    const { container } = renderWithProviders(<LoginPage />, { route: '/login' })
    await waitFor(() => expect(screen.getByLabelText(/^password$/i)).toBeInTheDocument())

    await user.type(screen.getByLabelText(/^password$/i), 'my-super-secure-password')
    await user.type(screen.getByLabelText(/authenticator code/i), '654321')
    const form = container.querySelector('form')!
    fireEvent.submit(form)
    fireEvent.submit(form)

    expect(api.login).toHaveBeenCalledTimes(1)
    await act(async () => {
      resolveLogin({
        setup_required: false,
        logged_in: true,
        has_passkeys: false,
        idle_timeout_seconds: 300,
        expires_at: '2026-12-03T20:00:00Z',
        tab_token: 'tok',
      })
      await Promise.resolve()
    })
  })
})
