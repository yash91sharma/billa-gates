/**
 * RAM-only per-tab auth token store and global 401 handler.
 *
 * The tab token is intentionally never persisted to localStorage or
 * sessionStorage so a cold PWA launch, new tab, or reload starts locked.
 */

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
  if (raw === '/login' || raw === '/setup') return '/'
  return raw
}
