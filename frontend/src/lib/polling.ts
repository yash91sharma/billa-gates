import type { BackupJob, BackupRun } from './types'

/**
 * Poll at most once a minute while a run is live — anything faster hammers the
 * backend (and its request log) for the whole duration of a multi-hour backup
 * without telling the user anything new.
 */
export const POLL_INTERVAL_MS = 60_000

/** True while the run itself is in progress or its post-run check is still pending. */
export function isRunActive(run: Pick<BackupRun, 'status' | 'check_status'>): boolean {
  return run.status === 'running' || run.check_status === null
}

export function hasActiveRun(
  runs: ReadonlyArray<Pick<BackupRun, 'status' | 'check_status'>>
): boolean {
  return runs.some(isRunActive)
}

export function hasRunningJob(jobs: ReadonlyArray<Pick<BackupJob, 'last_run'>>): boolean {
  return jobs.some((job) => job.last_run?.status === 'running')
}
