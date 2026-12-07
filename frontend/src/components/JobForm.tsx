import { Loader2 } from 'lucide-react'
import { useState } from 'react'
import type { BackupJob, JobCreatePayload } from '../lib/types'
import AppLink from './AppLink'
import BackupOptionsSection from './job-form/BackupOptionsSection'
import BasicSection from './job-form/BasicSection'
import { validateAndBuildJobPayload } from './job-form/jobFormValidation'
import RetentionSection from './job-form/RetentionSection'
import SubmittingDialog from './job-form/SubmittingDialog'
import ScheduleInput, { type ScheduleValue } from './ScheduleInput'
import { Button } from './ui/button'
import { TooltipProvider } from './ui/tooltip'

export interface JobFormProps {
  job?: BackupJob
  /**
   * Handles the submitted payload. When it returns a promise the form stays
   * in a working state until it settles, so the seconds the backend spends
   * creating the repository are visible instead of looking like a dead page.
   */
  onSubmit: (data: JobCreatePayload) => void | Promise<void>
  onCancel?: () => void
  conflictingJob?: { id: string; name: string }
  /** Source mount labels (from /api/mounts/sources). Populates the Source dropdown. */
  sourceMounts?: string[]
  /** Destination mount labels (from /api/mounts/destinations). Populates the Destination dropdown. */
  destinationMounts?: string[]
}

export default function JobForm({
  job,
  onSubmit,
  // Both call sites pass this, but the form never rendered a control for it —
  // so an opened create form had no way out except reloading the page.
  onCancel,
  conflictingJob,
  sourceMounts = [],
  destinationMounts = [],
}: JobFormProps) {
  // The repository is created (and encrypted) when the job is created, so
  // name, destination and password address it and are all locked once the job
  // exists — there is no "before the first run" window any more.
  const isEdit = !!job

  // Basic fields
  const [name, setName] = useState(job?.name ?? '')
  const [sourceLabel, setSourceLabel] = useState(job?.source_label ?? '')
  const [destinationLabel, setDestinationLabel] = useState(job?.destination_label ?? '')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [enabled, setEnabled] = useState(job?.enabled ?? true)
  const [schedule, setSchedule] = useState<ScheduleValue>({
    type: job?.schedule_type ?? 'interval',
    value: job?.schedule_value ?? '',
  })

  // Retention fields
  const [retentionExpanded, setRetentionExpanded] = useState(false)
  const [keepLast, setKeepLast] = useState(job?.retain_keep_last?.toString() ?? '')
  const [keepHourly, setKeepHourly] = useState(job?.retain_keep_hourly?.toString() ?? '')
  const [keepDaily, setKeepDaily] = useState(job?.retain_keep_daily?.toString() ?? '')
  const [keepWeekly, setKeepWeekly] = useState(job?.retain_keep_weekly?.toString() ?? '')
  const [keepMonthly, setKeepMonthly] = useState(job?.retain_keep_monthly?.toString() ?? '')
  const [keepYearly, setKeepYearly] = useState(job?.retain_keep_yearly?.toString() ?? '')
  const [keepWithin, setKeepWithin] = useState(job?.retain_keep_within ?? '')
  const [keepWithinHourly, setKeepWithinHourly] = useState(job?.retain_keep_within_hourly ?? '')
  const [keepWithinDaily, setKeepWithinDaily] = useState(job?.retain_keep_within_daily ?? '')
  const [keepWithinWeekly, setKeepWithinWeekly] = useState(job?.retain_keep_within_weekly ?? '')
  const [keepWithinMonthly, setKeepWithinMonthly] = useState(job?.retain_keep_within_monthly ?? '')
  const [keepWithinYearly, setKeepWithinYearly] = useState(job?.retain_keep_within_yearly ?? '')

  // Backup option fields
  const [excludePatterns, setExcludePatterns] = useState((job?.exclude_patterns ?? []).join('\n'))
  const [excludeIfPresent, setExcludeIfPresent] = useState(
    (job?.exclude_if_present ?? []).join('\n')
  )
  const [excludeCaches, setExcludeCaches] = useState(job?.exclude_caches ?? false)
  const [oneFileSystem, setOneFileSystem] = useState(job?.one_file_system ?? false)
  const [noScan, setNoScan] = useState(job?.no_scan ?? false)
  const [tagsText, setTagsText] = useState((job?.tags ?? []).join(', '))
  const [compression, setCompression] = useState<string>(job?.compression ?? '')
  const [packSizeText, setPackSizeText] = useState(job?.pack_size?.toString() ?? '')
  const [readConcurrencyText, setReadConcurrencyText] = useState(
    job?.read_concurrency?.toString() ?? ''
  )
  const [timeoutHoursText, setTimeoutHoursText] = useState(job?.timeout_hours?.toString() ?? '')

  // Error & in-flight state
  const [submitError, setSubmitError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  const originalSourceLabel = job?.source_label ?? null
  const sourceChanged = !!originalSourceLabel && sourceLabel !== originalSourceLabel

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    // A submit is already in flight — the button is disabled, but Enter in a
    // text field submits the form too.
    if (submitting) return
    setSubmitError(null)

    const result = validateAndBuildJobPayload({
      name,
      sourceLabel,
      destinationLabel,
      password,
      enabled,
      schedule,
      keepLast,
      keepHourly,
      keepDaily,
      keepWeekly,
      keepMonthly,
      keepYearly,
      keepWithin,
      keepWithinHourly,
      keepWithinDaily,
      keepWithinWeekly,
      keepWithinMonthly,
      keepWithinYearly,
      excludePatterns,
      excludeIfPresent,
      excludeCaches,
      oneFileSystem,
      noScan,
      tagsText,
      compression,
      packSizeText,
      readConcurrencyText,
      timeoutHoursText,
    })

    if (!result.ok) {
      setSubmitError(result.error)
      return
    }

    setSubmitting(true)
    try {
      await onSubmit(result.payload)
    } catch {
      // The caller owns error reporting — both call sites catch the API
      // failure themselves and render the message above the form. Swallowing
      // it here only avoids an unhandled rejection; the `finally` below is
      // what matters, so a failed create returns the form to a usable state
      // instead of leaving it stuck on "Creating…".
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <TooltipProvider>
      <form role="form" aria-label="Backup job form" onSubmit={handleSubmit} aria-busy={submitting}>
        {/* Everything sits in one fieldset so a submit in flight disables the
            whole form in a single place. The payload was captured when the
            request was sent, so anything typed while it is running would be
            silently discarded — the field must refuse the keystroke instead. */}
        <fieldset disabled={submitting} className="space-y-6">
          {/* Conflict banner */}
          {conflictingJob && (
            <div className="bg-warning/15 border border-warning/40 rounded-sm p-3 text-sm">
              <p>There is already a job using this source and destination.</p>
              <AppLink to={`/jobs/${conflictingJob.id}`} className="text-primary underline">
                {conflictingJob.name}
              </AppLink>
            </div>
          )}

          {/* Source change warning */}
          {sourceChanged && (
            <div className="bg-warning/15 border border-warning/40 rounded-sm p-3 text-sm">
              Changing the source label will redirect future backups to the new source path.
            </div>
          )}

          {/* Submit error */}
          {submitError && (
            <div className="bg-destructive/10 border border-destructive/30 rounded-sm p-3 text-sm text-destructive">
              {submitError}
            </div>
          )}

          <BasicSection
            isEdit={isEdit}
            name={name}
            onNameChange={setName}
            sourceLabel={sourceLabel}
            onSourceLabelChange={setSourceLabel}
            sourceMounts={sourceMounts}
            destinationLabel={destinationLabel}
            onDestinationLabelChange={setDestinationLabel}
            destinationMounts={destinationMounts}
            password={password}
            onPasswordChange={setPassword}
            showPassword={showPassword}
            onToggleShowPassword={() => setShowPassword((v) => !v)}
            enabled={enabled}
            onEnabledChange={setEnabled}
          />

          {/* Schedule section */}
          <section>
            <ScheduleInput value={schedule} onChange={setSchedule} />
          </section>

          <RetentionSection
            expanded={retentionExpanded}
            onToggleExpanded={() => setRetentionExpanded((v) => !v)}
            keepLast={keepLast}
            onKeepLastChange={setKeepLast}
            keepHourly={keepHourly}
            onKeepHourlyChange={setKeepHourly}
            keepDaily={keepDaily}
            onKeepDailyChange={setKeepDaily}
            keepWeekly={keepWeekly}
            onKeepWeeklyChange={setKeepWeekly}
            keepMonthly={keepMonthly}
            onKeepMonthlyChange={setKeepMonthly}
            keepYearly={keepYearly}
            onKeepYearlyChange={setKeepYearly}
            keepWithin={keepWithin}
            onKeepWithinChange={setKeepWithin}
            keepWithinHourly={keepWithinHourly}
            onKeepWithinHourlyChange={setKeepWithinHourly}
            keepWithinDaily={keepWithinDaily}
            onKeepWithinDailyChange={setKeepWithinDaily}
            keepWithinWeekly={keepWithinWeekly}
            onKeepWithinWeeklyChange={setKeepWithinWeekly}
            keepWithinMonthly={keepWithinMonthly}
            onKeepWithinMonthlyChange={setKeepWithinMonthly}
            keepWithinYearly={keepWithinYearly}
            onKeepWithinYearlyChange={setKeepWithinYearly}
          />

          <BackupOptionsSection
            excludePatterns={excludePatterns}
            onExcludePatternsChange={setExcludePatterns}
            excludeIfPresent={excludeIfPresent}
            onExcludeIfPresentChange={setExcludeIfPresent}
            excludeCaches={excludeCaches}
            onExcludeCachesChange={setExcludeCaches}
            oneFileSystem={oneFileSystem}
            onOneFileSystemChange={setOneFileSystem}
            noScan={noScan}
            onNoScanChange={setNoScan}
            tagsText={tagsText}
            onTagsTextChange={setTagsText}
            compression={compression}
            onCompressionChange={setCompression}
            packSizeText={packSizeText}
            onPackSizeTextChange={setPackSizeText}
            readConcurrencyText={readConcurrencyText}
            onReadConcurrencyTextChange={setReadConcurrencyText}
            timeoutHoursText={timeoutHoursText}
            onTimeoutHoursTextChange={setTimeoutHoursText}
          />

          <div className="flex flex-wrap items-center gap-2">
            <Button type="submit" size="lg">
              {submitting && <Loader2 className="animate-spin" aria-hidden="true" />}
              {submitting ? (isEdit ? 'Saving…' : 'Creating…') : isEdit ? 'Save' : 'Create'}
            </Button>
            {onCancel && (
              <Button type="button" variant="outline" size="lg" onClick={onCancel}>
                Cancel
              </Button>
            )}
          </div>
        </fieldset>
      </form>

      <SubmittingDialog open={submitting} isEdit={isEdit} />
    </TooltipProvider>
  )
}
