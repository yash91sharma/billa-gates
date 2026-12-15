import { clsx, type ClassValue } from 'clsx'
import { twMerge } from 'tailwind-merge'

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

/** Typed error thrown for non-2xx API responses. */
export class ApiError extends Error {
  readonly status: number
  readonly data: unknown

  constructor(message: string, status: number, data: unknown) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.data = data
  }
}

export function isApiError(err: unknown): err is ApiError {
  return err instanceof ApiError
}

/** Extract an HTTP status code from an ApiError or error-like object. */
export function getErrorStatus(err: unknown): number | undefined {
  if (err instanceof ApiError) return err.status
  if (
    typeof err === 'object' &&
    err !== null &&
    'status' in err &&
    typeof (err as { status?: unknown }).status === 'number'
  ) {
    return (err as { status: number }).status
  }
  return undefined
}

export interface ConflictingJob {
  id: string
  name: string
}

export interface ApiErrorDetail {
  message: string | null
  conflictingJob: ConflictingJob | null
}

// FastAPI error payloads usually carry a string detail, but the duplicate-job
// 409 nests an object: { message, conflicting_job_id, conflicting_job_name }.
// Rendering that object directly as a React child crashes the whole app, so
// error handlers funnel through here to get a plain string plus the optional
// conflicting-job reference for JobForm's conflict banner.
export function parseApiError(err: unknown): ApiErrorDetail {
  const detail = (err as { data?: { detail?: unknown } } | null)?.data?.detail
  if (typeof detail === 'string') {
    return { message: detail, conflictingJob: null }
  }
  if (detail && typeof detail === 'object') {
    const d = detail as Record<string, unknown>
    return {
      message: typeof d.message === 'string' ? d.message : null,
      conflictingJob:
        typeof d.conflicting_job_id === 'string' && typeof d.conflicting_job_name === 'string'
          ? { id: d.conflicting_job_id, name: d.conflicting_job_name }
          : null,
    }
  }
  return { message: null, conflictingJob: null }
}

// Always one decimal, so a column of percentages lines up under `tabular-nums`
// and 60% never renders as "60" beside "82.4". Null is a reading that could not
// be taken, which is different from a drive that is 0% full — hence the dash
// rather than "0.0%", matching formatBytes' contract.
export function formatPercent(value: number | null | undefined): string {
  if (value === null || value === undefined) return '—'
  return `${value.toFixed(1)}%`
}

// Drive capacities are the one place in the app that reaches terabytes, and a
// 4 TB disk rendered as "4096 GB" is not how anyone reads a disk. Everything
// below 1 TB is handed to formatBytes so there is still only one definition of
// the KB/MB/GB tiers. formatBytes itself is deliberately left alone: it renders
// per-run snapshot sizes, and changing what those show is a change to a
// different feature.
export function formatCapacity(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined) return '—'
  const TB = 1099511627776
  if (bytes >= TB) {
    const val = bytes / TB
    return `${val % 1 === 0 ? val.toFixed(0) : val.toFixed(1)} TB`
  }
  return formatBytes(bytes)
}

/**
 * A run's duration, rounded down, in at most two units ("1 hr 30 min",
 * "1 min 29 sec"). Rounding to one unit read a 1 h 30 m run as "2 hr".
 */
export function formatDuration(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds))
  const h = Math.floor(total / 3600)
  const m = Math.floor((total % 3600) / 60)
  const s = total % 60
  if (h > 0) return m > 0 ? `${h} hr ${m} min` : `${h} hr`
  if (m > 0) return s > 0 ? `${m} min ${s} sec` : `${m} min`
  return `${s} sec`
}

export function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined) return '—'
  const GB = 1073741824
  const MB = 1048576
  const KB = 1024
  if (bytes >= GB) {
    const val = bytes / GB
    return `${val % 1 === 0 ? val.toFixed(0) : val.toFixed(1)} GB`
  }
  if (bytes >= MB) {
    const val = bytes / MB
    return `${val % 1 === 0 ? val.toFixed(0) : val.toFixed(1)} MB`
  }
  if (bytes >= KB) {
    const val = bytes / KB
    return `${val % 1 === 0 ? val.toFixed(0) : val.toFixed(1)} KB`
  }
  return `${bytes} B`
}

/** Derive a friendly default label for the current browser/OS. */
export function defaultDeviceLabel(userAgent?: string): string {
  const ua = userAgent ?? (typeof navigator !== 'undefined' ? navigator.userAgent : '')
  if (/android/i.test(ua)) return 'Android'
  if (/iphone/i.test(ua)) return 'iPhone'
  if (/ipad/i.test(ua)) return 'iPad'
  if (/macintosh|mac os x/i.test(ua)) return 'macOS'
  if (/windows/i.test(ua)) return 'Windows'
  if (/linux/i.test(ua)) return 'Linux'
  return 'This device'
}

/** Parse a base-10 integer from an optional form field, returning null if blank or invalid. */
export function parseOptionalInt(raw: string): number | null {
  const trimmed = raw.trim()
  if (!trimmed) return null
  const parsed = Number.parseInt(trimmed, 10)
  return Number.isNaN(parsed) ? null : parsed
}
