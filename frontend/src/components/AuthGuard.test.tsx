import { Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import AuthGuard from './AuthGuard'
import * as api from '../lib/api'
import { renderWithProviders, screen, waitFor } from '../test/utils'

vi.mock('../lib/api')

function renderGuarded(route = '/jobs') {
  return renderWithProviders(
    <Routes>
      <Route path="/setup" element={<div>Setup Screen</div>} />
      <Route path="/login" element={<div>Login Screen</div>} />
      <Route element={<AuthGuard />}>
        <Route path="/" element={<div>Dashboard Screen</div>} />
        <Route path="/jobs" element={<div>Jobs Screen</div>} />
      </Route>
    </Routes>,
    { route }
  )
}

describe('AuthGuard', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('redirects to /setup when setup_required is true', async () => {
    vi.mocked(api.getAuthState).mockResolvedValue({
      setup_required: true,
      logged_in: false,
      has_passkeys: false,
      idle_timeout_seconds: 300,
      expires_at: null,
    })

    renderGuarded('/jobs')
    await waitFor(() => {
      expect(screen.getByText('Setup Screen')).toBeInTheDocument()
    })
  })

  it('redirects to /login when logged_in is false', async () => {
    vi.mocked(api.getAuthState).mockResolvedValue({
      setup_required: false,
      logged_in: false,
      has_passkeys: false,
      idle_timeout_seconds: 300,
      expires_at: null,
    })

    renderGuarded('/jobs')
    await waitFor(() => {
      expect(screen.getByText('Login Screen')).toBeInTheDocument()
    })
  })

  it('renders child route when logged_in is true', async () => {
    vi.mocked(api.getAuthState).mockResolvedValue({
      setup_required: false,
      logged_in: true,
      has_passkeys: false,
      idle_timeout_seconds: 300,
      expires_at: '2026-12-03T20:00:00Z',
    })

    renderGuarded('/jobs')
    await waitFor(() => {
      expect(screen.getByText('Jobs Screen')).toBeInTheDocument()
    })
  })
})
