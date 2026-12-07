import { describe, expect, it } from 'vitest'
import { POLL_INTERVAL_MS, hasActiveRun, hasRunningJob, isRunActive } from './polling'
import type { BackupJob, BackupRun } from './types'

describe('polling helpers', () => {
  it('uses a 60-second poll interval', () => {
    expect(POLL_INTERVAL_MS).toBe(60_000)
  })

  it('treats running runs or runs with null check_status as active', () => {
    expect(isRunActive({ status: 'running', check_status: null } as BackupRun)).toBe(true)
    expect(isRunActive({ status: 'success', check_status: null } as BackupRun)).toBe(true)
    expect(isRunActive({ status: 'failed', check_status: null } as BackupRun)).toBe(true)
    expect(isRunActive({ status: 'success', check_status: 'passed' } as BackupRun)).toBe(false)
    expect(isRunActive({ status: 'canceled', check_status: 'skipped' } as BackupRun)).toBe(false)
  })

  it('checks collections of runs and jobs', () => {
    expect(hasActiveRun([])).toBe(false)
    expect(hasActiveRun([{ status: 'success', check_status: 'passed' } as BackupRun])).toBe(false)
    expect(hasActiveRun([{ status: 'success', check_status: null } as BackupRun])).toBe(true)

    expect(hasRunningJob([])).toBe(false)
    expect(hasRunningJob([{ last_run: null } as BackupJob])).toBe(false)
    expect(hasRunningJob([{ last_run: { status: 'success' } } as BackupJob])).toBe(false)
    expect(hasRunningJob([{ last_run: { status: 'running' } } as BackupJob])).toBe(true)
  })
})
