import type {
  AppSettings,
  BackupJob,
  BackupRun,
  DestinationUsageResponse,
  HealthStatus,
  JobCommand,
  RenameDestinationResult,
  ResticUpdateCheck,
  RestoreInstructions,
  Snapshot,
  UnlockResult,
} from './types'

const BASE = '/api'

async function rawRequest(path: string, options?: RequestInit): Promise<Response> {
  const resp = await fetch(`${BASE}${path}`, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      ...(options?.headers as Record<string, string> | undefined),
    },
  })
  if (!resp.ok) {
    const err = await resp.json().catch(() => ({ detail: resp.statusText }))
    throw Object.assign(new Error(err.detail ?? resp.statusText), {
      status: resp.status,
      data: err,
    })
  }
  return resp
}

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const resp = await rawRequest(path, options)
  return resp.json()
}

async function requestVoid(path: string, options?: RequestInit): Promise<void> {
  await rawRequest(path, options)
}

// ── Jobs ──────────────────────────────────────────────────────────────────────
export const listJobs = () => request<BackupJob[]>('/jobs')
export const getJob = (id: string) => request<BackupJob>(`/jobs/${id}`)
export const createJob = (data: unknown) =>
  request<BackupJob>('/jobs', { method: 'POST', body: JSON.stringify(data) })
export const updateJob = (id: string, data: unknown) =>
  request<BackupJob>(`/jobs/${id}`, { method: 'PUT', body: JSON.stringify(data) })
// DELETE returns 204 with no body, so it can't go through request<T>()'s
// json parse — but non-ok responses (409 = run in progress) must still reject
// with the same { status, data } shape so callers can surface them.
export const deleteJob = (id: string, deleteRepository = false): Promise<void> => {
  const query = deleteRepository ? '?delete_repository=true' : ''
  return requestVoid(`/jobs/${id}${query}`, { method: 'DELETE' })
}
export const triggerRun = (id: string) =>
  request<{ run_id: string }>(`/jobs/${id}/run`, { method: 'POST' })
export const triggerPrune = (id: string) =>
  request<{ run_id: string }>(`/jobs/${id}/prune`, { method: 'POST' })
export const triggerCheck = (
  id: string,
  data: {
    check_mode: string
    check_subset_percent?: number | null
    timeout_hours?: number | null
  }
) =>
  request<{ run_id: string }>(`/jobs/${id}/check`, {
    method: 'POST',
    body: JSON.stringify(data),
  })
export const enableJob = (id: string) =>
  request<{ id: string; enabled: boolean }>(`/jobs/${id}/enable`, { method: 'POST' })
export const disableJob = (id: string) =>
  request<{ id: string; enabled: boolean }>(`/jobs/${id}/disable`, { method: 'POST' })
export const unlockJob = (id: string) =>
  request<UnlockResult>(`/jobs/${id}/unlock`, { method: 'POST' })
export const getJobRuns = (id: string) => request<BackupRun[]>(`/jobs/${id}/runs`)
export const getJobSnapshots = (id: string) => request<Snapshot[]>(`/jobs/${id}/snapshots`)
export const getJobCommands = (id: string) => request<JobCommand[]>(`/jobs/${id}/commands`)
export const getRestoreInstructions = (id: string) =>
  request<RestoreInstructions>(`/jobs/${id}/restore`)

// ── Runs ──────────────────────────────────────────────────────────────────────
export const getRecentRuns = (limit = 10) => request<BackupRun[]>(`/runs/recent?limit=${limit}`)
export const getRun = (id: string) => request<BackupRun>(`/runs/${id}`)
export const cancelRun = (id: string): Promise<void> =>
  requestVoid(`/runs/${id}/cancel`, { method: 'POST' })

// ── Mounts ────────────────────────────────────────────────────────────────────
export const listSourceMounts = () => request<string[]>('/mounts/sources')
export const listDestinationMounts = () => request<string[]>('/mounts/destinations')
// `refresh` re-reads every drive instead of serving the backend's cached
// measurement — what the Backup Destinations page's Refresh button sends, since
// a button that hands back a five-minute-old number reads as broken.
export const getDestinationUsage = (refresh = false) =>
  request<DestinationUsageResponse>(`/mounts/destinations/usage${refresh ? '?refresh=true' : ''}`)
export const renameDestination = (old_label: string, new_label: string) =>
  request<RenameDestinationResult>('/mounts/destinations/rename', {
    method: 'POST',
    body: JSON.stringify({ old_label, new_label }),
  })

// ── Settings ──────────────────────────────────────────────────────────────────
export const getSettings = () => request<AppSettings>('/settings')
export const updateSettings = (data: unknown) =>
  request<AppSettings>('/settings', { method: 'PUT', body: JSON.stringify(data) })
export const testNtfy = () =>
  request<{ ok: boolean; error?: string }>('/settings/test-ntfy', { method: 'POST' })
export const checkResticUpdate = () => request<ResticUpdateCheck>('/settings/restic-update-check')
export const getHealth = () => request<HealthStatus>('/health')
