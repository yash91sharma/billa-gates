import { QueryClient } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  applyAuthSession,
  clearTabToken,
  getTabToken,
  notifyUnauthorized,
  safeReturnPath,
  setTabToken,
  setUnauthorizedHandler,
} from './auth'

afterEach(() => {
  clearTabToken()
  setUnauthorizedHandler(null)
})

describe('tab token store', () => {
  it('stores, returns, and clears the RAM-only tab token', () => {
    expect(getTabToken()).toBeNull()
    setTabToken('tok-123')
    expect(getTabToken()).toBe('tok-123')
    clearTabToken()
    expect(getTabToken()).toBeNull()
  })

  it('invokes and clears the unauthorized handler', () => {
    const handler = vi.fn()
    notifyUnauthorized() // no-op when unset
    setUnauthorizedHandler(handler)
    notifyUnauthorized()
    expect(handler).toHaveBeenCalledTimes(1)
    setUnauthorizedHandler(null)
    notifyUnauthorized()
    expect(handler).toHaveBeenCalledTimes(1)
  })
})

describe('safeReturnPath', () => {
  it.each([
    ['/', '/'],
    ['/jobs', '/jobs'],
    ['/jobs/job-1?tab=runs', '/jobs/job-1?tab=runs'],
    ['/settings', '/settings'],
  ])('keeps safe internal path %s', (input, expected) => {
    expect(safeReturnPath(input)).toBe(expected)
  })

  it.each([
    [null],
    [undefined],
    [123],
    [''],
    ['https://evil.com'],
    ['//evil.com'],
    ['/\\evil.com'],
    ['/jobs/1 bad'],
    ['/login'],
    ['/login?next=/jobs'],
    ['/setup'],
    ['/setup?token=abc'],
  ])('rejects unsafe or auth path %s and falls back to /', (input) => {
    expect(safeReturnPath(input)).toBe('/')
  })
})

describe('applyAuthSession', () => {
  it('stores tab_token and seeds the authState query cache', () => {
    const qc = new QueryClient()
    applyAuthSession(qc, {
      setup_required: false,
      logged_in: true,
      has_passkeys: true,
      idle_timeout_seconds: 300,
      expires_at: '2026-12-03T20:00:00Z',
      tab_token: 'ram-tok-xyz',
    })

    expect(getTabToken()).toBe('ram-tok-xyz')
    expect(qc.getQueryData(['authState'])).toEqual({
      setup_required: false,
      logged_in: true,
      has_passkeys: true,
      idle_timeout_seconds: 300,
      expires_at: '2026-12-03T20:00:00Z',
    })
  })
})
