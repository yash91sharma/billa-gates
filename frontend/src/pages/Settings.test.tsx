import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { TooltipProvider } from '../components/ui/tooltip'
import * as api from '../lib/api'
import type { AppSettings, ResticUpdateCheck } from '../lib/types'
import { renderWithProviders } from '../test/utils'
import Settings from './Settings'

vi.mock('../lib/api')

const makeSettings = (overrides: Partial<AppSettings> = {}): AppSettings => ({
  id: 1,
  notify_on_start: false,
  notify_on_success: true,
  notify_on_failure: true,
  notify_on_warning: true,
  notify_on_verification: false,
  restic_version: '0.17.3',
  default_job_timeout_hours: 24,
  keep_last_runs: 100,
  auto_unlock: true,
  metadata_timeout_seconds: 600,
  ...overrides,
})

const updateCheckUpToDate: ResticUpdateCheck = {
  current: '0.17.3',
  latest: '0.17.3',
  update_available: false,
}

const updateCheckAvailable: ResticUpdateCheck = {
  current: '0.16.0',
  latest: '0.17.3',
  update_available: true,
}

const updateCheckUnknown: ResticUpdateCheck = {
  current: null,
  latest: null,
  update_available: null,
}

beforeEach(() => {
  vi.mocked(api.getSettings).mockResolvedValue(makeSettings())
  vi.mocked(api.updateSettings).mockResolvedValue(makeSettings())
  vi.mocked(api.getPushState).mockResolvedValue({
    vapid_public_key: 'BTestVapidKey',
    subscriptions: [
      {
        id: 1,
        endpoint_hash: 'hash-1',
        label: 'Pixel 10 Pro',
        created_at: '2026-12-03T10:00:00Z',
      },
    ],
  })
  vi.mocked(api.sendTestPush).mockResolvedValue(undefined)
  vi.mocked(api.checkResticUpdate).mockResolvedValue(updateCheckUpToDate)
  vi.mocked(api.listDestinationMounts).mockResolvedValue(['main', 'backup'])
  vi.mocked(api.renameDestination).mockResolvedValue({ affected_jobs: [] })
})

describe('Settings', () => {
  describe('notification settings', () => {
    it('shows notify_on_success checkbox', async () => {
      renderWithProviders(<Settings />)
      await waitFor(() =>
        expect(screen.getByLabelText(/notify.*success|on.*success/i)).toBeInTheDocument()
      )
    })

    it('shows notify_on_failure checkbox', async () => {
      renderWithProviders(<Settings />)
      await waitFor(() =>
        expect(screen.getByLabelText(/notify.*failure|on.*failure/i)).toBeInTheDocument()
      )
    })

    it('does not render removed ntfy fields', async () => {
      renderWithProviders(<Settings />)
      await waitFor(() => screen.getByLabelText(/notify.*failure/i))
      expect(screen.queryByLabelText(/ntfy/i)).not.toBeInTheDocument()
      expect(screen.queryByLabelText(/topic/i)).not.toBeInTheDocument()
    })

    it('calls updateSettings on save', async () => {
      const user = userEvent.setup()
      renderWithProviders(<Settings />)
      await waitFor(() => screen.getByLabelText(/notify.*failure/i))
      await user.click(screen.getByRole('button', { name: /save/i }))
      expect(vi.mocked(api.updateSettings)).toHaveBeenCalled()
    })

    it('preserves the stored metadata_timeout_seconds when saving', async () => {
      const user = userEvent.setup()
      vi.mocked(api.getSettings).mockResolvedValue(makeSettings({ metadata_timeout_seconds: 1200 }))
      renderWithProviders(<Settings />)
      await waitFor(() => screen.getByLabelText(/notify.*failure/i))
      await user.click(screen.getByRole('button', { name: /save/i }))
      expect(vi.mocked(api.updateSettings)).toHaveBeenCalledWith(
        expect.objectContaining({ metadata_timeout_seconds: 1200 })
      )
    })
  })

  describe('Test Notification button', () => {
    it('shows Send test notification button', async () => {
      renderWithProviders(<Settings />)
      await waitFor(() =>
        expect(screen.getByRole('button', { name: /test.*notif|send.*test/i })).toBeInTheDocument()
      )
    })

    it('shows success message when test succeeds', async () => {
      const user = userEvent.setup()
      vi.mocked(api.sendTestPush).mockResolvedValue(undefined)
      renderWithProviders(<Settings />)
      await waitFor(() => screen.getByText('Pixel 10 Pro'))
      await user.click(screen.getByRole('button', { name: /test.*notif|send.*test/i }))
      await waitFor(() => expect(screen.getByText(/sent|success|delivered/i)).toBeInTheDocument())
    })

    it('shows error message when test fails', async () => {
      const user = userEvent.setup()
      vi.mocked(api.sendTestPush).mockRejectedValue(new Error('No device accepted'))
      renderWithProviders(<Settings />)
      await waitFor(() => screen.getByText('Pixel 10 Pro'))
      await user.click(screen.getByRole('button', { name: /test.*notif|send.*test/i }))
      await waitFor(() =>
        expect(screen.getByText(/failed|error|no device accepted/i)).toBeInTheDocument()
      )
    })
  })

  describe('restic update check', () => {
    it('shows "up to date" when current equals latest', async () => {
      vi.mocked(api.checkResticUpdate).mockResolvedValue(updateCheckUpToDate)
      renderWithProviders(<Settings />)
      await waitFor(() => expect(screen.getByText(/up.to.date|latest/i)).toBeInTheDocument())
    })

    it('shows update available banner with latest version', async () => {
      vi.mocked(api.checkResticUpdate).mockResolvedValue(updateCheckAvailable)
      renderWithProviders(<Settings />)
      await waitFor(() =>
        expect(screen.getByText(/update.*available|new.*version/i)).toBeInTheDocument()
      )
      await waitFor(() => expect(screen.getByText(/0\.17\.3/)).toBeInTheDocument())
    })

    it('shows current version even when update is available', async () => {
      vi.mocked(api.checkResticUpdate).mockResolvedValue(updateCheckAvailable)
      renderWithProviders(<Settings />)
      await waitFor(() => expect(screen.getByText(/0\.16\.0/)).toBeInTheDocument())
    })

    it('shows unknown/unreachable state when update_available is null', async () => {
      vi.mocked(api.checkResticUpdate).mockResolvedValue(updateCheckUnknown)
      renderWithProviders(<Settings />)
      await waitFor(() =>
        expect(
          screen.getByText(/unavailable|unknown|could not.*check|github.*unreachable/i)
        ).toBeInTheDocument()
      )
    })

    it('shows Check Now button', async () => {
      renderWithProviders(<Settings />)
      await waitFor(() =>
        expect(
          screen.getByRole('button', { name: /check.*now|check.*update/i })
        ).toBeInTheDocument()
      )
    })

    it('calls checkResticUpdate when Check Now is clicked', async () => {
      const user = userEvent.setup()
      renderWithProviders(<Settings />)
      await waitFor(() => screen.getByRole('button', { name: /check.*now|check.*update/i }))
      await user.click(screen.getByRole('button', { name: /check.*now|check.*update/i }))
      expect(vi.mocked(api.checkResticUpdate)).toHaveBeenCalled()
    })
  })

  describe('rename destination form', () => {
    it('shows rename destination section', async () => {
      renderWithProviders(<Settings />)
      await waitFor(() =>
        expect(screen.getByText(/rename.*destination|destination.*rename/i)).toBeInTheDocument()
      )
    })

    it('shows old label dropdown', async () => {
      renderWithProviders(<Settings />)
      await waitFor(() => expect(screen.getByLabelText(/current label/i)).toBeInTheDocument())
    })

    it('shows new label input', async () => {
      renderWithProviders(<Settings />)
      await waitFor(() => expect(screen.getByLabelText(/new label/i)).toBeInTheDocument())
    })

    it('shows affected jobs count on success', async () => {
      const user = userEvent.setup()
      vi.mocked(api.renameDestination).mockResolvedValue({
        affected_jobs: [
          { id: 'job-1', name: 'Job A' },
          { id: 'job-2', name: 'Job B' },
        ],
      })
      renderWithProviders(<Settings />)
      await waitFor(() => screen.getByLabelText(/current label/i))
      await user.selectOptions(screen.getByLabelText(/current label/i), 'main')
      await user.type(screen.getByLabelText(/new label/i), 'primary')
      await user.click(screen.getByRole('button', { name: /rename/i }))
      await waitFor(() =>
        expect(screen.getByText(/2.*job|job.*updated|affected/i)).toBeInTheDocument()
      )
    })

    it('shows 409 conflict error when new label already exists', async () => {
      const user = userEvent.setup()
      vi.mocked(api.renameDestination).mockRejectedValue(
        Object.assign(new Error('Conflict'), { status: 409 })
      )
      renderWithProviders(<Settings />)
      await waitFor(() => screen.getByLabelText(/new label/i))
      await user.type(screen.getByLabelText(/new label/i), 'existing')
      await user.click(screen.getByRole('button', { name: /rename/i }))
      await waitFor(() =>
        expect(screen.getByText(/already exists|conflict|409/i)).toBeInTheDocument()
      )
    })

    it('shows 422 validation error for invalid label characters', async () => {
      const user = userEvent.setup()
      vi.mocked(api.renameDestination).mockRejectedValue(
        Object.assign(new Error('Unprocessable Entity'), { status: 422 })
      )
      renderWithProviders(<Settings />)
      await waitFor(() => screen.getByLabelText(/new label/i))
      await user.type(screen.getByLabelText(/new label/i), 'invalid label!')
      await user.click(screen.getByRole('button', { name: /rename/i }))
      await waitFor(() => expect(screen.getByText(/invalid|validation|422/i)).toBeInTheDocument())
    })

    it('shows 404 error when old label directory no longer exists', async () => {
      const user = userEvent.setup()
      vi.mocked(api.renameDestination).mockRejectedValue(
        Object.assign(new Error('Not Found'), { status: 404 })
      )
      renderWithProviders(<Settings />)
      await waitFor(() => screen.getByLabelText(/current label/i))
      await user.selectOptions(screen.getByLabelText(/current label/i), 'main')
      await user.click(screen.getByRole('button', { name: /rename/i }))
      await waitFor(() =>
        expect(screen.getByText(/not found|no longer.*exist|404/i)).toBeInTheDocument()
      )
    })
  })

  describe('rename destination help', () => {
    // The action's name reads like a filesystem rename, which it is not: it
    // only repoints job rows. Someone who believes it moves their repository
    // fires it and every later run stops at the repository step. The page has
    // to say so before the click, not after.
    it('always shows that nothing on disk is touched', async () => {
      renderWithProviders(<Settings />)
      await waitFor(() =>
        expect(screen.getByText(/nothing on disk is touched/i)).toBeInTheDocument()
      )
    })

    it('keeps the long-form help collapsed behind a toggle', async () => {
      renderWithProviders(<Settings />)
      const toggle = await screen.findByRole('button', { name: /when should i use this/i })
      expect(toggle).toHaveAttribute('aria-expanded', 'false')
      expect(screen.queryByRole('heading', { name: 'What it does' })).not.toBeInTheDocument()
    })

    it('reveals what it does, what it does not do, and when to use it', async () => {
      const user = userEvent.setup()
      renderWithProviders(<Settings />)
      const toggle = await screen.findByRole('button', { name: /when should i use this/i })
      await user.click(toggle)
      expect(toggle).toHaveAttribute('aria-expanded', 'true')
      expect(screen.getByRole('heading', { name: 'What it does' })).toBeInTheDocument()
      expect(screen.getByRole('heading', { name: 'What it does not do' })).toBeInTheDocument()
      expect(screen.getByRole('heading', { name: 'When to use it' })).toBeInTheDocument()
      expect(screen.getByRole('heading', { name: 'Before you use it' })).toBeInTheDocument()
    })

    it('says the repository data has to be moved by hand', async () => {
      const user = userEvent.setup()
      renderWithProviders(<Settings />)
      await user.click(await screen.findByRole('button', { name: /when should i use this/i }))
      expect(screen.getByText(/move the repository folder/i)).toBeInTheDocument()
      expect(screen.getByText(/yourself/i)).toBeInTheDocument()
    })

    it('says the marker file must be present at the new mount', async () => {
      const user = userEvent.setup()
      renderWithProviders(<Settings />)
      await user.click(await screen.findByRole('button', { name: /when should i use this/i }))
      expect(screen.getByText(/\.billa_gates_check/)).toBeInTheDocument()
    })

    it('says the job form cannot change a destination, which is why this exists', async () => {
      const user = userEvent.setup()
      renderWithProviders(<Settings />)
      await user.click(await screen.findByRole('button', { name: /when should i use this/i }))
      expect(screen.getByText(/job edit form/i)).toBeInTheDocument()
    })

    it('collapses again when the toggle is clicked a second time', async () => {
      const user = userEvent.setup()
      renderWithProviders(<Settings />)
      const toggle = await screen.findByRole('button', { name: /when should i use this/i })
      await user.click(toggle)
      await user.click(toggle)
      expect(toggle).toHaveAttribute('aria-expanded', 'false')
      expect(screen.queryByRole('heading', { name: 'What it does' })).not.toBeInTheDocument()
    })

    it('does not add a second control that reads as the Rename button', async () => {
      // The disclosure sits next to the Rename button; if its name matched
      // /rename/i every rename test would break on an ambiguous query.
      renderWithProviders(<Settings />)
      await waitFor(() => screen.getByRole('button', { name: /rename/i }))
      expect(screen.getAllByRole('button', { name: /rename/i })).toHaveLength(1)
    })

    it('links the current-label field to help text via aria-describedby', async () => {
      renderWithProviders(<Settings />)
      // Exact labels here on purpose: the loose patterns the older rename
      // tests use ("to") also match the ntfy Auth Token label once that form
      // renders.
      const select = await screen.findByLabelText('Current label')
      const id = select.getAttribute('aria-describedby')
      expect(id).toBeTruthy()
      expect(document.getElementById(id!)?.textContent).toMatch(/mount|label/i)
    })

    it('links the new-label field to help text via aria-describedby', async () => {
      renderWithProviders(<Settings />)
      const input = await screen.findByLabelText('New label')
      const id = input.getAttribute('aria-describedby')
      expect(id).toBeTruthy()
      expect(document.getElementById(id!)?.textContent).toMatch(/mount|label/i)
    })
  })

  describe('default job timeout', () => {
    it('shows default_job_timeout_hours field', async () => {
      renderWithProviders(<Settings />)
      await waitFor(() =>
        expect(screen.getByLabelText(/timeout|default.*timeout/i)).toBeInTheDocument()
      )
    })

    it('shows current timeout value', async () => {
      vi.mocked(api.getSettings).mockResolvedValue(makeSettings({ default_job_timeout_hours: 48 }))
      renderWithProviders(<Settings />)
      await waitFor(() => expect(screen.getByDisplayValue('48')).toBeInTheDocument())
    })

    it('constrains the field to the range the API accepts (1–168 hours)', async () => {
      // Out-of-range values come back as a bare "failed to save settings",
      // so the input has to refuse them itself.
      renderWithProviders(<Settings />)
      const input = await screen.findByLabelText(/timeout|default.*timeout/i)
      expect(input).toHaveAttribute('min', '1')
      expect(input).toHaveAttribute('max', '168')
    })
  })

  describe('notification toggles initial state', () => {
    it('reflects notify_on_success setting', async () => {
      vi.mocked(api.getSettings).mockResolvedValue(makeSettings({ notify_on_success: false }))
      renderWithProviders(<Settings />)
      await waitFor(() => {
        const checkbox = screen.getByLabelText(/notify.*success|on.*success/i)
        expect(checkbox).not.toBeChecked()
      })
    })

    it('reflects notify_on_failure setting', async () => {
      vi.mocked(api.getSettings).mockResolvedValue(makeSettings({ notify_on_failure: true }))
      renderWithProviders(<Settings />)
      await waitFor(() => {
        const checkbox = screen.getByLabelText(/notify.*failure|on.*failure/i)
        expect(checkbox).toBeChecked()
      })
    })

    it('shows notify_on_start checkbox', async () => {
      renderWithProviders(<Settings />)
      await waitFor(() =>
        expect(screen.getByLabelText(/notify.*start|on.*start/i)).toBeInTheDocument()
      )
    })

    it('shows notify_on_verification checkbox', async () => {
      renderWithProviders(<Settings />)
      await waitFor(() =>
        expect(screen.getByLabelText(/notify.*verif|on.*verif/i)).toBeInTheDocument()
      )
    })

    it('shows notify_on_warning checkbox', async () => {
      renderWithProviders(<Settings />)
      await waitFor(() =>
        expect(screen.getByLabelText(/notify.*warning|on.*warning/i)).toBeInTheDocument()
      )
    })

    it('reflects notify_on_warning setting', async () => {
      vi.mocked(api.getSettings).mockResolvedValue(makeSettings({ notify_on_warning: false }))
      renderWithProviders(<Settings />)
      await waitFor(() => {
        const checkbox = screen.getByLabelText(/notify.*warning|on.*warning/i)
        expect(checkbox).not.toBeChecked()
      })
    })

    it('shows keep_last_runs input', async () => {
      renderWithProviders(<Settings />)
      await waitFor(() =>
        expect(screen.getByLabelText(/keep.*last.*run|run.*history/i)).toBeInTheDocument()
      )
    })

    it('reflects keep_last_runs setting', async () => {
      vi.mocked(api.getSettings).mockResolvedValue(makeSettings({ keep_last_runs: 250 }))
      renderWithProviders(<Settings />)
      await waitFor(() => {
        const input = screen.getByLabelText(/keep.*last.*run|run.*history/i) as HTMLInputElement
        expect(input.value).toBe('250')
      })
    })
  })

  describe('error states', () => {
    it('shows error when settings API fails to load', async () => {
      vi.mocked(api.getSettings).mockRejectedValue(new Error('Network error'))
      renderWithProviders(<Settings />)
      await waitFor(() =>
        expect(screen.getByText(/error|failed|could not load/i)).toBeInTheDocument()
      )
    })

    it('shows error when save fails', async () => {
      const user = userEvent.setup()
      vi.mocked(api.updateSettings).mockRejectedValue(
        Object.assign(new Error('Server Error'), { status: 500 })
      )
      renderWithProviders(<Settings />)
      await waitFor(() => screen.getByLabelText(/notify.*failure/i))
      await user.click(screen.getByRole('button', { name: /save/i }))
      await waitFor(() =>
        expect(screen.getByText(/error|failed|could not save/i)).toBeInTheDocument()
      )
    })
  })

  describe('tooltip help', () => {
    it('renders a "More info" tooltip trigger for every setting field', async () => {
      renderWithProviders(<Settings />)
      await waitFor(() => screen.getByLabelText(/notify.*failure/i))
      // One per: notify_on_start, notify_on_success, notify_on_failure,
      // notify_on_warning, notify_on_verification, timeout, keep_last_runs,
      // auto_unlock, renameOldLabel, renameNewLabel. That's 10.
      const infoButtons = screen.getAllByRole('button', { name: /more info/i })
      expect(infoButtons.length).toBeGreaterThanOrEqual(8)
    })

    it('links the default timeout input to help text via aria-describedby', async () => {
      renderWithProviders(<Settings />)
      await waitFor(() => screen.getByLabelText(/timeout|default.*timeout/i))
      const input = screen.getByLabelText(/timeout|default.*timeout/i)
      const id = input.getAttribute('aria-describedby')
      expect(id).toBeTruthy()
      expect(document.getElementById(id!)?.textContent).toMatch(/timeout|abort|kill/i)
    })

    it('links keep_last_runs input to help text via aria-describedby', async () => {
      renderWithProviders(<Settings />)
      await waitFor(() => screen.getByLabelText(/keep.*last.*run|run.*history/i))
      const input = screen.getByLabelText(/keep.*last.*run|run.*history/i)
      const id = input.getAttribute('aria-describedby')
      expect(id).toBeTruthy()
      expect(document.getElementById(id!)?.textContent).toMatch(/run|history|deleted|older/i)
    })

    it('links auto_unlock checkbox to help text via aria-describedby', async () => {
      renderWithProviders(<Settings />)
      await waitFor(() => screen.getByLabelText(/auto.*unlock|stale.*lock/i))
      const input = screen.getByLabelText(/auto.*unlock|stale.*lock/i)
      const id = input.getAttribute('aria-describedby')
      expect(id).toBeTruthy()
      expect(document.getElementById(id!)?.textContent).toMatch(/lock|restic|unlock/i)
    })
  })

  describe('restic version display', () => {
    it('shows installed restic version from settings', async () => {
      vi.mocked(api.getSettings).mockResolvedValue(makeSettings({ restic_version: '0.17.3' }))
      renderWithProviders(<Settings />)
      await waitFor(() => expect(screen.getByText(/0\.17\.3/)).toBeInTheDocument())
    })

    it('shows "not detected" when restic_version is null', async () => {
      vi.mocked(api.getSettings).mockResolvedValue(makeSettings({ restic_version: null }))
      renderWithProviders(<Settings />)
      await waitFor(() =>
        expect(screen.getByText(/not detected|not installed|not found/i)).toBeInTheDocument()
      )
    })
  })

  describe('before the stored settings have loaded', () => {
    it('cannot save or edit placeholder values over the stored settings', async () => {
      // The form renders at once with placeholder state (every alert off).
      // Saving — or touching a control, which blocks the later sync — before
      // the GET resolves used to PUT those placeholders, silently turning
      // off failure and warning alerts.
      let resolveSettings: (value: AppSettings) => void = () => {}
      vi.mocked(api.getSettings).mockReturnValue(
        new Promise((resolve) => {
          resolveSettings = resolve
        })
      )
      renderWithProviders(<Settings />)

      const save = screen.getByRole('button', { name: /^save$/i })
      expect(save).toBeDisabled()
      expect(screen.getByRole('switch', { name: /failure/i })).toBeDisabled()
      expect(screen.getByLabelText(/timeout|default.*timeout/i)).toBeDisabled()
      expect(screen.getByLabelText(/keep.*runs|run history/i)).toBeDisabled()
      fireEvent.click(save)
      expect(api.updateSettings).not.toHaveBeenCalled()

      await act(async () => {
        resolveSettings(makeSettings())
      })
      await waitFor(() => expect(save).toBeEnabled())
      expect(screen.getByRole('switch', { name: /failure/i })).toBeEnabled()
      expect(screen.getByRole('switch', { name: /failure/i })).toBeChecked()
    })
  })

  describe('the restic release check', () => {
    it('is not repeated when Settings is opened again within the hour', async () => {
      const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
      vi.mocked(api.getSettings).mockResolvedValue(makeSettings())
      const tree = () => (
        <MemoryRouter>
          <QueryClientProvider client={qc}>
            <TooltipProvider>
              <Settings />
            </TooltipProvider>
          </QueryClientProvider>
        </MemoryRouter>
      )

      const first = render(tree())
      await waitFor(() => expect(api.checkResticUpdate).toHaveBeenCalledTimes(1))
      first.unmount()

      render(tree())
      await screen.findByRole('button', { name: /save/i })
      await act(async () => {
        await Promise.resolve()
      })
      expect(api.checkResticUpdate).toHaveBeenCalledTimes(1)
    })
  })

  describe('cache synchronization and dirty form safety', () => {
    it('does not clobber unsaved edits on background refetch and updates cache on save', async () => {
      const user = userEvent.setup()
      const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
      vi.mocked(api.getSettings).mockResolvedValue(makeSettings({ default_job_timeout_hours: 24 }))
      vi.mocked(api.updateSettings).mockResolvedValue(
        makeSettings({ default_job_timeout_hours: 36 })
      )

      render(
        <MemoryRouter>
          <QueryClientProvider client={qc}>
            <TooltipProvider>
              <Settings />
            </TooltipProvider>
          </QueryClientProvider>
        </MemoryRouter>
      )

      const timeoutInput = (await screen.findByLabelText(
        /timeout|default.*timeout/i
      )) as HTMLInputElement
      expect(timeoutInput.value).toBe('24')

      // User edits timeout to 36
      fireEvent.change(timeoutInput, { target: { value: '36' } })
      expect(timeoutInput.value).toBe('36')

      // Background refetch returns stale server value 24 — must NOT overwrite unsaved 36
      await act(async () => {
        await qc.refetchQueries({ queryKey: ['settings'] })
      })
      expect(timeoutInput.value).toBe('36')

      // Saving writes updated settings into the ['settings'] cache
      await user.click(screen.getByRole('button', { name: /save/i }))
      await waitFor(() =>
        expect(qc.getQueryData<AppSettings>(['settings'])?.default_job_timeout_hours).toBe(36)
      )
    })

    it('invalidates jobs and destinationUsage caches after renaming a destination', async () => {
      const user = userEvent.setup()
      const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
      const invalidateSpy = vi.spyOn(qc, 'invalidateQueries')

      render(
        <MemoryRouter>
          <QueryClientProvider client={qc}>
            <TooltipProvider>
              <Settings />
            </TooltipProvider>
          </QueryClientProvider>
        </MemoryRouter>
      )

      await waitFor(() => screen.getByLabelText('Current label'))
      await user.selectOptions(screen.getByLabelText('Current label'), 'main')
      await user.type(screen.getByLabelText('New label'), 'primary')
      await user.click(screen.getByRole('button', { name: /rename/i }))

      await waitFor(() => expect(api.renameDestination).toHaveBeenCalledWith('main', 'primary'))
      expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ['jobs'] })
      expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ['destinationUsage'] })
      expect(qc.getQueryData(['mounts', 'destinations'])).toEqual(['main', 'backup'])
    })
  })
})
