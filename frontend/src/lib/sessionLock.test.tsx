import { act, renderHook } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import type { ReactNode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from './api'
import { clearTabToken, getTabToken, setTabToken } from './auth'
import { useSessionLock } from './sessionLock'

vi.mock('./api')

const mockNavigate = vi.fn()
vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual<typeof import('react-router-dom')>('react-router-dom')
  return {
    ...actual,
    useNavigate: () => mockNavigate,
  }
})

function makeWrapper(route = '/jobs') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return {
    qc,
    wrapper: ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={[route]}>{children}</MemoryRouter>
      </QueryClientProvider>
    ),
  }
}

describe('useSessionLock', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    vi.clearAllMocks()
    clearTabToken()
    Object.defineProperty(document, 'hidden', { configurable: true, value: false })
  })

  afterEach(() => {
    clearTabToken()
    vi.useRealTimers()
  })

  it('sends throttled keepalive on user activity and locks after 5 minutes idle', async () => {
    setTabToken('active-tab-token')
    vi.mocked(api.keepalive).mockResolvedValue({
      expires_at: '2026-12-03T20:05:00Z',
      idle_timeout_seconds: 300,
    })
    vi.mocked(api.logout).mockResolvedValue(undefined)

    const { wrapper } = makeWrapper('/jobs')
    renderHook(() => useSessionLock({ idleTimeoutSeconds: 300 }), { wrapper })

    // User interacts after 61s -> keepalive fires once
    await act(async () => {
      vi.advanceTimersByTime(61_000)
      window.dispatchEvent(new Event('pointerdown'))
      await Promise.resolve()
    })
    expect(api.keepalive).toHaveBeenCalledTimes(1)

    // Another interaction 10s later is throttled (no second keepalive yet)
    await act(async () => {
      vi.advanceTimersByTime(10_000)
      window.dispatchEvent(new Event('keydown'))
      await Promise.resolve()
    })
    expect(api.keepalive).toHaveBeenCalledTimes(1)

    // Sit idle for >= 5 minutes -> locks, clears RAM token, redirects to /login with from
    await act(async () => {
      vi.advanceTimersByTime(315_000)
      await Promise.resolve()
    })
    expect(getTabToken()).toBeNull()
    expect(mockNavigate).toHaveBeenCalledWith('/login', {
      replace: true,
      state: { from: '/jobs' },
    })
  })

  it('shows privacy cover while hidden and locks immediately if hidden >= 5 minutes', async () => {
    setTabToken('hidden-tab-token')
    vi.mocked(api.logout).mockResolvedValue(undefined)

    const { wrapper } = makeWrapper('/settings')
    const { result } = renderHook(() => useSessionLock({ idleTimeoutSeconds: 300 }), { wrapper })
    expect(result.current.coverVisible).toBe(false)

    // Tab becomes hidden -> cover shows immediately
    await act(async () => {
      Object.defineProperty(document, 'hidden', { configurable: true, value: true })
      document.dispatchEvent(new Event('visibilitychange'))
    })
    expect(result.current.coverVisible).toBe(true)

    // Return after 6 minutes -> locks immediately
    await act(async () => {
      vi.advanceTimersByTime(360_000)
      Object.defineProperty(document, 'hidden', { configurable: true, value: false })
      document.dispatchEvent(new Event('visibilitychange'))
      await Promise.resolve()
    })
    expect(getTabToken()).toBeNull()
    expect(mockNavigate).toHaveBeenCalledWith('/login', {
      replace: true,
      state: { from: '/settings' },
    })
  })

  it('re-verifies session when resumed within 5 minutes and removes cover if valid', async () => {
    setTabToken('resumed-tab-token')
    vi.mocked(api.getAuthState).mockResolvedValue({
      setup_required: false,
      logged_in: true,
      has_passkeys: false,
      idle_timeout_seconds: 300,
      expires_at: '2026-12-03T20:05:00Z',
    })

    const { wrapper } = makeWrapper('/jobs')
    const { result } = renderHook(() => useSessionLock({ idleTimeoutSeconds: 300 }), { wrapper })

    await act(async () => {
      Object.defineProperty(document, 'hidden', { configurable: true, value: true })
      document.dispatchEvent(new Event('visibilitychange'))
    })
    expect(result.current.coverVisible).toBe(true)

    await act(async () => {
      vi.advanceTimersByTime(60_000)
      Object.defineProperty(document, 'hidden', { configurable: true, value: false })
      document.dispatchEvent(new Event('visibilitychange'))
      await Promise.resolve()
    })
    expect(api.getAuthState).toHaveBeenCalledTimes(1)
    expect(result.current.coverVisible).toBe(false)
    expect(getTabToken()).toBe('resumed-tab-token')
  })

  it('sends best-effort keepalive logout on pagehide', async () => {
    setTabToken('closing-tab-token')
    const fetchMock = vi.fn().mockResolvedValue({ ok: true })
    vi.stubGlobal('fetch', fetchMock)

    const { wrapper } = makeWrapper('/jobs')
    renderHook(() => useSessionLock({ idleTimeoutSeconds: 300 }), { wrapper })

    act(() => {
      window.dispatchEvent(new Event('pagehide'))
    })
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/auth/logout',
      expect.objectContaining({
        method: 'POST',
        keepalive: true,
        headers: expect.objectContaining({ Authorization: 'Bearer closing-tab-token' }),
      })
    )
    vi.unstubAllGlobals()
  })

  it('keeps privacy cover visible if tab hides again while getAuthState is in flight', async () => {
    setTabToken('race-tab-token')
    let resolveAuth!: (state: {
      setup_required: boolean
      logged_in: boolean
      has_passkeys: boolean
      idle_timeout_seconds: number
      expires_at: string | null
    }) => void
    vi.mocked(api.getAuthState).mockImplementation(
      () =>
        new Promise((res) => {
          resolveAuth = res
        })
    )

    const { wrapper } = makeWrapper('/jobs')
    const { result } = renderHook(() => useSessionLock({ idleTimeoutSeconds: 300 }), { wrapper })

    // Hide -> show (starts getAuthState) -> hide again before response arrives
    await act(async () => {
      Object.defineProperty(document, 'hidden', { configurable: true, value: true })
      document.dispatchEvent(new Event('visibilitychange'))
    })
    await act(async () => {
      Object.defineProperty(document, 'hidden', { configurable: true, value: false })
      document.dispatchEvent(new Event('visibilitychange'))
    })
    await act(async () => {
      Object.defineProperty(document, 'hidden', { configurable: true, value: true })
      document.dispatchEvent(new Event('visibilitychange'))
    })
    expect(result.current.coverVisible).toBe(true)

    await act(async () => {
      resolveAuth({
        setup_required: false,
        logged_in: true,
        has_passkeys: false,
        idle_timeout_seconds: 300,
        expires_at: '2026-12-03T20:05:00Z',
      })
      await Promise.resolve()
    })

    expect(result.current.coverVisible).toBe(true)
  })

  it('ignores stale getAuthState resolution after hook unmounts', async () => {
    setTabToken('unmount-tab-token')
    let rejectAuth!: (reason: unknown) => void
    vi.mocked(api.getAuthState).mockImplementation(
      () =>
        new Promise((_res, rej) => {
          rejectAuth = rej
        })
    )

    const { wrapper } = makeWrapper('/jobs')
    const { unmount } = renderHook(() => useSessionLock({ idleTimeoutSeconds: 300 }), { wrapper })

    await act(async () => {
      Object.defineProperty(document, 'hidden', { configurable: true, value: true })
      document.dispatchEvent(new Event('visibilitychange'))
      Object.defineProperty(document, 'hidden', { configurable: true, value: false })
      document.dispatchEvent(new Event('visibilitychange'))
    })

    unmount()

    await act(async () => {
      rejectAuth(new Error('network down'))
      await Promise.resolve()
    })

    expect(mockNavigate).not.toHaveBeenCalled()
    expect(getTabToken()).toBe('unmount-tab-token')
  })
})
