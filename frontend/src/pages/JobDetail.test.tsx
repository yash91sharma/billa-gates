import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import * as api from '../lib/api'
import type { BackupJob, BackupRun, JobCommand, RestoreInstructions, Snapshot } from '../lib/types'
import { renderWithProviders } from '../test/utils'
import JobDetail from './JobDetail'

vi.mock('../lib/api')

const makeJob = (overrides: Partial<BackupJob> = {}): BackupJob => ({
  id: 'job-1',
  name: 'My Documents',
  source_label: 'documents',
  destination_label: 'main',
  restic_password: null,
  schedule_type: 'interval',
  schedule_value: '6h',
  enabled: true,
  retain_keep_last: null,
  retain_keep_hourly: null,
  retain_keep_daily: null,
  retain_keep_weekly: null,
  retain_keep_monthly: null,
  retain_keep_yearly: null,
  retain_keep_within: null,
  retain_keep_within_hourly: null,
  retain_keep_within_daily: null,
  retain_keep_within_weekly: null,
  retain_keep_within_monthly: null,
  retain_keep_within_yearly: null,
  exclude_patterns: null,
  exclude_caches: false,
  exclude_if_present: null,
  one_file_system: false,
  no_scan: false,
  tags: null,
  compression: null,
  pack_size: null,
  read_concurrency: null,
  timeout_hours: null,
  check_enabled: false,
  check_mode: null,
  check_subset_percent: null,
  check_timeout_hours: null,
  created_at: '2024-01-01T00:00:00Z',
  updated_at: '2024-01-01T00:00:00Z',
  repository_path: '/destinations/main/My Documents',
  next_run_time: '2024-01-15T16:00:00Z',
  last_run: null,
  ...overrides,
})

const makeRun = (overrides: Partial<BackupRun> = {}): BackupRun => ({
  id: 'run-1',
  job_id: 'job-1',
  job_name: 'My Documents',
  kind: 'backup',
  status: 'success',
  reason: null,
  started_at: '2024-01-15T10:00:00Z',
  finished_at: '2024-01-15T10:02:00Z',
  duration_seconds: 120,
  snapshot_id: null,
  files_new: 10,
  files_changed: 5,
  files_unmodified: 1000,
  dirs_new: 2,
  dirs_changed: 1,
  dirs_unmodified: 50,
  data_added_bytes: 1024000,
  data_added_packed_bytes: 900000,
  total_bytes_processed: 50000000,
  backup_output: null,
  error_output: null,
  prune_status: 'passed',
  prune_error_output: null,
  check_status: 'passed',
  check_error_output: null,
  triggered_by: 'scheduler',
  ...overrides,
})

const makeSnapshot = (overrides: Partial<Snapshot> = {}): Snapshot => ({
  snapshot_id: 'abcdef1234567890abcdef1234567890abcdef1234567890abcdef1234567890',
  snapshot_time: '2024-01-15T10:30:00Z',
  hostname: 'myhost',
  paths: ['/sources/documents'],
  tags: null,
  size_bytes: 1073741824,
  ...overrides,
})

// Shaped exactly like GET /api/jobs/{id}/restore for this job. The commands are
// the backend's, already shell-quoted: the page must print them verbatim.
const makeRestoreInstructions = (): RestoreInstructions => ({
  repository_folder: 'My Documents',
  repository_contents: ['config', 'data/', 'index/', 'keys/', 'locks/', 'snapshots/'],
  drive_marker: '.billa_gates_check',
  destination_label: 'main',
  destination_path: '/destinations/main',
  repository_path: '/destinations/main/My Documents',
  snapshot_path: '/sources/documents',
  drive_placeholder: '/path/to/backup-drive',
  target_placeholder: '/path/to/empty-folder',
  compose_mapping: '/path/to/backup-drive:/destinations/main',
  restore_root: '/restore',
  restore_root_mounted: false,
  linux_commands: [
    "sudo restic -r '/path/to/backup-drive/My Documents' snapshots",
    "sudo restic -r '/path/to/backup-drive/My Documents' restore latest:/sources/documents --target '/path/to/empty-folder' --sparse",
  ],
  desktop_commands: [
    "restic -r '/path/to/backup-drive/My Documents' snapshots",
    "restic -r '/path/to/backup-drive/My Documents' restore latest:/sources/documents --target '/path/to/empty-folder' --sparse",
  ],
  container_commands: [],
})

// Shaped exactly like GET /api/jobs/{id}/commands: the backend renders these
// from the same builders the runner execs, so the page's only job is to show
// them verbatim.
const RESTIC_ENV = {
  RESTIC_REPOSITORY: '/destinations/main/My Documents',
  RESTIC_PASSWORD: "<this job's repository password>",
  RESTIC_CACHE_DIR: '/app/data/restic-cache',
}

const makeCommands = (overrides: Partial<JobCommand>[] = []): JobCommand[] => {
  const base: JobCommand[] = [
    {
      step: 'verify_repository',
      title: 'Verify the repository',
      description: 'Reads the repository config to prove the destination is reachable.',
      group: 'backup_run',
      runs: true,
      condition: null,
      env: RESTIC_ENV,
      argv: ['restic', 'cat', 'config'],
      command: 'restic cat config',
    },
    {
      step: 'backup',
      title: 'Back up the source',
      description: 'The backup itself.',
      group: 'backup_run',
      runs: true,
      condition: '<id-of-latest-snapshot> is resolved by the previous command.',
      env: RESTIC_ENV,
      argv: ['restic', 'backup', '--host', 'billa-gates', '--json', '/sources/documents'],
      command: 'restic backup --host billa-gates --json /sources/documents',
    },
    {
      step: 'retention',
      title: 'Apply the retention policy',
      description: 'Applies the retention policy by dropping snapshot references.',
      group: 'backup_run',
      runs: false,
      condition: 'Not run: this job has no retention policy configured.',
      env: {},
      argv: [],
      command: null,
    },
    {
      step: 'prune',
      title: 'Prune Old Files',
      description: 'Deletes the data behind forgotten snapshots.',
      group: 'on_demand',
      runs: true,
      condition: 'Runs when you click “Prune Old Files”. Never scheduled.',
      env: RESTIC_ENV,
      argv: ['restic', 'prune'],
      command: 'restic prune',
    },
    {
      step: 'check_full',
      title: 'Integrity Check — full',
      description: 'Structural verification plus a re-read of every pack file.',
      group: 'on_demand',
      runs: true,
      condition: 'Runs when you pick Full in the Integrity Check dialog.',
      env: RESTIC_ENV,
      argv: ['restic', 'check', '--read-data'],
      command: 'restic check --read-data',
    },
  ]
  return overrides.length ? base.map((c, i) => ({ ...c, ...(overrides[i] ?? {}) })) : base
}

beforeEach(() => {
  vi.mocked(api.getJob).mockResolvedValue(makeJob())
  vi.mocked(api.getJobCommands).mockResolvedValue(makeCommands())
  vi.mocked(api.getRestoreInstructions).mockResolvedValue(makeRestoreInstructions())
  vi.mocked(api.getJobRuns).mockResolvedValue([])
  vi.mocked(api.getJobSnapshots).mockResolvedValue([])
  vi.mocked(api.unlockJob).mockResolvedValue({ removed: [], remaining: [], output: '' })
  vi.mocked(api.triggerRun).mockResolvedValue({ run_id: 'run-new' })
  vi.mocked(api.triggerPrune).mockResolvedValue({ run_id: 'prune-new' })
  vi.mocked(api.listSourceMounts).mockResolvedValue(['documents', 'photos'])
  vi.mocked(api.listDestinationMounts).mockResolvedValue(['main'])
  vi.mocked(api.updateJob).mockImplementation(async (_id, data) => ({
    ...makeJob(),
    ...(data as object),
  }))
})

describe('JobDetail', () => {
  describe('header', () => {
    it('shows the job name', async () => {
      vi.mocked(api.getJob).mockResolvedValue(makeJob({ name: 'Home Photos Backup' }))
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await waitFor(() => expect(screen.getByText('Home Photos Backup')).toBeInTheDocument())
    })

    it('shows enabled/disabled badge', async () => {
      vi.mocked(api.getJob).mockResolvedValue(makeJob({ enabled: true }))
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await waitFor(() => expect(screen.getByText(/enabled/i)).toBeInTheDocument())
    })

    it('shows Run Now button', async () => {
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await waitFor(() =>
        expect(screen.getByRole('button', { name: /run now/i })).toBeInTheDocument()
      )
    })

    it('shows Edit button', async () => {
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await waitFor(() => expect(screen.getByRole('button', { name: /edit/i })).toBeInTheDocument())
    })

    it('shows a Prune button so the operator can run restic prune on demand', async () => {
      // Prune is decoupled from the backup pipeline (gaps.md H1) — backup no
      // longer runs `restic prune`, so the operator needs an explicit way to
      // reclaim space.
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await waitFor(() =>
        expect(screen.getByRole('button', { name: /prune/i })).toBeInTheDocument()
      )
    })

    it('shows a notice about manual pruning and disk space reclamation', async () => {
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await waitFor(() =>
        expect(screen.getByText(/only remove snapshot metadata/i)).toBeInTheDocument()
      )
    })
  })

  describe('Prune Now behavior', () => {
    it('calls triggerPrune with the correct job id and navigates to the new run', async () => {
      const user = userEvent.setup()
      vi.mocked(api.getJob).mockResolvedValue(makeJob({ id: 'job-1' }))
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await waitFor(() => screen.getByRole('button', { name: /prune/i }))
      await user.click(screen.getByRole('button', { name: /prune/i }))
      expect(vi.mocked(api.triggerPrune)).toHaveBeenCalledWith('job-1')
    })

    it('shows 409 error when a run is already in progress', async () => {
      const user = userEvent.setup()
      vi.mocked(api.triggerPrune).mockRejectedValue(
        Object.assign(new Error('Run in progress'), { status: 409 })
      )
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await waitFor(() => screen.getByRole('button', { name: /prune/i }))
      await user.click(screen.getByRole('button', { name: /prune/i }))
      await waitFor(() =>
        expect(screen.getByText(/already.*progress|in progress|409/i)).toBeInTheDocument()
      )
    })
  })

  describe('runs list triggered-by column', () => {
    it('renders triggered_by as a labelled icon (matching the dashboard) rather than raw text', async () => {
      vi.mocked(api.getJobRuns).mockResolvedValue([
        makeRun({ id: 'r-manual', triggered_by: 'manual' }),
        makeRun({ id: 'r-sched', triggered_by: 'scheduler' }),
      ])
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      const table = await screen.findByRole('table')
      // The Triggered By column should not contain the bare words "manual"
      // or "scheduler" — the meaning is conveyed by the icon + tooltip.
      const cells = Array.from(table.querySelectorAll('td')).map((c) => c.textContent ?? '')
      expect(cells).not.toContain('manual')
      expect(cells).not.toContain('scheduler')
      // Each row should expose a TriggeredByIcon element with the matching
      // aria-label.
      const manualTrigger = table.querySelector('[data-trigger-by="manual"]') as HTMLElement
      const schedTrigger = table.querySelector('[data-trigger-by="scheduler"]') as HTMLElement
      expect(manualTrigger).not.toBeNull()
      expect(schedTrigger).not.toBeNull()
      expect(manualTrigger).toHaveAttribute('aria-label', expect.stringMatching(/manual/i))
      expect(schedTrigger).toHaveAttribute('aria-label', expect.stringMatching(/scheduler/i))
      // Visually distinguishable (different classes/colors).
      expect(manualTrigger.className).not.toBe(schedTrigger.className)
    })
  })

  describe('runs list shows kind', () => {
    it('shows the kind column with backup and prune rows side-by-side', async () => {
      vi.mocked(api.getJobRuns).mockResolvedValue([
        makeRun({ id: 'r-backup', kind: 'backup' }),
        makeRun({ id: 'r-prune', kind: 'prune', status: 'success' }),
      ])
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      // Wait for the table to render, then scope queries inside it. The
      // header has a "Prune Old Files" button too, so we must restrict the
      // /prune/i match to the table cells.
      const table = await screen.findByRole('table')
      const tableCells = Array.from(table.querySelectorAll('td')).map((c) => c.textContent ?? '')
      expect(tableCells).toContain('backup')
      expect(tableCells).toContain('prune')
    })
  })

  describe('run history highlights the live run', () => {
    // The run history is ten columns wide and up to 100 rows deep (the "Keep
    // last runs" cap), so a badge in one cell is easy to walk past. The row
    // itself is marked, and `<TableRow active>` turns that into the tint and
    // accent bar declared in index.css.
    async function runRows(): Promise<HTMLElement[]> {
      const table = await screen.findByRole('table')
      return Array.from(table.querySelectorAll('tbody tr'))
    }

    it('marks the running run row as active', async () => {
      vi.mocked(api.getJobRuns).mockResolvedValue([
        makeRun({ id: 'r-live', status: 'running', check_status: null }),
        makeRun({ id: 'r-old', status: 'success' }),
      ])
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      const rows = await runRows()
      expect(rows[0]).toHaveAttribute('data-active', 'true')
    })

    it('leaves terminal run rows unmarked', async () => {
      vi.mocked(api.getJobRuns).mockResolvedValue([
        makeRun({ id: 'r-live', status: 'running', check_status: null }),
        makeRun({ id: 'r-old', status: 'success' }),
        makeRun({ id: 'r-bad', status: 'failed' }),
      ])
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      const rows = await runRows()
      expect(rows[1]).not.toHaveAttribute('data-active')
      expect(rows[2]).not.toHaveAttribute('data-active')
    })
  })

  describe('tab switching', () => {
    it('shows Runs tab', async () => {
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await waitFor(() => expect(screen.getByRole('tab', { name: /runs/i })).toBeInTheDocument())
    })

    it('shows Snapshots tab', async () => {
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await waitFor(() =>
        expect(screen.getByRole('tab', { name: /snapshots/i })).toBeInTheDocument()
      )
    })

    it('shows Settings tab', async () => {
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await waitFor(() =>
        expect(screen.getByRole('tab', { name: /settings|configuration/i })).toBeInTheDocument()
      )
    })

    it('switches to Snapshots tab on click', async () => {
      const user = userEvent.setup()
      vi.mocked(api.getJobSnapshots).mockResolvedValue([makeSnapshot()])
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await waitFor(() => screen.getByRole('tab', { name: /snapshots/i }))
      await user.click(screen.getByRole('tab', { name: /snapshots/i }))
      await waitFor(() => expect(screen.getByText('abcdef12')).toBeInTheDocument())
    })

    it('reports an unreachable repository instead of "no snapshots"', async () => {
      // A detached drive makes the listing fail. Rendering that as "No
      // snapshots yet" tells the user their backups are gone and invites them
      // to delete and recreate the job — the snapshots are fine, the drive is
      // just not mounted.
      const user = userEvent.setup()
      vi.mocked(api.getJobSnapshots).mockRejectedValue(
        Object.assign(new Error('unreachable'), {
          status: 503,
          data: {
            detail:
              "Could not list snapshots for the repository at '/destinations/main/My Documents'.",
          },
        })
      )
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await waitFor(() => screen.getByRole('tab', { name: /snapshots/i }))
      await user.click(screen.getByRole('tab', { name: /snapshots/i }))

      await waitFor(() => expect(screen.getByText('Could not list snapshots.')).toBeInTheDocument())
      expect(screen.getByText(/destination drive is mounted/i)).toBeInTheDocument()
      expect(screen.queryByText(/no snapshots yet/i)).not.toBeInTheDocument()
    })

    it('still says "no snapshots yet" when the repo is reachable but empty', async () => {
      const user = userEvent.setup()
      vi.mocked(api.getJobSnapshots).mockResolvedValue([])
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await waitFor(() => screen.getByRole('tab', { name: /snapshots/i }))
      await user.click(screen.getByRole('tab', { name: /snapshots/i }))

      await waitFor(() => expect(screen.getByText(/no snapshots yet/i)).toBeInTheDocument())
      expect(screen.queryByText(/could not list snapshots/i)).not.toBeInTheDocument()
    })

    it('shows run list in Runs tab', async () => {
      vi.mocked(api.getJobRuns).mockResolvedValue([makeRun({ id: 'run-1' })])
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await waitFor(() => expect(screen.getByText('success')).toBeInTheDocument())
    })

    it('explains the run-history cap and clarifies snapshots are separate', async () => {
      vi.mocked(api.getJobRuns).mockResolvedValue([makeRun({ id: 'run-1' })])
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      // The Runs-tab note must reference the global cap setting and call out
      // that the per-job Retention Policy controls snapshot retention.
      await waitFor(() =>
        expect(screen.getByText(/run history is capped.*keep last runs/i)).toBeInTheDocument()
      )
      expect(screen.getByText(/retention policy/i)).toBeInTheDocument()
    })
  })

  describe('Unlock button', () => {
    it('shows Unlock button', async () => {
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await waitFor(() =>
        expect(screen.getByRole('button', { name: /unlock/i })).toBeInTheDocument()
      )
    })

    it('Unlock button is disabled when a run is in progress', async () => {
      vi.mocked(api.getJobRuns).mockResolvedValue([
        makeRun({ status: 'running', check_status: null }),
      ])
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await waitFor(() => {
        const btn = screen.getByRole('button', { name: /unlock/i })
        expect(btn).toBeDisabled()
      })
    })

    it('Unlock button is disabled when status is terminal but check_status is null', async () => {
      vi.mocked(api.getJobRuns).mockResolvedValue([
        makeRun({ status: 'success', check_status: null }),
      ])
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await waitFor(() => {
        const btn = screen.getByRole('button', { name: /unlock/i })
        expect(btn).toBeDisabled()
      })
    })

    it('Unlock button is enabled when all runs are complete (check_status set)', async () => {
      vi.mocked(api.getJobRuns).mockResolvedValue([
        makeRun({ status: 'success', check_status: 'passed' }),
      ])
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await waitFor(() => {
        const btn = screen.getByRole('button', { name: /unlock/i })
        expect(btn).not.toBeDisabled()
      })
    })

    it('calls unlockJob when Unlock is clicked', async () => {
      const user = userEvent.setup()
      vi.mocked(api.getJobRuns).mockResolvedValue([
        makeRun({ status: 'success', check_status: 'passed' }),
      ])
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await waitFor(() => screen.getByRole('button', { name: /unlock/i }))
      await user.click(screen.getByRole('button', { name: /unlock/i }))
      expect(vi.mocked(api.unlockJob)).toHaveBeenCalledWith('job-1')
    })
  })

  // The card's behaviour is tested in RestoreCard.test.tsx; these pin the
  // page's half of it: where the commands come from and what feeds the card.
  describe('restore card', () => {
    // Whole-text match: each argument inside the <code> is its own element.
    const isCommand = (command: string) => (_: string, el: Element | null) =>
      el?.tagName === 'CODE' && el.textContent === command

    it("fetches this job's restore instructions", async () => {
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await waitFor(() => expect(vi.mocked(api.getRestoreInstructions)).toHaveBeenCalled())
      // Rendered outside a <Route>, so useParams yields no id in jsdom; assert
      // it asks for the same job every other query on the page does.
      expect(vi.mocked(api.getRestoreInstructions).mock.calls[0]).toEqual(
        vi.mocked(api.getJob).mock.calls[0]
      )
    })

    it('prints the commands the backend built, verbatim', async () => {
      // The card used to be a template here and printed
      // `export RESTIC_REPOSITORY=/destinations/main/My Documents`: unquoted,
      // so a shell split it at the space and restic found no repository.
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })

      for (const command of makeRestoreInstructions().linux_commands) {
        expect(await screen.findByText(isCommand(command))).toBeInTheDocument()
      }
      expect(screen.queryByText(/export RESTIC_REPOSITORY/)).not.toBeInTheDocument()
    })

    it('sizes the restore target from the newest snapshot, not the first listed', async () => {
      vi.mocked(api.getJobSnapshots).mockResolvedValue([
        makeSnapshot({
          snapshot_id: 'old',
          snapshot_time: '2024-01-10T00:00:00Z',
          size_bytes: 1073741824,
        }),
        makeSnapshot({
          snapshot_id: 'new',
          snapshot_time: '2024-01-20T00:00:00Z',
          size_bytes: 3 * 1073741824,
        }),
      ])
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })

      await waitFor(() =>
        expect(screen.getByRole('region', { name: /restore/i })).toHaveTextContent(
          /at least 3 GB free/
        )
      )
    })

    it('never shows a password line', async () => {
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await screen.findByText(isCommand(makeRestoreInstructions().linux_commands[0]))

      expect(screen.getByRole('region', { name: /restore/i }).textContent).not.toMatch(
        /RESTIC_PASSWORD/
      )
    })
  })

  describe('commands tab', () => {
    const openCommands = async (user: ReturnType<typeof userEvent.setup>) => {
      await waitFor(() => screen.getByRole('tab', { name: /commands/i }))
      await user.click(screen.getByRole('tab', { name: /commands/i }))
    }

    it('fetches the commands for this job', async () => {
      const user = userEvent.setup()
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await openCommands(user)
      await waitFor(() => expect(vi.mocked(api.getJobCommands)).toHaveBeenCalled())
      // The page renders outside a <Route>, so useParams yields no id in
      // jsdom — assert the commands query asks for the same job every other
      // query on the page does.
      expect(vi.mocked(api.getJobCommands).mock.calls[0]).toEqual(
        vi.mocked(api.getJob).mock.calls[0]
      )
    })

    it('shows each command exactly as the server rendered it', async () => {
      // Verbatim, never re-assembled in the browser: a command line rebuilt
      // here from job fields would be a second source of truth and would drift
      // from what the runner execs — the whole reason this section exists.
      const user = userEvent.setup()
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await openCommands(user)

      await waitFor(() => expect(screen.getByText('restic cat config')).toBeInTheDocument())
      expect(
        screen.getByText('restic backup --host billa-gates --json /sources/documents')
      ).toBeInTheDocument()
      expect(screen.getByText('Verify the repository')).toBeInTheDocument()
      expect(screen.getByText('Back up the source')).toBeInTheDocument()
    })

    it('shows the environment each command runs with, with the password masked', async () => {
      const user = userEvent.setup()
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await openCommands(user)

      await waitFor(() =>
        expect(
          screen.getAllByText(/RESTIC_REPOSITORY=\/destinations\/main\/My Documents/).length
        ).toBeGreaterThan(0)
      )
      expect(
        screen.getAllByText(/RESTIC_PASSWORD=<this job's repository password>/).length
      ).toBeGreaterThan(0)
    })

    it('says a step does not run instead of showing a command it will not issue', async () => {
      const user = userEvent.setup()
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await openCommands(user)

      await waitFor(() =>
        expect(screen.getByText('Apply the retention policy')).toBeInTheDocument()
      )
      expect(
        screen.getByText(/not run: this job has no retention policy configured/i)
      ).toBeInTheDocument()
      expect(screen.getByText(/does not run/i)).toBeInTheDocument()
    })

    it('shows the condition attached to a command', async () => {
      const user = userEvent.setup()
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await openCommands(user)

      await waitFor(() =>
        expect(
          screen.getByText(/<id-of-latest-snapshot> is resolved by the previous command/)
        ).toBeInTheDocument()
      )
    })

    it('reloads the commands after the job is edited', async () => {
      // The section's promise is that it always shows what *this* job will
      // run. A stale cache after a save would show the old excludes and
      // retention — worse than showing nothing, because it looks authoritative.
      const user = userEvent.setup()
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await openCommands(user)
      await waitFor(() => expect(screen.getByText('restic cat config')).toBeInTheDocument())

      vi.mocked(api.getJobCommands).mockResolvedValue(
        makeCommands([
          {},
          {
            argv: [
              'restic',
              'backup',
              '--host',
              'billa-gates',
              '--exclude',
              '*.iso',
              '--json',
              '/sources/documents',
            ],
            command: "restic backup --host billa-gates --exclude '*.iso' --json /sources/documents",
          },
        ])
      )

      await user.click(screen.getByRole('button', { name: /^edit$/i }))
      const form = await screen.findByRole('form')
      const submitBtn = Array.from(form.querySelectorAll('button')).find((b) =>
        /save|create|submit/i.test(b.textContent ?? '')
      )!
      await user.click(submitBtn)

      await waitFor(() =>
        expect(
          screen.getByText(
            "restic backup --host billa-gates --exclude '*.iso' --json /sources/documents"
          )
        ).toBeInTheDocument()
      )
    })

    it('separates the button-triggered commands from the backup run', async () => {
      // A backup run and a button click are different promises: one happens
      // unattended on a schedule, the other only when a human asks. Listing
      // `restic prune` under the backup pipeline would tell an operator their
      // schedule reclaims disk space, which it never does.
      const user = userEvent.setup()
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await openCommands(user)

      const backupSection = await screen.findByRole('region', { name: /backup run/i })
      const onDemandSection = screen.getByRole('region', { name: /only when you click/i })

      expect(within(backupSection).getByText('restic cat config')).toBeInTheDocument()
      expect(within(backupSection).queryByText('restic prune')).not.toBeInTheDocument()

      expect(within(onDemandSection).getByText('restic prune')).toBeInTheDocument()
      expect(within(onDemandSection).getByText('restic check --read-data')).toBeInTheDocument()
      expect(
        within(onDemandSection).queryByText(
          'restic backup --host billa-gates --json /sources/documents'
        )
      ).not.toBeInTheDocument()
    })

    it('says plainly that the on-demand commands are not part of a backup', async () => {
      const user = userEvent.setup()
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await openCommands(user)

      const onDemandSection = await screen.findByRole('region', { name: /only when you click/i })
      expect(within(onDemandSection).getByText(/not part of a backup/i)).toBeInTheDocument()
      expect(within(onDemandSection).getByText(/never run on a schedule/i)).toBeInTheDocument()
      // Each entry still names the button that issues it.
      expect(
        within(onDemandSection).getByText(/Runs when you click “Prune Old Files”/)
      ).toBeInTheDocument()
    })

    it('reports a failure to load the commands', async () => {
      const user = userEvent.setup()
      vi.mocked(api.getJobCommands).mockRejectedValue(
        Object.assign(new Error('boom'), { status: 500 })
      )
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await openCommands(user)

      await waitFor(() =>
        expect(screen.getByText(/could not load the commands for this job/i)).toBeInTheDocument()
      )
    })
  })

  describe('settings tab content', () => {
    it('shows source label in settings', async () => {
      const user = userEvent.setup()
      vi.mocked(api.getJob).mockResolvedValue(makeJob({ source_label: 'documents' }))
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await waitFor(() => screen.getByRole('tab', { name: /settings|configuration/i }))
      await user.click(screen.getByRole('tab', { name: /settings|configuration/i }))
      await waitFor(() => expect(screen.getByText('documents')).toBeInTheDocument())
    })

    it('shows schedule in settings', async () => {
      const user = userEvent.setup()
      vi.mocked(api.getJob).mockResolvedValue(makeJob({ schedule_value: '6h' }))
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await waitFor(() => screen.getByRole('tab', { name: /settings|configuration/i }))
      await user.click(screen.getByRole('tab', { name: /settings|configuration/i }))
      await waitFor(() => expect(screen.getByText(/6h/)).toBeInTheDocument())
    })
  })

  describe('404 state', () => {
    it('shows not found message when job does not exist', async () => {
      vi.mocked(api.getJob).mockRejectedValue(
        Object.assign(new Error('Not Found'), { status: 404 })
      )
      renderWithProviders(<JobDetail />, { route: '/jobs/nonexistent' })
      await waitFor(() =>
        expect(screen.getByText(/not found|does not exist|404/i)).toBeInTheDocument()
      )
    })

    it('shows error state when API returns 500', async () => {
      vi.mocked(api.getJob).mockRejectedValue(
        Object.assign(new Error('Internal Server Error'), { status: 500 })
      )
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await waitFor(() =>
        expect(screen.getByText(/error|failed|could not load/i)).toBeInTheDocument()
      )
    })
  })

  describe('Run Now behavior', () => {
    it('calls triggerRun with the correct job id', async () => {
      const user = userEvent.setup()
      vi.mocked(api.getJob).mockResolvedValue(makeJob({ id: 'job-1' }))
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await waitFor(() => screen.getByRole('button', { name: /run now/i }))
      await user.click(screen.getByRole('button', { name: /run now/i }))
      expect(vi.mocked(api.triggerRun)).toHaveBeenCalledWith('job-1')
    })

    it('shows 409 error when run is already in progress', async () => {
      const user = userEvent.setup()
      vi.mocked(api.triggerRun).mockRejectedValue(
        Object.assign(new Error('Run in progress'), { status: 409 })
      )
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await waitFor(() => screen.getByRole('button', { name: /run now/i }))
      await user.click(screen.getByRole('button', { name: /run now/i }))
      await waitFor(() =>
        expect(screen.getByText(/already.*running|in progress|409/i)).toBeInTheDocument()
      )
    })
  })

  describe('unlock result', () => {
    // `restic unlock` exits 0 whether it removed every lock or none of them,
    // so the page must report the locks the server saw disappear — never the
    // fact that the request succeeded. Reporting the latter is what left an
    // operator with a repository that stayed locked and a page that said the
    // unlock had worked.
    async function clickUnlock() {
      const user = userEvent.setup()
      vi.mocked(api.getJobRuns).mockResolvedValue([
        makeRun({ status: 'success', check_status: 'passed' }),
      ])
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await waitFor(() => screen.getByRole('button', { name: /unlock/i }))
      await user.click(screen.getByRole('button', { name: /unlock/i }))
    }

    it('names each lock it removed', async () => {
      vi.mocked(api.unlockJob).mockResolvedValue({
        removed: [
          {
            id: 'a'.repeat(64),
            short_id: 'aaaaaaaa',
            created_at: '2026-08-01T20:34:31Z',
            age_seconds: 312,
            hostname: 'ff4ff8965bb1',
            username: 'root',
            pid: 1,
            exclusive: true,
          },
        ],
        remaining: [],
        output: 'successfully removed 1 locks',
      })
      await clickUnlock()

      await waitFor(() => expect(screen.getByText(/removed 1 lock/i)).toBeInTheDocument())
      expect(screen.getByText(/aaaaaaaa/)).toBeInTheDocument()
      expect(screen.getByText(/exclusive/i)).toBeInTheDocument()
      expect(screen.getByText(/ff4ff8965bb1/)).toBeInTheDocument()
      expect(screen.getByText(/pid 1/i)).toBeInTheDocument()
    })

    it('says plainly when there was nothing to remove', async () => {
      vi.mocked(api.unlockJob).mockResolvedValue({ removed: [], remaining: [], output: '' })
      await clickUnlock()

      await waitFor(() => expect(screen.getByText(/no locks/i)).toBeInTheDocument())
    })

    it('warns when a lock survived instead of claiming success', async () => {
      vi.mocked(api.unlockJob).mockResolvedValue({
        removed: [],
        remaining: [
          {
            id: 'b'.repeat(64),
            short_id: 'bbbbbbbb',
            created_at: null,
            age_seconds: null,
            hostname: null,
            username: null,
            pid: null,
            exclusive: null,
          },
        ],
        output: '',
      })
      await clickUnlock()

      await waitFor(() => expect(screen.getByText(/could not be removed/i)).toBeInTheDocument())
      expect(screen.getByText(/bbbbbbbb/)).toBeInTheDocument()
      expect(screen.queryByText(/^removed \d+ lock/i)).not.toBeInTheDocument()
    })

    it('describes a lock whose metadata could not be read', async () => {
      vi.mocked(api.unlockJob).mockResolvedValue({
        removed: [
          {
            id: 'c'.repeat(64),
            short_id: 'cccccccc',
            created_at: null,
            age_seconds: null,
            hostname: null,
            username: null,
            pid: null,
            exclusive: null,
          },
        ],
        remaining: [],
        output: '',
      })
      await clickUnlock()

      await waitFor(() => expect(screen.getByText(/removed 1 lock/i)).toBeInTheDocument())
      expect(screen.getByText(/cccccccc/)).toBeInTheDocument()
    })

    it('shows the server error when the repository could not be reached', async () => {
      vi.mocked(api.unlockJob).mockRejectedValue({
        status: 503,
        data: { detail: 'The destination is probably not mounted.' },
      })
      await clickUnlock()

      await waitFor(() => expect(screen.getByText(/not mounted/i)).toBeInTheDocument())
    })
  })

  describe('edit job flow', () => {
    it('opens the edit form when Edit is clicked', async () => {
      const user = userEvent.setup()
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await waitFor(() => screen.getByRole('button', { name: /edit/i }))
      await user.click(screen.getByRole('button', { name: /edit/i }))
      await waitFor(() => expect(screen.getByRole('form')).toBeInTheDocument())
    })

    it('calls updateJob with the form payload and closes on success', async () => {
      const user = userEvent.setup()
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await waitFor(() => screen.getByRole('button', { name: /edit/i }))
      await user.click(screen.getByRole('button', { name: /edit/i }))
      const form = await screen.findByRole('form')
      // Edit a mutable field — the name is locked because it addresses the
      // repository directory (see 'locks the name field in edit mode').
      const tagsInput = screen.getByLabelText(/tags/i) as HTMLInputElement
      await user.type(tagsInput, 'weekly')
      // Use the form-scoped submit button (header has its own Edit button).
      const submitBtn = Array.from(form.querySelectorAll('button')).find((b) =>
        /save|create|submit/i.test(b.textContent ?? '')
      )!
      await user.click(submitBtn)
      await waitFor(() =>
        expect(vi.mocked(api.updateJob)).toHaveBeenCalledWith(
          'job-1',
          expect.objectContaining({ name: 'My Documents', tags: ['weekly'] })
        )
      )
      // Form closes on success.
      await waitFor(() => expect(screen.queryByRole('form')).not.toBeInTheDocument())
    })

    it('shows an error and keeps the form open when update fails', async () => {
      const user = userEvent.setup()
      vi.mocked(api.updateJob).mockRejectedValue(
        Object.assign(new Error('Validation failed'), {
          status: 422,
          data: { detail: 'destination_label: immutable' },
        })
      )
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await waitFor(() => screen.getByRole('button', { name: /edit/i }))
      await user.click(screen.getByRole('button', { name: /edit/i }))
      const form = await screen.findByRole('form')
      const submitBtn = Array.from(form.querySelectorAll('button')).find((b) =>
        /save|create|submit/i.test(b.textContent ?? '')
      )!
      await user.click(submitBtn)
      await waitFor(() =>
        expect(screen.getByText(/destination_label.*immutable/i)).toBeInTheDocument()
      )
      expect(screen.getByRole('form')).toBeInTheDocument()
    })

    it('shows the message and conflicting-job link when update fails with a duplicate 409', async () => {
      // The duplicate-job 409 nests an OBJECT in detail — rendering it
      // directly as a React child crashes the whole app (blank page).
      const user = userEvent.setup()
      vi.mocked(api.updateJob).mockRejectedValue(
        Object.assign(new Error('Conflict'), {
          status: 409,
          data: {
            detail: {
              message: 'A job with the same source label and destination label already exists',
              conflicting_job_id: 'job-9',
              conflicting_job_name: 'Existing Job',
            },
          },
        })
      )
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await waitFor(() => screen.getByRole('button', { name: /edit/i }))
      await user.click(screen.getByRole('button', { name: /edit/i }))
      const form = await screen.findByRole('form')
      const submitBtn = Array.from(form.querySelectorAll('button')).find((b) =>
        /save|create|submit/i.test(b.textContent ?? '')
      )!
      await user.click(submitBtn)
      await waitFor(() => expect(screen.getByText(/already exists/i)).toBeInTheDocument())
      const conflictLink = screen.getByRole('link', { name: 'Existing Job' })
      expect(conflictLink).toHaveAttribute('href', '/jobs/job-9')
      expect(screen.getByRole('form')).toBeInTheDocument()
    })

    it('disables the Edit button while a run is active (cancel first)', async () => {
      // The backend rejects PUT with 409 during a live run; the UI must not
      // offer an edit that can only fail — the run can only be stopped.
      vi.mocked(api.getJobRuns).mockResolvedValue([
        makeRun({ id: 'run-live', status: 'running', check_status: null }),
      ])
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await waitFor(() => expect(screen.getByRole('button', { name: /stop/i })).toBeInTheDocument())
      expect(screen.getByRole('button', { name: /^edit$/i })).toBeDisabled()
    })

    it('enables the Edit button when no run is active', async () => {
      vi.mocked(api.getJobRuns).mockResolvedValue([makeRun({ status: 'success' })])
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await waitFor(() => screen.getByRole('button', { name: /^edit$/i }))
      expect(screen.getByRole('button', { name: /^edit$/i })).not.toBeDisabled()
    })
  })

  describe('runs list retention column', () => {
    it('shows each run’s retention outcome in the table', async () => {
      // `restic forget` is the retention policy. Its failures persist across
      // runs, so the operator needs to see the pattern in the history — not
      // by opening runs one at a time.
      vi.mocked(api.getJobRuns).mockResolvedValue([
        makeRun({ id: 'r-1', status: 'warning', prune_status: 'failed' }),
        makeRun({ id: 'r-2', status: 'success', prune_status: 'passed' }),
      ])
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      const table = await screen.findByRole('table')

      expect(screen.getByText('Retention')).toBeInTheDocument()
      const rows = Array.from(table.querySelectorAll('tbody tr'))
      expect(within(rows[0] as HTMLElement).getByText('failed')).toBeInTheDocument()
      expect(within(rows[1] as HTMLElement).getByText('passed')).toBeInTheDocument()
    })

    it('marks the run itself as a warning when retention failed', async () => {
      // Backend contract: a failed forget is never reported as success.
      vi.mocked(api.getJobRuns).mockResolvedValue([
        makeRun({ id: 'r-1', status: 'warning', prune_status: 'failed' }),
      ])
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await screen.findByRole('table')
      expect(screen.getByText('warning')).toBeInTheDocument()
    })
  })

  describe('runs list statistics columns', () => {
    it('renders Total Size, Added size, Files, and Snapshot columns for runs with stats', async () => {
      vi.mocked(api.getJobRuns).mockResolvedValue([
        makeRun({
          id: 'r-stats',
          kind: 'backup',
          status: 'success',
          total_bytes_processed: 50000000, // ~47.7 MB
          data_added_bytes: 1024000, // 1000 KB
          files_new: 10,
          files_changed: 5,
          files_unmodified: 1000,
          snapshot_id: 'abcdef1234567890abcdef1234567890abcdef1234567890abcdef1234567890',
        }),
      ])
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      const table = await screen.findByRole('table')

      // Verify table headers are present
      expect(screen.getByText('Total Size')).toBeInTheDocument()
      expect(screen.getByText('Added')).toBeInTheDocument()
      expect(screen.getByText('Files')).toBeInTheDocument()
      expect(screen.getByText('Snapshot')).toBeInTheDocument()

      // Verify row values are formatted and displayed
      const cells = Array.from(table.querySelectorAll('td')).map((c) => c.textContent ?? '')
      expect(cells).toContain('47.7 MB')
      expect(cells).toContain('1000 KB')
      expect(cells).toContain('+10 / ~5 / =1000')
      expect(cells).toContain('abcdef12')
    })

    it('renders dashes for stats when they are missing or null (e.g. prune runs)', async () => {
      vi.mocked(api.getJobRuns).mockResolvedValue([
        makeRun({
          id: 'r-prune',
          kind: 'prune',
          status: 'success',
          total_bytes_processed: null,
          data_added_bytes: null,
          files_new: null,
          files_changed: null,
          files_unmodified: null,
          snapshot_id: null,
        }),
      ])
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      const table = await screen.findByRole('table')

      const rows = table.querySelectorAll('tbody tr')
      expect(rows.length).toBe(1)
      const cells = Array.from(rows[0].querySelectorAll('td')).map((c) => c.textContent ?? '')

      // Kind (0): 'prune'
      // Status (1): 'success' (RunStatusBadge)
      // Retention (2): prune_status (RunStatusBadge)
      // Started (3): date
      // Duration (4): duration
      // Total Size (5): '—'
      // Added (6): '—'
      // Files (7): '—'
      // Snapshot (8): '—'
      // Triggered By (9): Icon
      expect(cells[5]).toBe('—')
      expect(cells[6]).toBe('—')
      expect(cells[7]).toBe('—')
      expect(cells[8]).toBe('—')
    })

    it('renders remaining size and freed space for prune runs with stats', async () => {
      vi.mocked(api.getJobRuns).mockResolvedValue([
        makeRun({
          id: 'r-prune-freed',
          kind: 'prune',
          status: 'success',
          total_bytes_processed: null,
          data_added_bytes: null,
          files_new: null,
          files_changed: null,
          files_unmodified: null,
          snapshot_id: null,
          prune_bytes_freed: 500 * 1024 * 1024, // 500 MB
          prune_bytes_remaining: 2 * 1024 * 1024 * 1024, // 2 GB
        }),
        makeRun({
          id: 'r-prune-noop',
          kind: 'prune',
          status: 'success',
          total_bytes_processed: null,
          data_added_bytes: null,
          files_new: null,
          files_changed: null,
          files_unmodified: null,
          snapshot_id: null,
          prune_bytes_freed: 0,
          prune_bytes_remaining: 2 * 1024 * 1024 * 1024, // 2 GB
        }),
      ])
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      const table = await screen.findByRole('table')
      const rows = table.querySelectorAll('tbody tr')
      expect(rows.length).toBe(2)

      const freedCells = Array.from(rows[0].querySelectorAll('td')).map((c) => c.textContent ?? '')
      expect(freedCells[5]).toBe('2 GB')
      expect(freedCells[6]).toBe('−500 MB')

      const noopCells = Array.from(rows[1].querySelectorAll('td')).map((c) => c.textContent ?? '')
      expect(noopCells[5]).toBe('2 GB')
      expect(noopCells[6]).toBe('0 B')
    })
  })

  describe('Stop button', () => {
    it('shows Stop button when a run is active', async () => {
      vi.mocked(api.getJobRuns).mockResolvedValue([
        makeRun({ status: 'running', check_status: null }),
      ])
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await waitFor(() =>
        expect(screen.getByRole('button', { name: /^stop$/i })).toBeInTheDocument()
      )
    })

    it('hides Stop button when no run is active', async () => {
      vi.mocked(api.getJobRuns).mockResolvedValue([
        makeRun({ status: 'success', check_status: 'passed' }),
      ])
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await waitFor(() =>
        expect(screen.getByRole('button', { name: /^run now$/i })).toBeInTheDocument()
      )
      expect(screen.queryByRole('button', { name: /^stop$/i })).not.toBeInTheDocument()
    })

    it('clicking Stop calls cancelRun with the active run id after confirm', async () => {
      // Confirmed in an in-app dialog rather than window.confirm — see
      // Dashboard.test.tsx for why.
      vi.mocked(api.getJobRuns).mockResolvedValue([
        makeRun({ id: 'active-run', status: 'running', check_status: null }),
      ])
      vi.mocked(api.cancelRun).mockResolvedValue(undefined)

      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      const user = userEvent.setup()
      await user.click(await screen.findByRole('button', { name: /^stop$/i }))

      const dialog = await screen.findByRole('dialog')
      await user.click(within(dialog).getByRole('button', { name: /stop backup/i }))
      await waitFor(() => expect(vi.mocked(api.cancelRun)).toHaveBeenCalledWith('active-run'))
    })
  })

  describe('Integrity Check button and modal', () => {
    beforeEach(() => {
      vi.mocked(api.triggerCheck).mockResolvedValue({ run_id: 'check-run-new' })
    })

    it('shows Integrity Check button', async () => {
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await waitFor(() =>
        expect(screen.getByRole('button', { name: /integrity check/i })).toBeInTheDocument()
      )
    })

    it('opens the dialog modal with correct options when clicked', async () => {
      const user = userEvent.setup()
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      const btn = await screen.findByRole('button', { name: /integrity check/i })
      await user.click(btn)

      await waitFor(() => {
        expect(
          screen.getByRole('heading', { name: /trigger integrity check/i })
        ).toBeInTheDocument()
        expect(screen.getByLabelText(/check mode/i)).toBeInTheDocument()
        expect(screen.getByLabelText(/check timeout/i)).toBeInTheDocument()
      })
      // By default structural mode is selected, so subset percent is not visible
      expect(screen.queryByLabelText(/subset percent/i)).not.toBeInTheDocument()
    })

    it('shows subset percent input when subset mode is selected', async () => {
      const user = userEvent.setup()
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      const btn = await screen.findByRole('button', { name: /integrity check/i })
      await user.click(btn)

      await waitFor(() => screen.getByLabelText(/check mode/i))
      const modeSelect = screen.getByLabelText(/check mode/i)
      await user.selectOptions(modeSelect, 'subset')

      await waitFor(() => {
        expect(screen.getByLabelText(/subset percent/i)).toBeInTheDocument()
      })
    })

    it('calls triggerCheck and navigates to the run page when submitted', async () => {
      const user = userEvent.setup()
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      const btn = await screen.findByRole('button', { name: /integrity check/i })
      await user.click(btn)

      await waitFor(() => screen.getByLabelText(/check mode/i))
      const modeSelect = screen.getByLabelText(/check mode/i)
      await user.selectOptions(modeSelect, 'subset')

      const percentInput = screen.getByLabelText(/subset percent/i)
      await user.clear(percentInput)
      await user.type(percentInput, '10')

      const timeoutInput = screen.getByLabelText(/check timeout/i)
      await user.type(timeoutInput, '12')

      const submitBtn = screen.getByRole('button', { name: /^run check$/i })
      await user.click(submitBtn)

      await waitFor(() => {
        expect(api.triggerCheck).toHaveBeenCalledWith('job-1', {
          check_mode: 'subset',
          check_subset_percent: 10,
          timeout_hours: 12,
        })
      })
    })

    it('shows 409 error in the modal when a run is already in progress', async () => {
      const user = userEvent.setup()
      vi.mocked(api.triggerCheck).mockRejectedValue(
        Object.assign(new Error('Run in progress'), { status: 409 })
      )
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      const btn = await screen.findByRole('button', { name: /integrity check/i })
      await user.click(btn)

      await waitFor(() => screen.getByRole('button', { name: /^run check$/i }))
      await user.click(screen.getByRole('button', { name: /^run check$/i }))

      await waitFor(() => {
        expect(screen.getByText(/already.*progress|in progress|409/i)).toBeInTheDocument()
      })
    })
  })

  // Every header action is destructive-adjacent or expensive (a prune rewrites
  // the repository, an unlock deletes locks another process may hold), and the
  // labels alone don't say what happens to *this job's* backups. Each button
  // therefore carries a hover/focus explanation.
  describe('action button tooltips', () => {
    const runningRun = () => makeRun({ id: 'run-live', status: 'running', check_status: null })
    const finishedRun = () => makeRun({ status: 'success', check_status: 'passed' })

    // Enabled buttons are hovered directly: pointer events bubble from the
    // button to the tooltip trigger that wraps it.
    async function tooltipFor(name: RegExp): Promise<HTMLElement> {
      const user = userEvent.setup()
      await user.hover(screen.getByRole('button', { name }))
      return await screen.findByRole('tooltip')
    }

    // A disabled button swallows pointer events, so the wrapping trigger is
    // what the user actually hovers.
    async function tooltipForDisabled(name: RegExp): Promise<HTMLElement> {
      const user = userEvent.setup()
      const button = screen.getByRole('button', { name })
      expect(button).toBeDisabled()
      await user.hover(button.closest('[data-testid="action-tooltip-trigger"]') as HTMLElement)
      return await screen.findByRole('tooltip')
    }

    it('explains Run Now: an extra backup now, schedule untouched', async () => {
      vi.mocked(api.getJobRuns).mockResolvedValue([finishedRun()])
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await screen.findByRole('button', { name: /^run now$/i })

      const tip = await tooltipFor(/^run now$/i)
      expect(tip.textContent).toMatch(/backup/i)
      expect(tip.textContent).toMatch(/snapshot/i)
      expect(tip.textContent).toMatch(/schedule/i)
    })

    it('explains Stop: uploaded data is kept, no snapshot for the cancelled run', async () => {
      vi.mocked(api.getJobRuns).mockResolvedValue([runningRun()])
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await screen.findByRole('button', { name: /^stop$/i })

      const tip = await tooltipFor(/^stop$/i)
      expect(tip.textContent).toMatch(/cancel/i)
      expect(tip.textContent).toMatch(/already uploaded|already-uploaded/i)
      expect(tip.textContent).toMatch(/no snapshot/i)
    })

    it('explains Prune: it is what actually frees disk space, and it is heavy', async () => {
      vi.mocked(api.getJobRuns).mockResolvedValue([finishedRun()])
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await screen.findByRole('button', { name: /prune/i })

      const tip = await tooltipFor(/prune/i)
      expect(tip.textContent).toMatch(/free|reclaim/i)
      expect(tip.textContent).toMatch(/space/i)
      expect(tip.textContent).toMatch(/retention/i)
      expect(tip.textContent).toMatch(/long time|heavy/i)
    })

    it('explains Integrity Check: read-only verification', async () => {
      vi.mocked(api.getJobRuns).mockResolvedValue([finishedRun()])
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await screen.findByRole('button', { name: /integrity check/i })

      const tip = await tooltipFor(/integrity check/i)
      expect(tip.textContent).toMatch(/verif/i)
      expect(tip.textContent).toMatch(/read-only/i)
      expect(tip.textContent).toMatch(/nothing is (backed up|changed|deleted)/i)
    })

    it('explains Edit, including which fields can never change', async () => {
      vi.mocked(api.getJobRuns).mockResolvedValue([finishedRun()])
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await screen.findByRole('button', { name: /^edit$/i })

      const tip = await tooltipFor(/^edit$/i)
      expect(tip.textContent).toMatch(/schedule|retention/i)
      expect(tip.textContent).toMatch(/name/i)
      expect(tip.textContent).toMatch(/destination/i)
      expect(tip.textContent).toMatch(/password/i)
    })

    it('explains why Edit is unavailable during a run', async () => {
      vi.mocked(api.getJobRuns).mockResolvedValue([runningRun()])
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await screen.findByRole('button', { name: /^stop$/i })

      const tip = await tooltipForDisabled(/^edit$/i)
      expect(tip.textContent).toMatch(/run is in progress/i)
      expect(tip.textContent).toMatch(/stop/i)
    })

    it('explains Unlock: stale locks go, snapshots stay', async () => {
      vi.mocked(api.getJobRuns).mockResolvedValue([finishedRun()])
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await waitFor(() => expect(screen.getByRole('button', { name: /unlock/i })).toBeEnabled())

      const tip = await tooltipFor(/unlock/i)
      expect(tip.textContent).toMatch(/lock/i)
      expect(tip.textContent).toMatch(/snapshots?.*not|not.*snapshots?/i)
    })

    it('explains why Unlock is unavailable while a run is in progress', async () => {
      vi.mocked(api.getJobRuns).mockResolvedValue([runningRun()])
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await screen.findByRole('button', { name: /^stop$/i })

      const tip = await tooltipForDisabled(/unlock/i)
      expect(tip.textContent).toMatch(/in progress|running/i)
      expect(tip.textContent).toMatch(/lock/i)
    })

    it('explains Cancel Edit once the form is open', async () => {
      const user = userEvent.setup()
      vi.mocked(api.getJobRuns).mockResolvedValue([finishedRun()])
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await user.click(await screen.findByRole('button', { name: /^edit$/i }))
      await screen.findByRole('button', { name: /cancel edit/i })
      // Clicking a trigger closes its tooltip, and Radix (like a real browser)
      // only reopens once the pointer has left and come back.
      await user.pointer({ target: document.body })

      const tip = await tooltipFor(/cancel edit/i)
      expect(tip.textContent).toMatch(/discard|unsaved/i)
    })

    // Leaving the native attribute on would show the browser's own tooltip a
    // second later, on top of (and disagreeing with) the styled one.
    it('drops the native title attributes that would double up', async () => {
      vi.mocked(api.getJobRuns).mockResolvedValue([finishedRun()])
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await screen.findByRole('button', { name: /^run now$/i })

      for (const name of [/^run now$/i, /prune/i, /integrity check/i, /^edit$/i, /unlock/i]) {
        expect(screen.getByRole('button', { name })).not.toHaveAttribute('title')
      }
    })

    it('keeps the buttons working while wrapped in a tooltip', async () => {
      const user = userEvent.setup()
      vi.mocked(api.getJobRuns).mockResolvedValue([finishedRun()])
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })

      await user.click(await screen.findByRole('button', { name: /^run now$/i }))
      expect(vi.mocked(api.triggerRun)).toHaveBeenCalledWith('job-1')

      await user.click(screen.getByRole('button', { name: /prune/i }))
      expect(vi.mocked(api.triggerPrune)).toHaveBeenCalledWith('job-1')
    })
  })

  // The page polls its run list every 60s, but only while something is live —
  // and until now it said so nowhere, so an operator watching a multi-hour
  // backup could not tell fresh numbers from ten-minute-old ones.
  describe('auto-refresh countdown', () => {
    it('shows the live state while a run is in progress', async () => {
      vi.mocked(api.getJobRuns).mockResolvedValue([
        makeRun({ status: 'running', finished_at: null, check_status: null }),
      ])
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })

      expect(await screen.findByText('Auto-updating')).toBeInTheDocument()
      expect(screen.getByText(/Next update in/)).toBeInTheDocument()
    })

    // The second, easily-missed arm of shouldPoll: the backup is over but the
    // integrity check is still running, so the page is still updating.
    it('shows the live state while a finished run is still being checked', async () => {
      vi.mocked(api.getJobRuns).mockResolvedValue([
        makeRun({ status: 'success', check_status: null }),
      ])
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })

      expect(await screen.findByText('Auto-updating')).toBeInTheDocument()
    })

    it('shows the idle state once every run is finished and checked', async () => {
      vi.mocked(api.getJobRuns).mockResolvedValue([makeRun()])
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })

      expect(await screen.findByText('Auto-update off')).toBeInTheDocument()
      expect(screen.queryByText(/Next update in/)).not.toBeInTheDocument()
    })

    // Refresh means the whole page, not just the polled query: the snapshot
    // list and the command preview are fetched once on mount and never again.
    it('refetches the job, its runs, its snapshots, its commands and its restore instructions', async () => {
      const user = userEvent.setup()
      vi.mocked(api.getJobRuns).mockResolvedValue([makeRun()])
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await screen.findByText('Auto-update off')

      await user.click(screen.getByRole('button', { name: /refresh/i }))

      await waitFor(() => {
        expect(vi.mocked(api.getJob)).toHaveBeenCalledTimes(2)
        expect(vi.mocked(api.getJobRuns)).toHaveBeenCalledTimes(2)
        expect(vi.mocked(api.getJobSnapshots)).toHaveBeenCalledTimes(2)
        expect(vi.mocked(api.getJobCommands)).toHaveBeenCalledTimes(2)
        expect(vi.mocked(api.getRestoreInstructions)).toHaveBeenCalledTimes(2)
      })
    })

    it('polls the run list once a minute while a run is in progress', async () => {
      vi.useFakeTimers({ shouldAdvanceTime: true })
      try {
        vi.mocked(api.getJobRuns).mockResolvedValue([
          makeRun({ status: 'running', finished_at: null, check_status: null }),
        ])
        renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
        await waitFor(() => expect(vi.mocked(api.getJobRuns)).toHaveBeenCalled())

        // act() because the countdown's 1s ticker re-renders on the way
        // through — nothing else on this page updates state from a raw timer.
        await act(async () => {
          await vi.advanceTimersByTimeAsync(60_000)
        })

        await waitFor(() => expect(vi.mocked(api.getJobRuns)).toHaveBeenCalledTimes(2))
      } finally {
        vi.useRealTimers()
      }
    })

    it('does not poll once nothing is live', async () => {
      vi.mocked(api.getJobRuns).mockResolvedValue([makeRun()])
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await screen.findByText('Auto-update off')

      // Real time, deliberately: proving a timer does *not* fire is the one
      // case fake timers cannot make faster.
      await new Promise((r) => setTimeout(r, 100))

      expect(vi.mocked(api.getJobRuns)).toHaveBeenCalledTimes(1)
    })
  })

  describe('edit invalidation and double-click guards', () => {
    it('invalidates restore instructions after saving job edits', async () => {
      const user = userEvent.setup()
      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await waitFor(() => expect(vi.mocked(api.getRestoreInstructions)).toHaveBeenCalledTimes(1))

      await user.click(await screen.findByRole('button', { name: /^edit$/i }))
      const form = await screen.findByRole('form')
      const submitBtn = Array.from(form.querySelectorAll('button')).find((b) =>
        /save|create|submit/i.test(b.textContent ?? '')
      )!
      await user.click(submitBtn)

      await waitFor(() => expect(vi.mocked(api.getRestoreInstructions)).toHaveBeenCalledTimes(2))
    })

    it('ignores rapid double-clicks on Run Now, Prune, and Unlock while in flight', async () => {
      const user = userEvent.setup()
      let resolveRun!: (v: { run_id: string }) => void
      let resolvePrune!: (v: { run_id: string }) => void
      let resolveUnlock!: (v: { removed: []; remaining: []; output: string }) => void

      vi.mocked(api.getJobRuns).mockResolvedValue([
        makeRun({ status: 'success', check_status: 'passed' }),
      ])
      vi.mocked(api.triggerRun).mockImplementation(() => new Promise((res) => (resolveRun = res)))
      vi.mocked(api.triggerPrune).mockImplementation(
        () => new Promise((res) => (resolvePrune = res))
      )
      vi.mocked(api.unlockJob).mockImplementation(() => new Promise((res) => (resolveUnlock = res)))

      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      const runBtn = await screen.findByRole('button', { name: /run now/i })
      const pruneBtn = screen.getByRole('button', { name: /prune old files/i })
      const unlockBtn = screen.getByRole('button', { name: /unlock/i })
      await waitFor(() => expect(unlockBtn).toBeEnabled())

      await user.click(runBtn)
      await user.click(runBtn)
      expect(api.triggerRun).toHaveBeenCalledTimes(1)

      await user.click(pruneBtn)
      await user.click(pruneBtn)
      expect(api.triggerPrune).toHaveBeenCalledTimes(1)

      await user.click(unlockBtn)
      await user.click(unlockBtn)
      expect(api.unlockJob).toHaveBeenCalledTimes(1)

      await act(async () => {
        resolveRun({ run_id: 'r1' })
        resolvePrune({ run_id: 'p1' })
        resolveUnlock({ removed: [], remaining: [], output: '' })
        await Promise.resolve()
      })
    })

    it('ignores rapid double-submit on Integrity Check modal while in flight', async () => {
      const user = userEvent.setup()
      let resolveCheck!: (v: { run_id: string }) => void
      vi.mocked(api.triggerCheck).mockImplementation(
        () => new Promise((res) => (resolveCheck = res))
      )

      renderWithProviders(<JobDetail />, { route: '/jobs/job-1' })
      await user.click(await screen.findByRole('button', { name: /integrity check/i }))
      const submit = await screen.findByRole('button', { name: /run check/i })

      await user.click(submit)
      await user.click(submit)
      expect(api.triggerCheck).toHaveBeenCalledTimes(1)

      await act(async () => {
        resolveCheck({ run_id: 'chk-1' })
        await Promise.resolve()
      })
    })
  })
})
