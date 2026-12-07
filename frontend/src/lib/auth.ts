/**
 * RAM-only per-tab auth token store and global 401 handler.
 *
 * The tab token is intentionally never persisted to localStorage or
 * sessionStorage so a cold PWA launch, new tab, or reload starts locked.
 */
import type { QueryClient } from '@tanstack/react-query'
import { queryKeys } from './queryKeys'
import type { AuthSessionOut, AuthState } from './types'

let tabToken: string | null = null
let unauthorizedHandler: (() => void) | null = null

export function getTabToken(): string | null {
  return tabToken
}

export function setTabToken(token: string): void {
  tabToken = token
}

export function clearTabToken(): void {
  tabToken = null
}

export function setUnauthorizedHandler(handler: (() => void) | null): void {
  unauthorizedHandler = handler
}

export function notifyUnauthorized(): void {
  unauthorizedHandler?.()
}

/** Validate a saved return path so login redirects stay on this origin. */
export function safeReturnPath(raw: unknown): string {
  if (typeof raw !== 'string') return '/'
  if (!raw.startsWith('/') || raw.startsWith('//') || raw.includes('\\') || /\s/.test(raw)) {
    return '/'
  }
  const pathname = raw.split(/[?#]/, 1)[0]
  if (pathname === '/login' || pathname === '/setup') return '/'
  return raw
}

/** Persist a fresh login/setup session in RAM and seed the authState cache. */
export function applyAuthSession(queryClient: QueryClient, result: AuthSessionOut): void {
  setTabToken(result.tab_token)
  const state: AuthState = {
    setup_required: false,
    logged_in: true,
    has_passkeys: result.has_passkeys,
    idle_timeout_seconds: result.idle_timeout_seconds,
    expires_at: result.expires_at,
  }
  queryClient.setQueryData(queryKeys.authState, state)
}
