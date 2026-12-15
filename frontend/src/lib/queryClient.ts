import { QueryClient } from '@tanstack/react-query'
import { isApiError } from './utils'

const MAX_RETRIES = 3

/**
 * Retry only what a retry can fix: network failures and 5xx.
 *
 * A 4xx is the server's considered answer, and retrying it held a "not found"
 * page (a trimmed run, a deleted job, an old alert link) behind a loading
 * skeleton for ~7s. A 503 means the repository is unreachable — usually a
 * detached drive — and every retry re-ran `restic snapshots` against it.
 */
export function shouldRetryQuery(failureCount: number, error: unknown): boolean {
  if (isApiError(error) && (error.status < 500 || error.status === 503)) return false
  return failureCount < MAX_RETRIES
}

/**
 * The restic release check asks GitHub's unauthenticated API (60 calls/hour).
 * The backend does not cache it, so without a long staleTime every window
 * focus on Settings spent one. The manual "check" button calls refetch(),
 * which ignores staleTime.
 */
export const RESTIC_UPDATE_STALE_MS = 60 * 60 * 1000

export function createQueryClient(): QueryClient {
  return new QueryClient({ defaultOptions: { queries: { retry: shouldRetryQuery } } })
}
