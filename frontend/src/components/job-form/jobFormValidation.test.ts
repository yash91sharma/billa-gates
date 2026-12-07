import { describe, expect, it } from 'vitest'
import {
  parseCsv,
  parseLines,
  validateAndBuildJobPayload,
  type JobFormValues,
} from './jobFormValidation'

function makeValues(overrides: Partial<JobFormValues> = {}): JobFormValues {
  return {
    name: 'Documents Daily',
    sourceLabel: 'documents',
    destinationLabel: 'main',
    password: 'secret-passphrase',
    enabled: true,
    schedule: { type: 'interval', value: '6h' },
    keepLast: '',
    keepHourly: '',
    keepDaily: '',
    keepWeekly: '',
    keepMonthly: '',
    keepYearly: '',
    keepWithin: '',
    keepWithinHourly: '',
    keepWithinDaily: '',
    keepWithinWeekly: '',
    keepWithinMonthly: '',
    keepWithinYearly: '',
    excludePatterns: '',
    excludeIfPresent: '',
    excludeCaches: false,
    oneFileSystem: false,
    noScan: false,
    tagsText: '',
    compression: '',
    packSizeText: '',
    readConcurrencyText: '',
    timeoutHoursText: '',
    ...overrides,
  }
}

describe('parseLines and parseCsv', () => {
  it('trims items, drops blank entries, and returns null when empty', () => {
    expect(parseLines('')).toBeNull()
    expect(parseLines('  \n\n  ')).toBeNull()
    expect(parseLines(' *.tmp \n\n node_modules/ \n')).toEqual(['*.tmp', 'node_modules/'])

    expect(parseCsv('')).toBeNull()
    expect(parseCsv(' , , ')).toBeNull()
    expect(parseCsv(' daily, important , ')).toEqual(['daily', 'important'])
  })
})

describe('validateAndBuildJobPayload', () => {
  it('builds a clean typed payload for valid inputs', () => {
    const res = validateAndBuildJobPayload(
      makeValues({
        keepLast: '08',
        keepWithinWeekly: '56d',
        excludePatterns: '*.tmp\n.DS_Store',
        tagsText: 'daily, critical',
        compression: 'better',
        packSizeText: '64',
        readConcurrencyText: '2',
        timeoutHoursText: '12',
      })
    )
    expect(res.ok).toBe(true)
    if (!res.ok) return
    expect(res.payload).toEqual({
      name: 'Documents Daily',
      source_label: 'documents',
      destination_label: 'main',
      restic_password: 'secret-passphrase',
      enabled: true,
      schedule_type: 'interval',
      schedule_value: '6h',
      retain_keep_last: 8,
      retain_keep_hourly: null,
      retain_keep_daily: null,
      retain_keep_weekly: null,
      retain_keep_monthly: null,
      retain_keep_yearly: null,
      retain_keep_within: null,
      retain_keep_within_hourly: null,
      retain_keep_within_daily: null,
      retain_keep_within_weekly: '56d',
      retain_keep_within_monthly: null,
      retain_keep_within_yearly: null,
      exclude_patterns: ['*.tmp', '.DS_Store'],
      exclude_if_present: null,
      exclude_caches: false,
      one_file_system: false,
      no_scan: false,
      tags: ['daily', 'critical'],
      compression: 'better',
      pack_size: 64,
      read_concurrency: 2,
      timeout_hours: 12,
    })
  })

  it('rejects unsafe path component job names', () => {
    for (const bad of ['../etc', 'a/b', '.hidden']) {
      const res = validateAndBuildJobPayload(makeValues({ name: bad }))
      expect(res.ok).toBe(false)
      if (!res.ok) expect(res.error).toMatch(/must not contain/i)
    }
  })

  it('rejects invalid restic keep-within durations', () => {
    const res = validateAndBuildJobPayload(makeValues({ keepWithinWeekly: '8w' }))
    expect(res.ok).toBe(false)
    if (!res.ok) expect(res.error).toMatch(/Keep Within Weekly.*not a duration restic accepts/i)
  })

  it('validates pack size, timeout, and read concurrency bounds', () => {
    expect(validateAndBuildJobPayload(makeValues({ packSizeText: '3' })).ok).toBe(false)
    expect(validateAndBuildJobPayload(makeValues({ packSizeText: '256' })).ok).toBe(false)
    expect(validateAndBuildJobPayload(makeValues({ timeoutHoursText: '0' })).ok).toBe(false)
    expect(validateAndBuildJobPayload(makeValues({ timeoutHoursText: '200' })).ok).toBe(false)
    expect(validateAndBuildJobPayload(makeValues({ readConcurrencyText: '0' })).ok).toBe(false)
  })

  it('omits restic_password when blank', () => {
    const res = validateAndBuildJobPayload(makeValues({ password: '' }))
    expect(res.ok).toBe(true)
    if (res.ok) expect(res.payload.restic_password).toBeUndefined()
  })
})
