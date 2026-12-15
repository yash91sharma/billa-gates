import { describe, expect, it } from 'vitest'
import { createQueryClient, RESTIC_UPDATE_STALE_MS, shouldRetryQuery } from './queryClient'
import { ApiError } from './utils'

const apiError = (status: number) => new ApiError('x', status, {})

describe('shouldRetryQuery', () => {
  it.each([400, 401, 403, 404, 409, 422])('never retries a %i: the answer will not change', (s) => {
    expect(shouldRetryQuery(0, apiError(s))).toBe(false)
  })

  it('never retries a 503: it means a detached drive, and each retry re-runs restic', () => {
    expect(shouldRetryQuery(0, apiError(503))).toBe(false)
  })

  it('retries other server errors and network failures up to three times', () => {
    expect(shouldRetryQuery(0, apiError(500))).toBe(true)
    expect(shouldRetryQuery(2, new TypeError('Failed to fetch'))).toBe(true)
    expect(shouldRetryQuery(3, new TypeError('Failed to fetch'))).toBe(false)
  })

  it('is the default retry policy of the app client', () => {
    const qc = createQueryClient()
    expect(qc.getDefaultOptions().queries?.retry).toBe(shouldRetryQuery)
  })

  it('treats a restic release check as fresh for an hour', () => {
    expect(RESTIC_UPDATE_STALE_MS).toBe(60 * 60 * 1000)
  })
})
