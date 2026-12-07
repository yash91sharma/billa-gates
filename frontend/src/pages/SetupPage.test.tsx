import { fireEvent } from '@testing-library/react'
import { Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import SetupPage from './SetupPage'
import * as api from '../lib/api'
import { clearTabToken, getTabToken } from '../lib/auth'
import { act, renderWithProviders, screen, userEvent, waitFor } from '../test/utils'

vi.mock('../lib/api')

describe('SetupPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    clearTabToken()
    vi.mocked(api.getAuthState).mockResolvedValue({
      setup_required: true,
      logged_in: false,
      has_passkeys: false,
      idle_timeout_seconds: 300,
      expires_at: null,
    })
  })

  it('walks through setup token -> TOTP QR -> password + code and stores tab token', async () => {
    vi.mocked(api.setupBegin).mockResolvedValue({
      totp_secret: 'JBSWY3DPEHPK3PXP',
      otpauth_uri: 'otpauth://totp/Billa-Gates:admin?secret=JBSWY3DPEHPK3PXP',
      qr_svg: '<svg xmlns="http://www.w3.org/2000/svg"></svg>',
    })
    vi.mocked(api.setupFinish).mockResolvedValue({
      setup_required: false,
      logged_in: true,
      has_passkeys: false,
      idle_timeout_seconds: 300,
      expires_at: '2026-12-03T20:00:00Z',
      tab_token: 'ram-token-123',
    })

    const user = userEvent.setup()
    renderWithProviders(
      <Routes>
        <Route path="/setup" element={<SetupPage />} />
        <Route path="/" element={<div>Dashboard Home</div>} />
      </Routes>,
      { route: '/setup' }
    )

    await waitFor(() => {
      expect(screen.getByLabelText(/setup token/i)).toBeInTheDocument()
    })

    await user.type(screen.getByLabelText(/setup token/i), 'one-time-token')
    await user.click(screen.getByRole('button', { name: /continue/i }))

    await waitFor(() => {
      expect(screen.getByText('JBSWY3DPEHPK3PXP')).toBeInTheDocument()
    })
    expect(screen.getByAltText(/totp qr code/i)).toBeInTheDocument()

    await user.type(screen.getByLabelText(/^password$/i), 'super-secure-password')
    await user.type(screen.getByLabelText(/confirm password/i), 'super-secure-password')
    await user.type(screen.getByLabelText(/authenticator code/i), '123456')
    await user.click(screen.getByRole('button', { name: /complete setup/i }))

    await waitFor(() => {
      expect(screen.getByText('Dashboard Home')).toBeInTheDocument()
    })
    expect(getTabToken()).toBe('ram-token-123')
  })

  it('shows inline error when setup token is rejected', async () => {
    vi.mocked(api.setupBegin).mockRejectedValue(
      Object.assign(new Error('The setup token is not correct'), { status: 403 })
    )

    const user = userEvent.setup()
    renderWithProviders(<SetupPage />, { route: '/setup' })

    await waitFor(() => {
      expect(screen.getByLabelText(/setup token/i)).toBeInTheDocument()
    })
    await user.type(screen.getByLabelText(/setup token/i), 'bad-token')
    await user.click(screen.getByRole('button', { name: /continue/i }))

    await waitFor(() => {
      expect(screen.getByText(/setup token is not correct/i)).toBeInTheDocument()
    })
  })

  it('ignores concurrent submits while setupBegin is in flight', async () => {
    let resolveBegin!: (v: Awaited<ReturnType<typeof api.setupBegin>>) => void
    vi.mocked(api.setupBegin).mockImplementation(() => new Promise((res) => (resolveBegin = res)))

    const user = userEvent.setup()
    const { container } = renderWithProviders(<SetupPage />, { route: '/setup' })
    await waitFor(() => expect(screen.getByLabelText(/setup token/i)).toBeInTheDocument())

    await user.type(screen.getByLabelText(/setup token/i), 'one-time-token')
    const form = container.querySelector('form')!
    fireEvent.submit(form)
    fireEvent.submit(form)

    expect(api.setupBegin).toHaveBeenCalledTimes(1)
    await act(async () => {
      resolveBegin({
        totp_secret: 'JBSWY3DPEHPK3PXP',
        otpauth_uri: 'otpauth://totp/Billa-Gates:admin?secret=JBSWY3DPEHPK3PXP',
        qr_svg: '<svg xmlns="http://www.w3.org/2000/svg"></svg>',
      })
      await Promise.resolve()
    })
  })
})
