/**
 * Screenshot tests for top-level pages in their default populated state.
 *
 * Each test renders a page through the real router + query provider, mocks
 * the API responses (same pattern as the unit tests), waits for the data
 * to land, then takes a screenshot to ../../screenshots/pages/.
 */
import { waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { page } from 'vitest/browser'
import { capture } from './capture'
import { Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, test, vi } from 'vitest'

import Layout from '../components/Layout'
import * as api from '../lib/api'
import type {
  AppSettings,
  BackupJob,
  BackupRun,
  DestinationUsage,
  DestinationUsageResponse,
  HealthStatus,
  JobCommand,
  RestoreInstructions,
  Snapshot,
} from '../lib/types'
import Dashboard from '../pages/Dashboard'
import Destinations from '../pages/Destinations'
import JobDetail from '../pages/JobDetail'
import Jobs from '../pages/Jobs'
import LoginPage from '../pages/LoginPage'
import RunDetail from '../pages/RunDetail'
import Settings from '../pages/Settings'
import SetupPage from '../pages/SetupPage'
import { renderWithProviders } from '../test/utils'

vi.mock('../lib/api')

const OUT = '../../screenshots/pages'

// ── Fixtures ─────────────────────────────────────────────────────────────────

const FIXED_NOW = new Date('2026-06-01T12:00:00Z')

const job: BackupJob = {
  id: 'job-1',
  name: 'Documents Backup',
  source_label: 'documents',
  destination_label: 'main',
  restic_password: null,
  schedule_type: 'interval',
  schedule_value: '6h',
  enabled: true,
  retain_keep_last: 7,
  retain_keep_hourly: null,
  retain_keep_daily: 30,
  retain_keep_weekly: 12,
  retain_keep_monthly: 12,
  retain_keep_yearly: null,
  retain_keep_within: null,
  retain_keep_within_hourly: null,
  retain_keep_within_daily: null,
  retain_keep_within_weekly: null,
  retain_keep_within_monthly: null,
  retain_keep_within_yearly: null,
  exclude_patterns: ['*.tmp', 'node_modules/'],
  exclude_caches: true,
  exclude_if_present: null,
  one_file_system: false,
  no_scan: false,
  tags: null,
  compression: 'auto',
  pack_size: null,
  read_concurrency: null,
  timeout_hours: null,
  check_enabled: true,
  check_mode: 'structural',
  check_subset_percent: null,
  check_timeout_hours: null,
  created_at: '2026-05-01T10:00:00Z',
  updated_at: '2026-05-15T10:00:00Z',
  repository_path: '/destinations/main/Documents Backup',
  next_run_time: '2026-06-02T14:02:00Z',
  last_run: {
    id: 'run-1',
    kind: 'backup',
    status: 'success',
    check_status: 'passed',
    started_at: '2026-05-19T12:00:00Z',
    finished_at: '2026-05-19T12:02:00Z',
    duration_seconds: 120,
    triggered_by: 'scheduler',
  },
}

const run: BackupRun = {
  id: 'run-1',
  job_id: 'job-1',
  job_name: 'Documents Backup',
  kind: 'backup',
  status: 'success',
  reason: null,
  started_at: '2026-05-19T12:00:00Z',
  finished_at: '2026-05-19T12:02:00Z',
  duration_seconds: 120,
  snapshot_id: 'a'.repeat(64),
  files_new: 10,
  files_changed: 5,
  files_unmodified: 1000,
  dirs_new: 2,
  dirs_changed: 1,
  dirs_unmodified: 50,
  data_added_bytes: 50 * 1024 * 1024,
  data_added_packed_bytes: 45 * 1024 * 1024,
  total_bytes_processed: 500 * 1024 * 1024,
  backup_output: 'backup complete: 1 snapshot saved',
  error_output: null,
  prune_status: 'passed',
  prune_error_output: null,
  check_status: 'passed',
  check_error_output: null,
  triggered_by: 'scheduler',
}

const snapshot: Snapshot = {
  snapshot_id: 'a'.repeat(64),
  snapshot_time: '2026-05-19T12:01:30Z',
  hostname: 'home-server',
  paths: ['/sources/documents'],
  tags: ['scheduled'],
  size_bytes: 1_073_741_824,
}

// The restic command preview, exactly as GET /api/jobs/{id}/commands returns
// it — the page renders the server's strings verbatim.
const resticEnv = {
  RESTIC_REPOSITORY: '/destinations/main/Documents Backup',
  RESTIC_PASSWORD: "<this job's repository password>",
  RESTIC_CACHE_DIR: '/app/data/restic-cache',
}

// GET /api/jobs/{id}/restore for "Documents Backup" (documents → main), on an
// install without a /restore mount, which is the README's default.
const restoreInstructions: RestoreInstructions = {
  repository_folder: 'Documents Backup',
  repository_contents: ['config', 'data/', 'index/', 'keys/', 'locks/', 'snapshots/'],
  drive_marker: '.billa_gates_check',
  destination_label: 'main',
  destination_path: '/destinations/main',
  repository_path: '/destinations/main/Documents Backup',
  snapshot_path: '/sources/documents',
  drive_placeholder: '/path/to/backup-drive',
  target_placeholder: '/path/to/empty-folder',
  compose_mapping: '/path/to/backup-drive:/destinations/main',
  restore_root: '/restore',
  restore_root_mounted: false,
  linux_commands: [
    "sudo restic -r '/path/to/backup-drive/Documents Backup' snapshots",
    "sudo restic -r '/path/to/backup-drive/Documents Backup' restore latest:/sources/documents --target '/path/to/empty-folder' --sparse",
  ],
  desktop_commands: [
    "restic -r '/path/to/backup-drive/Documents Backup' snapshots",
    "restic -r '/path/to/backup-drive/Documents Backup' restore latest:/sources/documents --target '/path/to/empty-folder' --sparse",
  ],
  container_commands: [],
}

const jobCommands: JobCommand[] = [
  {
    step: 'verify_repository',
    title: 'Verify the repository',
    description:
      'Reads the repository config to prove the destination is reachable and the stored password opens it.',
    group: 'backup_run',
    runs: true,
    condition: null,
    env: resticEnv,
    argv: ['restic', 'cat', 'config'],
    command: 'restic cat config',
  },
  {
    step: 'unlock',
    title: 'Clear stale locks',
    description: 'Removes lock files left behind by a run that was killed mid-write.',
    group: 'backup_run',
    runs: true,
    condition: 'Runs on every backup because “Auto unlock” is on in Settings.',
    env: resticEnv,
    argv: ['restic', 'unlock'],
    command: 'restic unlock',
  },
  {
    step: 'backup',
    title: 'Back up the source',
    description:
      'The backup itself: reads /sources/documents and writes a new snapshot to the repository.',
    group: 'backup_run',
    runs: true,
    condition:
      '<id-of-latest-snapshot> is resolved by the previous command; on the first backup --parent is left off.',
    env: resticEnv,
    argv: [],
    command:
      "restic backup --host billa-gates --parent '<id-of-latest-snapshot>' --exclude '*.tmp' --exclude-caches --compression auto --json /sources/documents",
  },
  {
    step: 'retention',
    title: 'Apply the retention policy',
    description: 'Applies the retention policy by dropping snapshot references.',
    group: 'backup_run',
    runs: true,
    condition: 'Runs after a successful backup only.',
    env: resticEnv,
    argv: [],
    command: "restic forget --group-by '' --keep-last 10 --keep-daily 7 --keep-monthly 12",
  },
  {
    step: 'prune',
    title: 'Prune Old Files',
    description:
      'Deletes the data behind forgotten snapshots. This is the only thing that frees space on the destination drive.',
    group: 'on_demand',
    runs: true,
    condition: 'Runs when you click “Prune Old Files”. Never scheduled.',
    env: resticEnv,
    argv: [],
    command: 'restic prune --json',
  },
  {
    step: 'check_structural',
    title: 'Integrity Check — structural',
    description: "Verifies that the repository's metadata is complete and consistent.",
    group: 'on_demand',
    runs: true,
    condition:
      "Runs when you click “Integrity Check” and leave the mode on Structural (the dialog's default).",
    env: resticEnv,
    argv: [],
    command: 'restic check',
  },
  {
    step: 'check_subset',
    title: 'Integrity Check — subset',
    description: 'Structural verification plus a re-read of a percentage of the pack data.',
    group: 'on_demand',
    runs: true,
    condition:
      'Runs when you pick Subset in the Integrity Check dialog; <percent> is the percentage you enter there.',
    env: resticEnv,
    argv: [],
    command: 'restic check --read-data-subset=<percent>%',
  },
  {
    step: 'check_full',
    title: 'Integrity Check — full',
    description: 'Structural verification plus a re-read of every pack file in the repository.',
    group: 'on_demand',
    runs: true,
    condition: 'Runs when you pick Full in the Integrity Check dialog.',
    env: resticEnv,
    argv: [],
    command: 'restic check --read-data',
  },
  {
    step: 'unlock_manual',
    title: 'Unlock',
    description: "Removes stale restic locks from this job's repository.",
    group: 'on_demand',
    runs: true,
    condition: 'Runs when you click “Unlock”.',
    env: resticEnv,
    argv: [],
    command: 'restic unlock',
  },
]

const settings: AppSettings = {
  id: 1,
  notify_on_start: false,
  notify_on_success: true,
  notify_on_failure: true,
  notify_on_warning: true,
  keep_last_runs: 100,
  auto_unlock: true,
  notify_on_verification: false,
  restic_version: '0.17.3',
  default_job_timeout_hours: 24,
  metadata_timeout_seconds: 600,
}

const health: HealthStatus = {
  scheduler_running: true,
  restic_version: '0.17.3',
  db_ok: true,
}

const job2: BackupJob = {
  ...job,
  id: 'job-2',
  name: 'Photos & Media Backup',
  source_label: 'photos',
  destination_label: 'archive',
  next_run_time: '2026-06-01T14:30:00Z',
}

const job3: BackupJob = {
  ...job,
  id: 'job-3',
  name: 'System Configuration',
  source_label: 'etc',
  destination_label: 'main',
  next_run_time: '2026-06-03T14:10:00Z',
}

// ── Mock setup ───────────────────────────────────────────────────────────────

const TB = 1024 ** 4
const GB = 1024 ** 3

const destination = (overrides: Partial<DestinationUsage> = {}): DestinationUsage => ({
  label: 'main',
  path: '/destinations/main',
  available: true,
  unavailable_reason: null,
  total_bytes: 4 * TB,
  used_bytes: 1.8 * TB,
  free_bytes: 2.1 * TB,
  reserved_bytes: 0.1 * TB,
  percent_used: 45,
  filesystem_id: '8:1',
  is_separate_mount: true,
  shares_filesystem_with: [],
  sentinel_present: true,
  job_count: 2,
  job_names: ['Documents Backup', 'Photos Backup'],
  measured_at: '2026-06-01T11:58:00Z',
  ...overrides,
})

const destinationUsage: DestinationUsageResponse = {
  measured_at: '2026-06-01T11:58:00Z',
  destinations: [
    destination(),
    destination({
      label: 'offsite',
      path: '/destinations/offsite',
      total_bytes: 4 * TB,
      used_bytes: 3.64 * TB,
      free_bytes: 0.36 * TB,
      percent_used: 91,
      filesystem_id: '8:2',
      job_count: 1,
      job_names: ['Archive Backup'],
    }),
    destination({
      label: 'scratch',
      path: '/destinations/scratch',
      total_bytes: 500 * GB,
      used_bytes: 12 * GB,
      free_bytes: 488 * GB,
      percent_used: 2,
      filesystem_id: '8:1',
      shares_filesystem_with: ['main'],
      is_separate_mount: false,
      sentinel_present: false,
      job_count: 0,
      job_names: [],
    }),
  ],
}

beforeEach(() => {
  vi.useFakeTimers({ now: FIXED_NOW, shouldAdvanceTime: true })
  vi.mocked(api.listJobs).mockResolvedValue([job, job2, job3])
  vi.mocked(api.getJob).mockResolvedValue(job)
  vi.mocked(api.getJobRuns).mockResolvedValue([run])
  vi.mocked(api.getJobSnapshots).mockResolvedValue([snapshot])
  vi.mocked(api.getJobCommands).mockResolvedValue(jobCommands)
  vi.mocked(api.getRestoreInstructions).mockResolvedValue(restoreInstructions)
  vi.mocked(api.getRecentRuns).mockResolvedValue([run])
  vi.mocked(api.getRun).mockResolvedValue(run)
  vi.mocked(api.getHealth).mockResolvedValue(health)
  vi.mocked(api.getSettings).mockResolvedValue(settings)
  vi.mocked(api.getAuthState).mockResolvedValue({
    setup_required: false,
    logged_in: true,
    has_passkeys: true,
    idle_timeout_seconds: 300,
    expires_at: '2026-06-01T12:05:00Z',
  })
  vi.mocked(api.getPasskeys).mockResolvedValue({
    rp_id: 'backup.example.com',
    user_id: 'YWRtaW4',
    passkeys: [
      {
        id: 1,
        credential_id: 'cred-macbook-touch-id',
        label: 'MacBook Touch ID',
        rp_id: 'backup.example.com',
        backed_up: true,
        created_at: '2026-05-10T09:00:00Z',
        last_used_at: '2026-06-01T11:45:00Z',
      },
    ],
  })
  vi.mocked(api.getPushState).mockResolvedValue({
    vapid_public_key:
      'BEl62iUYgUivxIkv69yViEuiBIa-Ib9-SkvMeAtA3LFgDzkrxZJjSgSnfckjBJuBkr3qBUYIHBQFLXYp5Nksh8U',
    subscriptions: [
      {
        id: 1,
        endpoint_hash: 'a1b2c3d4e5f6',
        label: 'iPhone Safari',
        created_at: '2026-05-12T18:30:00Z',
      },
    ],
  })
  vi.mocked(api.checkResticUpdate).mockResolvedValue({
    current: '0.17.3',
    latest: '0.17.3',
    update_available: false,
  })
  vi.mocked(api.listSourceMounts).mockResolvedValue(['documents', 'photos'])
  vi.mocked(api.listDestinationMounts).mockResolvedValue(['main', 'archive'])
  vi.mocked(api.getDestinationUsage).mockResolvedValue(destinationUsage)
})

let cleanup: (() => void) | undefined

// Pages render inside the Layout shell, which hides the sidebar below the md
// breakpoint (768px). Force a desktop-sized viewport so the screenshots
// include the sidebar — that's the canonical view users will see.
beforeEach(async () => {
  await page.viewport(1280, 900)
})

afterEach(() => {
  vi.useRealTimers()
  cleanup?.()
  cleanup = undefined
})

// ── Page screenshots ─────────────────────────────────────────────────────────

/**
 * Render a page through the same Layout shell users see in the real app,
 * so screenshots include the sidebar instead of the bare page tree.
 */
function renderPage(path: string, element: React.ReactNode) {
  return renderWithProviders(
    <Routes>
      <Route element={<Layout />}>
        <Route path={path} element={element} />
      </Route>
    </Routes>,
    { route: path === '/jobs/:id' ? '/jobs/job-1' : path === '/runs/:id' ? '/runs/run-1' : path }
  )
}

test('Dashboard - populated', async () => {
  const result = renderPage('/', <Dashboard />)
  cleanup = result.unmount
  await waitFor(() => {
    if (!result.container.textContent?.includes('Documents Backup')) {
      throw new Error('dashboard not ready')
    }
  })
  await capture(`${OUT}/Dashboard.png`)
})

test('Jobs - populated', async () => {
  const result = renderPage('/jobs', <Jobs />)
  cleanup = result.unmount
  await waitFor(() => {
    if (!result.container.textContent?.includes('Documents Backup')) {
      throw new Error('jobs not ready')
    }
  })
  await capture(`${OUT}/Jobs.png`)
})

test('Jobs - create form open', async () => {
  // Open the create form, then screenshot so the populated source/destination
  // dropdowns are visible.
  const result = renderPage('/jobs', <Jobs />)
  cleanup = result.unmount
  const user = userEvent.setup()
  // The button label varies ("Create Job" / "New Job"); find it by visible text.
  await waitFor(() => {
    if (
      !Array.from(result.container.querySelectorAll('button')).some((b) =>
        /create.*job|new.*job/i.test(b.textContent ?? '')
      )
    ) {
      throw new Error('create-job button not found')
    }
  })
  const target = Array.from(result.container.querySelectorAll('button')).find((b) =>
    /create.*job|new.*job/i.test(b.textContent ?? '')
  )!
  await user.click(target)
  await waitFor(() => {
    const src = result.container.querySelector('#source-label') as HTMLSelectElement | null
    if (!src || src.options.length < 2) {
      throw new Error('source dropdown not populated yet')
    }
  })
  await capture(`${OUT}/Jobs--create-form.png`)
})

test('Jobs - create in flight', async () => {
  // POST /api/jobs runs `restic init` on the destination drive before it
  // answers, so this state is on screen for seconds on every create. Held
  // pending here to capture what the user actually sees while waiting:
  // the modal, the dimmed/blurred page behind it, and the message.
  vi.mocked(api.createJob).mockReturnValue(new Promise<BackupJob>(() => {}))
  const result = renderPage('/jobs', <Jobs />)
  cleanup = result.unmount
  const user = userEvent.setup()
  await waitFor(() => {
    if (!result.container.querySelector('#job-name')) {
      const open = Array.from(result.container.querySelectorAll('button')).find((b) =>
        /create.*job|new.*job/i.test(b.textContent ?? '')
      )
      if (!open) throw new Error('create-job button not found')
      open.click()
      throw new Error('form not open yet')
    }
  })
  await user.type(result.container.querySelector('#job-name') as HTMLInputElement, 'Photos Daily')

  const form = result.container.querySelector('form') as HTMLFormElement
  const submit = form.querySelector('button[type="submit"]') as HTMLButtonElement
  await user.click(submit)

  await waitFor(() => {
    if (!document.querySelector('[role="dialog"]')) throw new Error('working dialog not shown yet')
  })
  // Let the overlay fade and the modal zoom in finish, or the shot catches a
  // half-transparent dialog over an unblurred page.
  await new Promise((r) => setTimeout(r, 300))
  await capture(`${OUT}/Jobs--create-in-flight.png`)
})

test('JobDetail - populated', async () => {
  const result = renderPage('/jobs/:id', <JobDetail />)
  cleanup = result.unmount
  await waitFor(() => {
    if (!result.container.textContent?.includes('Documents Backup')) {
      throw new Error('job detail not ready')
    }
  })
  await capture(`${OUT}/JobDetail.png`)
})

test('JobDetail - commands tab', async () => {
  // Taller than the shared 900px viewport: the tab lists the backup pipeline
  // *and* the button-triggered commands, and a clipped shot would hide the
  // separation that is the point of the layout.
  await page.viewport(1280, 1900)
  const result = renderPage('/jobs/:id', <JobDetail />)
  cleanup = result.unmount
  await waitFor(() => {
    if (!result.container.textContent?.includes('Documents Backup')) {
      throw new Error('job detail not ready')
    }
  })
  const commandsTab = Array.from(result.container.querySelectorAll('[role="tab"]')).find(
    (t) => t.textContent?.trim() === 'Commands'
  ) as HTMLElement
  await userEvent.click(commandsTab)
  await waitFor(() => {
    if (!result.container.textContent?.includes('restic cat config')) {
      throw new Error('commands not ready')
    }
  })
  await capture(`${OUT}/JobDetail-commands.png`)
})

test('JobDetail - unlock result', async () => {
  // The block that reports what Unlock removed. jsdom cannot see any of this
  // (the unit suite runs with css: false), and it is the only place in the app
  // that has to distinguish "removed these" from "these survived" at a glance.
  vi.mocked(api.unlockJob).mockResolvedValue({
    removed: [
      {
        id: '1948602f9cc1a3e669696588096cef22af9b23345301ab408148046d91bf3894',
        short_id: '1948602f',
        created_at: '2026-06-01T11:52:00Z',
        age_seconds: 480,
        hostname: 'a2826ce112f1',
        username: 'root',
        pid: 1,
        exclusive: true,
      },
    ],
    remaining: [],
    output: 'successfully removed 1 locks',
  })
  const result = renderPage('/jobs/:id', <JobDetail />)
  cleanup = result.unmount
  await waitFor(() => {
    if (!result.container.textContent?.includes('Documents Backup')) {
      throw new Error('job detail not ready')
    }
  })
  const unlock = Array.from(result.container.querySelectorAll('button')).find(
    (b) => b.textContent?.trim() === 'Unlock'
  ) as HTMLElement
  await userEvent.click(unlock)
  await waitFor(() => {
    if (!result.container.textContent?.includes('Removed 1 lock')) {
      throw new Error('unlock result not ready')
    }
  })
  await capture(`${OUT}/JobDetail--unlock-result.png`)
})

test('RunDetail - success', async () => {
  const result = renderPage('/runs/:id', <RunDetail />)
  cleanup = result.unmount
  await waitFor(() => {
    if (!result.container.textContent?.includes('Documents Backup')) {
      throw new Error('run detail not ready')
    }
  })
  await capture(`${OUT}/RunDetail.png`)
})

// ── Cancel-feature scenarios ─────────────────────────────────────────────────
//
// The default-state fixtures above all use a successful/terminal run, so the
// Stop button (visible only while a run is `running`) never appears. These
// scenarios re-mock the API with an in-flight run to capture the cancel UI on
// the three pages where it lives, plus the canceled terminal state.

const runningRun: BackupRun = {
  ...run,
  id: 'run-running',
  status: 'running',
  finished_at: null,
  duration_seconds: null,
  snapshot_id: null,
  files_new: null,
  files_changed: null,
  files_unmodified: null,
  dirs_new: null,
  dirs_changed: null,
  dirs_unmodified: null,
  data_added_bytes: null,
  data_added_packed_bytes: null,
  total_bytes_processed: null,
  backup_output: null,
  prune_status: null,
  check_status: null,
  triggered_by: 'manual',
}

const canceledRun: BackupRun = {
  ...run,
  id: 'run-canceled',
  status: 'canceled',
  reason: 'user_canceled',
  snapshot_id: null,
  files_new: null,
  files_changed: null,
  files_unmodified: null,
  data_added_bytes: null,
  backup_output: null,
  error_output: 'Canceled by user.',
  prune_status: 'skipped',
  check_status: 'skipped',
  triggered_by: 'manual',
  duration_seconds: 42,
}

test('Dashboard - running run with Stop button', async () => {
  vi.mocked(api.getRecentRuns).mockResolvedValue([runningRun, run])
  vi.mocked(api.getRun).mockResolvedValue(runningRun)

  const result = renderPage('/', <Dashboard />)
  cleanup = result.unmount
  await waitFor(() => {
    const hasStop = Array.from(result.container.querySelectorAll('button')).some(
      (b) => b.textContent?.trim() === 'Stop'
    )
    if (!hasStop) throw new Error('Stop button not rendered yet')
  })
  await capture(`${OUT}/Dashboard--running.png`)
})

// The live-run row highlight (tint + pulsing accent bar) is invisible to the
// jsdom suite, which runs with css: false — this is where it gets reviewed.
// One running job beside two idle ones is the comparison that matters: the
// highlight has to be obvious without making the other rows look broken.
test('Jobs - running job row highlighted', async () => {
  vi.mocked(api.listJobs).mockResolvedValue([
    {
      ...job,
      last_run: {
        id: runningRun.id,
        kind: 'backup',
        status: 'running',
        check_status: null,
        started_at: runningRun.started_at,
        finished_at: null,
        duration_seconds: null,
        triggered_by: 'manual',
      },
    },
    job2,
    job3,
  ])

  const result = renderPage('/jobs', <Jobs />)
  cleanup = result.unmount
  await waitFor(() => {
    if (!result.container.querySelector('tr[data-active="true"]')) {
      throw new Error('running row not rendered yet')
    }
  })
  await capture(`${OUT}/Jobs--running.png`)
})

test('JobDetail - running run with Stop button', async () => {
  vi.mocked(api.getJobRuns).mockResolvedValue([runningRun])

  const result = renderPage('/jobs/:id', <JobDetail />)
  cleanup = result.unmount
  await waitFor(() => {
    const hasStop = Array.from(result.container.querySelectorAll('button')).some(
      (b) => b.textContent?.trim() === 'Stop'
    )
    if (!hasStop) throw new Error('Stop button not rendered yet')
  })
  await capture(`${OUT}/JobDetail--running.png`)
})

// Real-browser coverage for the header action tooltips: jsdom has no layout,
// so placement, width and pointer-out dismissal can only be seen here.
test('JobDetail - action tooltip on hover', async () => {
  const user = userEvent.setup()
  const result = renderPage('/jobs/:id', <JobDetail />)
  cleanup = result.unmount
  await waitFor(() => {
    if (!result.container.textContent?.includes('Documents Backup')) {
      throw new Error('job detail not ready')
    }
  })

  const prune = Array.from(result.container.querySelectorAll('button')).find((b) =>
    /prune/i.test(b.textContent ?? '')
  )!
  await user.hover(prune)
  await waitFor(() => {
    if (!document.querySelector('[role="tooltip"]')) throw new Error('tooltip not open yet')
  })
  // Let the fade/zoom-in finish, or the shot catches a half-opaque bubble.
  await new Promise((resolve) => setTimeout(resolve, 300))
  await capture(`${OUT}/JobDetail--action-tooltip.png`)

  // Moving away must close it — the behaviour the jsdom suite cannot assert.
  await user.unhover(prune)
  await user.hover(result.container.querySelector('h1')!)
  await waitFor(() => {
    if (document.querySelector('[role="tooltip"]')) throw new Error('tooltip still open')
  })
})

test('RunDetail - running with Stop button', async () => {
  vi.mocked(api.getRun).mockResolvedValue(runningRun)

  const result = renderPage('/runs/:id', <RunDetail />)
  cleanup = result.unmount
  await waitFor(() => {
    const hasStop = Array.from(result.container.querySelectorAll('button')).some(
      (b) => b.textContent?.trim() === 'Stop'
    )
    if (!hasStop) throw new Error('Stop button not rendered yet')
  })
  await capture(`${OUT}/RunDetail--running.png`)
})

test('RunDetail - canceled run', async () => {
  vi.mocked(api.getRun).mockResolvedValue(canceledRun)

  const result = renderPage('/runs/:id', <RunDetail />)
  cleanup = result.unmount
  await waitFor(() => {
    if (!result.container.textContent?.includes('canceled')) {
      throw new Error('canceled badge not rendered yet')
    }
  })
  await capture(`${OUT}/RunDetail--canceled.png`)
})

test('RunDetail - prune with stats', async () => {
  vi.mocked(api.getRun).mockResolvedValue({
    ...run,
    id: 'run-prune-1',
    kind: 'prune',
    status: 'success',
    triggered_by: 'manual',
    duration_seconds: 185,
    snapshot_id: null,
    files_new: null,
    files_changed: null,
    files_unmodified: null,
    dirs_new: null,
    dirs_changed: null,
    dirs_unmodified: null,
    data_added_bytes: null,
    data_added_packed_bytes: null,
    total_bytes_processed: null,
    backup_output: null,
    error_output: null,
    prune_status: 'passed',
    prune_error_output: null,
    prune_bytes_freed: 572 * 1024 * 1024,
    prune_bytes_repacked: 128 * 1024 * 1024,
    prune_bytes_remaining: 42 * 1024 * 1024 * 1024,
    prune_bytes_remaining_unused: 18 * 1024 * 1024,
    prune_packs_removed: 36,
    prune_packs_repacked: 4,
    check_status: 'skipped',
  })

  const result = renderPage('/runs/:id', <RunDetail />)
  cleanup = result.unmount
  await waitFor(() => {
    if (!result.container.textContent?.includes('Prune results')) {
      throw new Error('Prune results card not rendered yet')
    }
  })
  await capture(`${OUT}/RunDetail--prune.png`)
})

test('Settings - populated', async () => {
  await page.viewport(1280, 1650)
  const result = renderPage('/settings', <Settings />)
  cleanup = result.unmount
  await waitFor(
    () => {
      const text = result.container.textContent ?? ''
      if (!text.includes('Send test notification') || !text.includes('MacBook Touch ID')) {
        throw new Error('settings not ready')
      }
    },
    { timeout: 2000 }
  )
  await capture(`${OUT}/Settings.png`)
})

test('LoginPage - with passkey button', async () => {
  vi.mocked(api.getAuthState).mockResolvedValue({
    setup_required: false,
    logged_in: false,
    has_passkeys: true,
    idle_timeout_seconds: 300,
    expires_at: null,
  })
  const result = renderWithProviders(
    <Routes>
      <Route path="/login" element={<LoginPage />} />
    </Routes>,
    { route: '/login' }
  )
  cleanup = result.unmount
  await waitFor(() => {
    if (!result.container.textContent?.includes('Sign in')) {
      throw new Error('login page not ready')
    }
  })
  await capture(`${OUT}/LoginPage.png`)
})

test('SetupPage - token step', async () => {
  vi.mocked(api.getAuthState).mockResolvedValue({
    setup_required: true,
    logged_in: false,
    has_passkeys: false,
    idle_timeout_seconds: 300,
    expires_at: null,
  })
  const result = renderWithProviders(
    <Routes>
      <Route path="/setup" element={<SetupPage />} />
    </Routes>,
    { route: '/setup' }
  )
  cleanup = result.unmount
  await waitFor(() => {
    if (!result.container.textContent?.includes('First-time setup')) {
      throw new Error('setup page not ready')
    }
  })
  await capture(`${OUT}/SetupPage.png`)
})

test('Destinations - populated', async () => {
  const result = renderPage('/destinations', <Destinations />)
  cleanup = result.unmount
  await waitFor(() => {
    if (!result.container.textContent?.includes('offsite')) {
      throw new Error('destinations not ready')
    }
  })
  await capture(`${OUT}/Destinations.png`)
})

test('Destinations - caveats expanded', async () => {
  const result = renderPage('/destinations', <Destinations />)
  cleanup = result.unmount
  await waitFor(() => {
    if (!result.container.textContent?.includes('offsite')) {
      throw new Error('destinations not ready')
    }
  })
  const trigger = result.container.querySelector('[data-slot="collapsible-trigger"]') as HTMLElement
  await userEvent.click(trigger)
  await waitFor(() => {
    if (!result.container.textContent?.includes('must not be added')) {
      throw new Error('caveats not expanded')
    }
  })
  await capture(`${OUT}/Destinations--caveats.png`)
})

test('Destinations - a drive that did not answer', async () => {
  vi.mocked(api.getDestinationUsage).mockResolvedValue({
    measured_at: '2026-06-01T11:58:00Z',
    destinations: [
      destinationUsage.destinations[0],
      destination({
        label: 'nas',
        path: '/destinations/nas',
        available: false,
        unavailable_reason:
          '/destinations/nas did not respond within 10.0s — the mount may be detached or hung',
        total_bytes: null,
        used_bytes: null,
        free_bytes: null,
        reserved_bytes: null,
        percent_used: null,
        filesystem_id: null,
        is_separate_mount: null,
        sentinel_present: null,
        job_count: 1,
        job_names: ['Offsite Backup'],
      }),
    ],
  })
  const result = renderPage('/destinations', <Destinations />)
  cleanup = result.unmount
  await waitFor(() => {
    if (!result.container.textContent?.includes('did not respond')) {
      throw new Error('destinations not ready')
    }
  })
  await capture(`${OUT}/Destinations--unavailable.png`)
})
