export type ScheduleType = 'cron' | 'interval'
export type RunKind = 'backup' | 'prune' | 'check'
export type RunStatus = 'running' | 'success' | 'warning' | 'failed' | 'skipped' | 'canceled'
export type RunReason = 'overlapping_run' | 'container_restart' | 'user_canceled'
export type TriggeredBy = 'scheduler' | 'manual'
export type PruneStatus = 'passed' | 'failed' | 'skipped'
export type CheckStatus = 'passed' | 'failed' | 'skipped'
export type CheckMode = 'structural' | 'subset' | 'full'
// `fastest` and `better` require restic >= 0.19.0 (see Dockerfile RESTIC_VERSION).
export type CompressionMode = 'auto' | 'max' | 'off' | 'fastest' | 'better'

export interface RunSummary {
  id: string
  kind: RunKind
  status: RunStatus
  check_status: CheckStatus | null
  started_at: string
  finished_at: string | null
  duration_seconds: number | null
  triggered_by: TriggeredBy
}

export interface BackupJob {
  id: string
  name: string
  source_label: string
  destination_label: string
  restic_password: null
  schedule_type: ScheduleType
  schedule_value: string
  enabled: boolean
  retain_keep_last: number | null
  retain_keep_hourly: number | null
  retain_keep_daily: number | null
  retain_keep_weekly: number | null
  retain_keep_monthly: number | null
  retain_keep_yearly: number | null
  retain_keep_within: string | null
  retain_keep_within_hourly: string | null
  retain_keep_within_daily: string | null
  retain_keep_within_weekly: string | null
  retain_keep_within_monthly: string | null
  retain_keep_within_yearly: string | null
  exclude_patterns: string[] | null
  exclude_caches: boolean
  exclude_if_present: string[] | null
  one_file_system: boolean
  no_scan: boolean
  tags: string[] | null
  compression: CompressionMode | null
  pack_size: number | null
  read_concurrency: number | null
  timeout_hours: number | null
  check_enabled: boolean
  check_mode: CheckMode | null
  check_subset_percent: number | null
  check_timeout_hours: number | null
  created_at: string
  updated_at: string
  /** From the backend's build_repo_path — never rebuild it here. */
  repository_path: string
  next_run_time: string | null
  last_run: RunSummary | null
}

export interface JobCreatePayload {
  name: string
  source_label: string
  destination_label: string
  restic_password?: string
  enabled?: boolean
  schedule_type?: ScheduleType
  schedule_value?: string
  retain_keep_last?: number | null
  retain_keep_hourly?: number | null
  retain_keep_daily?: number | null
  retain_keep_weekly?: number | null
  retain_keep_monthly?: number | null
  retain_keep_yearly?: number | null
  retain_keep_within?: string | null
  retain_keep_within_hourly?: string | null
  retain_keep_within_daily?: string | null
  retain_keep_within_weekly?: string | null
  retain_keep_within_monthly?: string | null
  retain_keep_within_yearly?: string | null
  exclude_patterns?: string[] | null
  exclude_caches?: boolean
  exclude_if_present?: string[] | null
  one_file_system?: boolean
  no_scan?: boolean
  tags?: string[] | null
  compression?: CompressionMode | null
  pack_size?: number | null
  read_concurrency?: number | null
  timeout_hours?: number | null
}

export type JobUpdatePayload = Partial<JobCreatePayload>

export interface BackupRun {
  id: string
  job_id: string
  kind: RunKind
  status: RunStatus
  reason: RunReason | null
  started_at: string
  finished_at: string | null
  duration_seconds: number | null
  snapshot_id: string | null
  files_new: number | null
  files_changed: number | null
  files_unmodified: number | null
  dirs_new: number | null
  dirs_changed: number | null
  dirs_unmodified: number | null
  data_added_bytes: number | null
  data_added_packed_bytes: number | null
  total_bytes_processed: number | null
  backup_output: string | null
  error_output: string | null
  prune_status: PruneStatus | null
  prune_error_output: string | null
  prune_bytes_freed?: number | null
  prune_bytes_repacked?: number | null
  prune_bytes_remaining?: number | null
  prune_bytes_remaining_unused?: number | null
  prune_packs_removed?: number | null
  prune_packs_repacked?: number | null
  check_status: CheckStatus | null
  check_error_output: string | null
  triggered_by: TriggeredBy
  job_name?: string
}

/** One restic command a backup run of a job issues.
 *
 * Rendered server-side (app/services/job_commands.py) from the same builders
 * the runner execs — never re-assembled in the browser, or the page would
 * become a second source of truth and drift from what actually runs.
 * `command` is null when the job's configuration turns the step off entirely
 * (no retention policy, for instance); `condition` says when a step applies.
 */
export interface JobCommand {
  step: string
  title: string
  description: string
  /** `backup_run` — issued by a backup run itself, scheduled or manual.
   *  `on_demand` — issued only when the operator clicks Prune, Integrity
   *  Check or Unlock. The page must keep the two visibly apart: nothing in
   *  the second group ever happens on a schedule. */
  group: 'backup_run' | 'on_demand'
  runs: boolean
  condition: string | null
  env: Record<string, string>
  argv: string[]
  command: string | null
}

/** How to restore a job's backups by hand (`GET /api/jobs/{id}/restore`). The
 *  app never restores; the operator runs these. Every command is shell-quoted
 *  by the backend and must be rendered verbatim, never re-assembled here: the
 *  card used to build them itself and printed an unquoted repository path. */
export interface RestoreInstructions {
  /** The folder at the top level of the drive that is this job's repository. */
  repository_folder: string
  /** What restic keeps inside it: how to tell it is the right folder. */
  repository_contents: string[]
  /** The marker file at the top level of the drive. */
  drive_marker: string
  destination_label: string
  /** Paths as the app's container sees them. */
  destination_path: string
  repository_path: string
  /** The path inside every snapshot (`latest:<snapshot_path>`). */
  snapshot_path: string
  drive_placeholder: string
  target_placeholder: string
  /** `<drive_placeholder>:<destination_path>`, as in docker-compose.yml. */
  compose_mapping: string
  restore_root: string
  restore_root_mounted: boolean
  /** The NAS itself or any Linux computer, with `sudo`. */
  linux_commands: string[]
  /** macOS and Windows: the same commands without `sudo`. */
  desktop_commands: string[]
  /** Inside the app's container; empty unless `restore_root` is mounted. */
  container_commands: string[]
}

export interface Snapshot {
  snapshot_id: string
  snapshot_time: string
  hostname: string
  paths: string[]
  tags: string[] | null
  size_bytes: number | null
}

/** One restic lock. Everything but the id is optional: this describes locks
 *  that have just been deleted, and a lock restic could not describe was still
 *  removed — naming it by id beats dropping it from the report. */
export interface LockInfo {
  id: string
  short_id: string
  created_at: string | null
  age_seconds: number | null
  hostname: string | null
  username: string | null
  pid: number | null
  exclusive: boolean | null
}

/** What Unlock actually did.
 *
 * `removed` and `remaining` come from the server listing the repository's
 * locks on both sides of the unlock, never from restic's exit code — `restic
 * unlock` exits 0 whether it deleted every lock or none of them. Render both:
 * a `removed` of length 0 with a non-empty `remaining` is the case that used
 * to be reported as success while every backup kept failing.
 */
export interface UnlockResult {
  removed: LockInfo[]
  remaining: LockInfo[]
  output: string
}

export interface AppSettings {
  id: number
  notify_on_start: boolean
  notify_on_success: boolean
  notify_on_failure: boolean
  notify_on_warning: boolean
  notify_on_verification: boolean
  restic_version: string | null
  default_job_timeout_hours: number
  keep_last_runs: number
  auto_unlock: boolean
  metadata_timeout_seconds: number
}

export type SettingsUpdatePayload = Partial<Omit<AppSettings, 'id' | 'restic_version'>>

export interface PushSubscriptionItem {
  id: number
  endpoint_hash: string
  label: string
  created_at: string
}

export interface PushState {
  vapid_public_key: string
  subscriptions: PushSubscriptionItem[]
}

export interface HealthStatus {
  scheduler_running: boolean
  restic_version: string | null
  db_ok: boolean
}

export interface ResticUpdateCheck {
  current: string | null
  latest: string | null
  update_available: boolean | null
}

export interface RenameDestinationResult {
  affected_jobs: Array<{ id: string; name: string }>
}

/**
 * Capacity of one backup destination, as measured by the backend.
 *
 * `used_bytes + free_bytes` deliberately does NOT equal `total_bytes`: the gap
 * is `reserved_bytes` (root-reserved blocks, ~5% on ext4). `free_bytes` is what
 * a backup may actually write and is the number a "nearly full" warning keys on
 * — a drive can report 95% used with zero bytes free. Every figure is nullable
 * because a detached, unreadable or hung drive comes back with `available:
 * false` and a reason instead of invented zeros.
 */
export interface DestinationUsage {
  label: string
  path: string
  available: boolean
  unavailable_reason: string | null
  total_bytes: number | null
  used_bytes: number | null
  free_bytes: number | null
  reserved_bytes: number | null
  percent_used: number | null
  /** Opaque device id; equal on two labels that are folders on one drive. */
  filesystem_id: string | null
  is_separate_mount: boolean | null
  shares_filesystem_with: string[]
  sentinel_present: boolean | null
  job_count: number
  job_names: string[]
  measured_at: string
}

export interface DestinationUsageResponse {
  /** The oldest row's timestamp — never fresher than the stalest figure shown. */
  measured_at: string
  destinations: DestinationUsage[]
}

export interface AuthState {
  setup_required: boolean
  logged_in: boolean
  has_passkeys: boolean
  idle_timeout_seconds: number
  expires_at: string | null
}

export interface AuthSessionOut extends AuthState {
  tab_token: string
}

export interface KeepaliveOut {
  expires_at: string
  idle_timeout_seconds: number
}

export interface PasskeyDescriptor {
  id: string
  type: 'public-key'
  transports?: string[]
}

export interface PasskeyRegisterOptions {
  rp: { id: string; name: string }
  user: { id: string; name: string; displayName: string }
  challenge: string
  pubKeyCredParams: Array<{ type: 'public-key'; alg: number }>
  timeout: number
  excludeCredentials: PasskeyDescriptor[]
  authenticatorSelection: {
    residentKey: 'discouraged' | 'preferred' | 'required'
    requireResidentKey: boolean
    userVerification: 'discouraged' | 'preferred' | 'required'
  }
  attestation: string
}

export interface PasskeyLoginOptions {
  challenge: string
  timeout: number
  rpId: string
  allowCredentials: PasskeyDescriptor[]
  userVerification: 'discouraged' | 'preferred' | 'required'
}

export interface RegistrationCredentialIn {
  id: string
  rawId: string
  type: 'public-key'
  authenticatorAttachment?: string | null
  response: {
    clientDataJSON: string
    attestationObject: string
    transports?: string[] | null
  }
}

export interface AuthenticationCredentialIn {
  id: string
  rawId: string
  type: 'public-key'
  authenticatorAttachment?: string | null
  response: {
    clientDataJSON: string
    authenticatorData: string
    signature: string
    userHandle?: string | null
  }
}

export interface PasskeyItem {
  id: number
  credential_id: string
  label: string
  rp_id: string
  backed_up: boolean
  created_at: string
  last_used_at: string | null
}

export interface PasskeyState {
  rp_id: string | null
  user_id: string
  passkeys: PasskeyItem[]
}

export interface SetupBeginOut {
  totp_secret: string
  otpauth_uri: string
  qr_svg: string
}
