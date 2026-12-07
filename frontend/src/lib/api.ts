import type {
  AppSettings,
  AuthenticationCredentialIn,
  AuthSessionOut,
  AuthState,
  BackupJob,
  BackupRun,
  CheckMode,
  DestinationUsageResponse,
  HealthStatus,
  JobCommand,
  JobCreatePayload,
  JobUpdatePayload,
  KeepaliveOut,
  PasskeyItem,
  PasskeyLoginOptions,
  PasskeyRegisterOptions,
  PasskeyState,
  PushState,
  PushSubscriptionItem,
  RegistrationCredentialIn,
  RenameDestinationResult,
  ResticUpdateCheck,
  RestoreInstructions,
  SettingsUpdatePayload,
  SetupBeginOut,
  Snapshot,
  UnlockResult,
} from './types'
import { getTabToken, notifyUnauthorized } from './auth'
import { ApiError, getErrorStatus, isApiError } from './utils'

export { ApiError, getErrorStatus, isApiError }

const BASE = '/api'

const AUTH_NO_REDIRECT_PREFIXES = ['/auth/login', '/auth/setup/', '/auth/passkey/']

function extractErrorMessage(body: unknown, fallback: string): string {
  if (body && typeof body === 'object' && 'detail' in body) {
    const detail = (body as { detail?: unknown }).detail
    if (typeof detail === 'string') return detail
    if (
      detail &&
      typeof detail === 'object' &&
      'message' in detail &&
      typeof (detail as { message?: unknown }).message === 'string'
    ) {
      return (detail as { message: string }).message
    }
  }
  return fallback
}

function shouldTriggerUnauthorized(path: string): boolean {
  return !AUTH_NO_REDIRECT_PREFIXES.some((prefix) => path.startsWith(prefix))
}

async function rawRequest(path: string, options?: RequestInit): Promise<Response> {
  const token = getTabToken()
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(options?.headers as Record<string, string> | undefined),
  }
  if (token) {
    headers['Authorization'] = `Bearer ${token}`
  }
  const resp = await fetch(`${BASE}${path}`, {
    ...options,
    headers,
  })
  if (!resp.ok) {
    if (resp.status === 401 && shouldTriggerUnauthorized(path)) {
      notifyUnauthorized()
    }
    const err = await resp.json().catch(() => ({ detail: resp.statusText }))
    throw new ApiError(extractErrorMessage(err, resp.statusText), resp.status, err)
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
export const createJob = (data: JobCreatePayload) =>
  request<BackupJob>('/jobs', { method: 'POST', body: JSON.stringify(data) })
export const updateJob = (id: string, data: JobUpdatePayload) =>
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
    check_mode: CheckMode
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
export const updateSettings = (data: SettingsUpdatePayload) =>
  request<AppSettings>('/settings', { method: 'PUT', body: JSON.stringify(data) })
export const checkResticUpdate = () => request<ResticUpdateCheck>('/settings/restic-update-check')
export const getHealth = () => request<HealthStatus>('/health')

// ── Web Push ──────────────────────────────────────────────────────────────────
export const getPushState = () => request<PushState>('/push')
export const addPushSubscription = (payload: {
  endpoint: string
  keys: { p256dh: string; auth: string }
  label: string
}) =>
  request<PushSubscriptionItem>('/push/subscriptions', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
export const deletePushSubscription = (id: number): Promise<void> =>
  requestVoid(`/push/subscriptions/${id}`, { method: 'DELETE' })
export const sendTestPush = (): Promise<void> => requestVoid('/push/test', { method: 'POST' })

// ── Auth ──────────────────────────────────────────────────────────────────────
export const getAuthState = () => request<AuthState>('/auth/state')
export const setupBegin = (token: string) =>
  request<SetupBeginOut>('/auth/setup/begin', {
    method: 'POST',
    body: JSON.stringify({ token }),
  })
export const setupFinish = (token: string, password: string, totp_code: string) =>
  request<AuthSessionOut>('/auth/setup/finish', {
    method: 'POST',
    body: JSON.stringify({ token, password, totp_code }),
  })
export const login = (password: string, totp_code: string) =>
  request<AuthSessionOut>('/auth/login', {
    method: 'POST',
    body: JSON.stringify({ password, totp_code }),
  })
export const keepalive = () => request<KeepaliveOut>('/auth/keepalive', { method: 'POST' })
export const logout = (all = false): Promise<void> =>
  requestVoid(`/auth/logout${all ? '?all=true' : ''}`, { method: 'POST' })

// ── Passkeys (WebAuthn / FIDO2) ──────────────────────────────────────────────
export const getPasskeys = () => request<PasskeyState>('/passkeys')
export const passkeyRegisterBegin = () =>
  request<PasskeyRegisterOptions>('/passkeys/begin', { method: 'POST' })
export const passkeyRegisterFinish = (label: string, credential: RegistrationCredentialIn) =>
  request<PasskeyItem>('/passkeys/finish', {
    method: 'POST',
    body: JSON.stringify({ label, credential }),
  })
export const deletePasskey = (id: number): Promise<void> =>
  requestVoid(`/passkeys/${id}`, { method: 'DELETE' })
export const passkeyLoginBegin = () =>
  request<PasskeyLoginOptions>('/auth/passkey/begin', { method: 'POST' })
export const passkeyLoginFinish = (credential: AuthenticationCredentialIn) =>
  request<AuthSessionOut>('/auth/passkey/finish', {
    method: 'POST',
    body: JSON.stringify(credential),
  })
