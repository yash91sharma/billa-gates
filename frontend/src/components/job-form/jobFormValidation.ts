import type { CompressionMode, JobCreatePayload } from '../../lib/types'
import { parseOptionalInt } from '../../lib/utils'
import type { ScheduleValue } from '../ScheduleInput'

// Mirrors the backend whitelist (app/api/schemas/base.py::validate_label).
// The job name is a path component, not free text: it names the repository
// directory at /destinations/<destination>/<name>. '/' would nest deeper and
// '.' / '..' would point at the destination root itself — the backend rejects
// all of these with a 422.
export const PATH_COMPONENT_RE = /^[\p{L}\p{N}_][\p{L}\p{N}_ .-]*$/u

// Limits restic itself imposes (verified against restic 0.19.1). Offering a
// value it rejects turns every future run into a failure — and a rejected
// --keep-within fails `restic forget` while the run still reports success, so
// retention silently stops applying. Mirrors app/api/schemas/jobs.py.
export const PACK_SIZE_MIN_MIB = 4
export const PACK_SIZE_MAX_MIB = 128

// `--keep-within*`: one or more <integer><unit> pairs, units y/m/d/h,
// lowercase. Weeks are not a unit and a bare number is rejected outright.
export const KEEP_WITHIN_RE = /^(?:\d+[ymdh])+$/

// Not a restic limit: the run timeout drives the runner's deadline, and the
// ceiling matches the global default in Settings.
export const TIMEOUT_HOURS_MIN = 1
export const TIMEOUT_HOURS_MAX = 168

// Split a textarea of "one item per line" into a string array, or null when empty.
// Blank lines are dropped so a stray newline doesn't become a "" pattern.
export function parseLines(text: string): string[] | null {
  const items = text
    .split('\n')
    .map((s) => s.trim())
    .filter(Boolean)
  return items.length === 0 ? null : items
}

// Split a comma-separated input into a string array, or null when empty.
export function parseCsv(text: string): string[] | null {
  const items = text
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean)
  return items.length === 0 ? null : items
}

export interface JobFormValues {
  name: string
  sourceLabel: string
  destinationLabel: string
  password: string
  enabled: boolean
  schedule: ScheduleValue
  keepLast: string
  keepHourly: string
  keepDaily: string
  keepWeekly: string
  keepMonthly: string
  keepYearly: string
  keepWithin: string
  keepWithinHourly: string
  keepWithinDaily: string
  keepWithinWeekly: string
  keepWithinMonthly: string
  keepWithinYearly: string
  excludePatterns: string
  excludeIfPresent: string
  excludeCaches: boolean
  oneFileSystem: boolean
  noScan: boolean
  tagsText: string
  compression: string
  packSizeText: string
  readConcurrencyText: string
  timeoutHoursText: string
}

export type JobValidationResult =
  { ok: true; payload: JobCreatePayload } | { ok: false; error: string }

export function validateAndBuildJobPayload(v: JobFormValues): JobValidationResult {
  // Presence is enforced natively via `required`; this guards the separate
  // property that the name is a usable single path component.
  if (v.name && !PATH_COMPONENT_RE.test(v.name)) {
    return {
      ok: false,
      error:
        'name must not contain "/", "." or ".." — it names the repository folder on the ' +
        'destination drive (letters, digits, underscores, spaces, dots, and hyphens)',
    }
  }

  // restic parses every --keep-within* value itself and rejects anything
  // else. A bad value here does not fail the backup — it fails `restic
  // forget` afterwards, so the run still says "success" while retention
  // silently stops applying. Catch it before the job is saved.
  const badDuration = (
    [
      ['Keep Within', v.keepWithin],
      ['Keep Within Hourly', v.keepWithinHourly],
      ['Keep Within Daily', v.keepWithinDaily],
      ['Keep Within Weekly', v.keepWithinWeekly],
      ['Keep Within Monthly', v.keepWithinMonthly],
      ['Keep Within Yearly', v.keepWithinYearly],
    ] as const
  ).find(([, value]) => value && !KEEP_WITHIN_RE.test(value))

  if (badDuration) {
    return {
      ok: false,
      error:
        `${badDuration[0]}: "${badDuration[1]}" is not a duration restic accepts. ` +
        'Use one or more <number><unit> pairs with the units y, m, d, or h — ' +
        'for example 30d, 48h, or 2y5m7d3h. There is no unit for weeks (use 56d ' +
        'for 8 weeks), and bare numbers, spaces and decimals are rejected.',
    }
  }

  const packSizeValue = parseOptionalInt(v.packSizeText)
  if (
    packSizeValue !== null &&
    (packSizeValue < PACK_SIZE_MIN_MIB || packSizeValue > PACK_SIZE_MAX_MIB)
  ) {
    return {
      ok: false,
      error:
        `Pack size must be between ${PACK_SIZE_MIN_MIB} and ${PACK_SIZE_MAX_MIB} MiB — ` +
        'restic refuses anything outside that range and the backup would fail.',
    }
  }

  const timeoutValue = parseOptionalInt(v.timeoutHoursText)
  if (
    timeoutValue !== null &&
    (timeoutValue < TIMEOUT_HOURS_MIN || timeoutValue > TIMEOUT_HOURS_MAX)
  ) {
    return {
      ok: false,
      error: `Timeout must be between ${TIMEOUT_HOURS_MIN} and ${TIMEOUT_HOURS_MAX} hours.`,
    }
  }

  const readConcurrencyValue = parseOptionalInt(v.readConcurrencyText)
  if (readConcurrencyValue !== null && readConcurrencyValue < 1) {
    return {
      ok: false,
      error: 'Read concurrency must be 1 or more (leave blank for restic’s default).',
    }
  }

  return {
    ok: true,
    payload: {
      name: v.name,
      source_label: v.sourceLabel,
      destination_label: v.destinationLabel,
      restic_password: v.password || undefined,
      enabled: v.enabled,
      schedule_type: v.schedule.type,
      schedule_value: v.schedule.value,
      retain_keep_last: parseOptionalInt(v.keepLast),
      retain_keep_hourly: parseOptionalInt(v.keepHourly),
      retain_keep_daily: parseOptionalInt(v.keepDaily),
      retain_keep_weekly: parseOptionalInt(v.keepWeekly),
      retain_keep_monthly: parseOptionalInt(v.keepMonthly),
      retain_keep_yearly: parseOptionalInt(v.keepYearly),
      retain_keep_within: v.keepWithin || null,
      retain_keep_within_hourly: v.keepWithinHourly || null,
      retain_keep_within_daily: v.keepWithinDaily || null,
      retain_keep_within_weekly: v.keepWithinWeekly || null,
      retain_keep_within_monthly: v.keepWithinMonthly || null,
      retain_keep_within_yearly: v.keepWithinYearly || null,
      exclude_patterns: parseLines(v.excludePatterns),
      exclude_if_present: parseLines(v.excludeIfPresent),
      exclude_caches: v.excludeCaches,
      one_file_system: v.oneFileSystem,
      no_scan: v.noScan,
      tags: parseCsv(v.tagsText),
      compression: (v.compression || null) as CompressionMode | null,
      pack_size: packSizeValue,
      read_concurrency: readConcurrencyValue,
      timeout_hours: timeoutValue,
    },
  }
}
