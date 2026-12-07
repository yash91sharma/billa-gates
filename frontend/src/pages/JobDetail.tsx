import { useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, KeyRound, Pencil, Play, ShieldCheck, Square, Trash2, X } from 'lucide-react'
import { useNavigate, useParams } from 'react-router-dom'
import ActionTooltip from '../components/ActionTooltip'
import JobForm from '../components/JobForm'
import PageHeader from '../components/PageHeader'
import RefreshCountdown from '../components/RefreshCountdown'
import RestoreCard from '../components/RestoreCard'
import { StopRunDialog } from '../components/StopRunDialog'
import { ACTION_HELP } from '../components/job-detail/actionHelp'
import IntegrityCheckDialog from '../components/job-detail/IntegrityCheckDialog'
import JobCommandsTab from '../components/job-detail/JobCommandsTab'
import JobRunsTab from '../components/job-detail/JobRunsTab'
import JobSettingsTab from '../components/job-detail/JobSettingsTab'
import JobSnapshotsTab from '../components/job-detail/JobSnapshotsTab'
import UnlockReport from '../components/job-detail/UnlockReport'
import { Button } from '../components/ui/button'
import { Card, CardContent } from '../components/ui/card'
import { Skeleton } from '../components/ui/skeleton'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '../components/ui/tabs'
import { TooltipProvider } from '../components/ui/tooltip'
import * as api from '../lib/api'
import { POLL_INTERVAL_MS, hasActiveRun } from '../lib/polling'
import { queryKeys } from '../lib/queryKeys'
import type { CheckMode, Snapshot, UnlockResult } from '../lib/types'
import { getErrorStatus, parseApiError, parseOptionalInt, type ConflictingJob } from '../lib/utils'

type Tab = 'runs' | 'snapshots' | 'commands' | 'settings'

/** The newest snapshot by time, not by position: the restore card sizes the
 *  target folder from it. */
function newestSnapshot(snapshots: Snapshot[] | undefined): Snapshot | undefined {
  return snapshots?.reduce<Snapshot | undefined>(
    (newest, s) =>
      !newest || Date.parse(s.snapshot_time) > Date.parse(newest.snapshot_time) ? s : newest,
    undefined
  )
}

export default function JobDetail() {
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [tab, setTab] = useState<Tab>('runs')
  const [runError, setRunError] = useState<string | null>(null)
  const [pruneError, setPruneError] = useState<string | null>(null)
  const [unlockResult, setUnlockResult] = useState<UnlockResult | null>(null)
  const [unlockError, setUnlockError] = useState<string | null>(null)
  const [isEditing, setIsEditing] = useState(false)
  const [editError, setEditError] = useState<string | null>(null)
  const [editConflict, setEditConflict] = useState<ConflictingJob | null>(null)
  const [isCheckModalOpen, setIsCheckModalOpen] = useState(false)
  const [stopOpen, setStopOpen] = useState(false)
  const [checkMode, setCheckMode] = useState<CheckMode>('structural')
  const [checkSubsetPercent, setCheckSubsetPercent] = useState('5')
  const [checkTimeoutHours, setCheckTimeoutHours] = useState('')
  const [checkError, setCheckError] = useState<string | null>(null)

  const runPendingRef = useRef(false)
  const prunePendingRef = useRef(false)
  const unlockPendingRef = useRef(false)
  const checkPendingRef = useRef(false)

  const { data: job, error: jobError } = useQuery({
    queryKey: queryKeys.job(id),
    queryFn: () => api.getJob(id ?? ''),
  })

  const {
    data: runs,
    dataUpdatedAt: runsUpdatedAt,
    isFetching: runsFetching,
  } = useQuery({
    queryKey: queryKeys.jobRuns(id),
    queryFn: () => api.getJobRuns(id ?? ''),
    refetchInterval: (q) => (hasActiveRun(q.state.data ?? []) ? POLL_INTERVAL_MS : false),
  })

  const { data: snapshots, error: snapshotsError } = useQuery({
    queryKey: queryKeys.jobSnapshots(id),
    queryFn: () => api.getJobSnapshots(id ?? ''),
  })

  // The exact restic commands a run of this job issues, rendered by the
  // backend from the same builders the runner execs. Re-fetched (never
  // re-derived here) so an edit is reflected the moment it is saved.
  const { data: commands, error: commandsError } = useQuery({
    queryKey: queryKeys.jobCommands(id),
    queryFn: () => api.getJobCommands(id ?? ''),
  })

  // How to restore by hand, also rendered by the backend: shell-quoted
  // commands and placeholders, printed verbatim by RestoreCard.
  const { data: restoreInstructions, error: restoreError } = useQuery({
    queryKey: queryKeys.jobRestore(id),
    queryFn: () => api.getRestoreInstructions(id ?? ''),
  })

  // Mounts feed the source/destination dropdowns in the edit form. Fetched
  // unconditionally so the data is ready the moment the user clicks Edit.
  const { data: sourceMounts } = useQuery({
    queryKey: queryKeys.mounts.sources,
    queryFn: api.listSourceMounts,
  })
  const { data: destinationMounts } = useQuery({
    queryKey: queryKeys.mounts.destinations,
    queryFn: api.listDestinationMounts,
  })

  // "Refresh" means the page, not just the query that polls: the snapshot list,
  // the command preview and the restore instructions are fetched once on mount
  // and never again, so a button that only reloaded the run list would leave
  // them stale while claiming the page was current. A mutation rather than bare refetches
  // because `isPending` then covers the whole round trip — invalidateQueries
  // awaits the refetch it triggers. The mount lists are deliberately left out:
  // they feed the edit form's dropdowns and cannot change while a job runs.
  const refresh = useMutation({
    mutationFn: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.job(id) }),
        queryClient.invalidateQueries({ queryKey: queryKeys.jobRuns(id) }),
        queryClient.invalidateQueries({ queryKey: queryKeys.jobSnapshots(id) }),
        queryClient.invalidateQueries({ queryKey: queryKeys.jobCommands(id) }),
        queryClient.invalidateQueries({ queryKey: queryKeys.jobRestore(id) }),
      ]),
  })

  if (jobError) {
    const status = getErrorStatus(jobError)
    return (
      <>
        <PageHeader title="Job" breadcrumb={[{ label: 'Jobs', to: '/jobs' }]} />
        <Card className="border border-destructive/30 bg-destructive/5">
          <CardContent className="text-destructive">
            {status === 404 ? 'Job not found (404).' : 'Error: could not load job.'}
          </CardContent>
        </Card>
      </>
    )
  }

  // The page used to render nothing until the job landed, which showed a blank
  // white frame on every navigation into a job.
  if (!job) return <JobDetailSkeleton />

  const unlockDisabled = runs === undefined || hasActiveRun(runs)

  // First in-flight run (sequential per job — there can be at most one).
  const activeRun = runs?.find((r) => r.status === 'running')

  // Kept clickable while already editing so the form can still be closed.
  const editDisabled = !!activeRun && !isEditing

  // The same predicate the query above polls on, so the countdown cannot claim
  // an update that is not coming.
  const pollIntervalMs = hasActiveRun(runs ?? []) ? POLL_INTERVAL_MS : null

  async function handleRunNow() {
    if (!job || runPendingRef.current) return
    runPendingRef.current = true
    setRunError(null)
    try {
      const result = await api.triggerRun(job.id)
      navigate(`/runs/${result.run_id}`)
    } catch (err: unknown) {
      const status = getErrorStatus(err)
      if (status === 409) {
        setRunError('A run is already in progress for this job.')
      } else {
        setRunError('Failed to trigger run.')
      }
    } finally {
      runPendingRef.current = false
    }
  }

  async function handlePruneNow() {
    if (!job || prunePendingRef.current) return
    prunePendingRef.current = true
    setPruneError(null)
    try {
      const result = await api.triggerPrune(job.id)
      navigate(`/runs/${result.run_id}`)
    } catch (err: unknown) {
      const status = getErrorStatus(err)
      if (status === 409) {
        setPruneError('A run is already in progress for this job.')
      } else {
        setPruneError('Failed to trigger prune.')
      }
    } finally {
      prunePendingRef.current = false
    }
  }

  async function handleConfirmStop() {
    setStopOpen(false)
    if (!activeRun) return
    try {
      await api.cancelRun(activeRun.id)
      await queryClient.invalidateQueries({ queryKey: queryKeys.jobRuns(id) })
    } catch {
      // Polling will reconcile; ignore (409 if run just finished, etc).
    }
  }

  async function handleUnlock() {
    if (!job || unlockPendingRef.current) return
    unlockPendingRef.current = true
    setUnlockError(null)
    setUnlockResult(null)
    try {
      setUnlockResult(await api.unlockJob(job.id))
    } catch (err) {
      // The server's reason is the useful half here — an unreachable
      // destination and a refused removal need different actions from the
      // operator, and "failed to unlock" tells them apart from neither.
      setUnlockError(parseApiError(err).message ?? 'Failed to unlock repository.')
    } finally {
      unlockPendingRef.current = false
    }
  }

  async function handleCheckSubmit(e: React.FormEvent) {
    e.preventDefault()
    if (!job || checkPendingRef.current) return
    checkPendingRef.current = true
    setCheckError(null)
    try {
      const result = await api.triggerCheck(job.id, {
        check_mode: checkMode,
        check_subset_percent: checkMode === 'subset' ? parseOptionalInt(checkSubsetPercent) : null,
        timeout_hours: parseOptionalInt(checkTimeoutHours),
      })
      setIsCheckModalOpen(false)
      navigate(`/runs/${result.run_id}`)
    } catch (err: unknown) {
      const status = getErrorStatus(err)
      if (status === 409) {
        setCheckError('A run is already in progress for this job.')
      } else {
        const { message } = parseApiError(err)
        setCheckError(message || 'Failed to trigger integrity check.')
      }
    } finally {
      checkPendingRef.current = false
    }
  }

  return (
    <TooltipProvider>
      <div className="space-y-4">
        <PageHeader
          breadcrumb={[{ label: 'Jobs', to: '/jobs' }]}
          title={job.name}
          status={
            <span
              className={`inline-flex items-center rounded-sm px-2 py-0.5 text-xs font-medium ${
                job.enabled
                  ? 'bg-success-subtle text-success-subtle-foreground'
                  : 'bg-neutral-subtle text-neutral-subtle-foreground'
              }`}
            >
              {job.enabled ? 'Enabled' : 'Disabled'}
            </span>
          }
          actions={
            <>
              <ActionTooltip content={ACTION_HELP.runNow}>
                <Button size="lg" onClick={handleRunNow}>
                  <Play aria-hidden="true" />
                  Run Now
                </Button>
              </ActionTooltip>
              {activeRun && (
                <ActionTooltip content={ACTION_HELP.stop}>
                  <Button
                    variant="outline"
                    size="lg"
                    className="border-destructive/40 text-destructive hover:bg-destructive/10 hover:text-destructive"
                    onClick={() => setStopOpen(true)}
                  >
                    <Square aria-hidden="true" />
                    Stop
                  </Button>
                </ActionTooltip>
              )}
              <ActionTooltip content={ACTION_HELP.prune}>
                <Button variant="outline" size="lg" onClick={handlePruneNow}>
                  <Trash2 aria-hidden="true" />
                  Prune Old Files
                </Button>
              </ActionTooltip>
              <ActionTooltip content={ACTION_HELP.check}>
                <Button
                  variant="outline"
                  size="lg"
                  onClick={() => {
                    setCheckError(null)
                    setIsCheckModalOpen(true)
                  }}
                >
                  <ShieldCheck aria-hidden="true" />
                  Integrity Check
                </Button>
              </ActionTooltip>
              <ActionTooltip
                content={
                  editDisabled
                    ? ACTION_HELP.editDisabled
                    : isEditing
                      ? ACTION_HELP.cancelEdit
                      : ACTION_HELP.edit
                }
                disabled={editDisabled}
              >
                <Button
                  variant="outline"
                  size="lg"
                  onClick={() => {
                    setEditError(null)
                    setEditConflict(null)
                    setIsEditing((v) => !v)
                  }}
                  aria-pressed={isEditing}
                  // A live run reads job fields mid-pipeline and the backend rejects
                  // PUT with 409 — don't offer an edit that can only fail. The run
                  // must be stopped first. (Kept clickable while already editing so
                  // the form can still be closed.)
                  disabled={editDisabled}
                >
                  {isEditing ? <X aria-hidden="true" /> : <Pencil aria-hidden="true" />}
                  {isEditing ? 'Cancel Edit' : 'Edit'}
                </Button>
              </ActionTooltip>
              <ActionTooltip
                content={unlockDisabled ? ACTION_HELP.unlockDisabled : ACTION_HELP.unlock}
                disabled={unlockDisabled}
              >
                <Button
                  variant="outline"
                  size="lg"
                  onClick={handleUnlock}
                  disabled={unlockDisabled}
                >
                  <KeyRound aria-hidden="true" />
                  Unlock
                </Button>
              </ActionTooltip>
            </>
          }
        />

        <RefreshCountdown
          updatedAt={runsUpdatedAt}
          intervalMs={pollIntervalMs}
          isFetching={runsFetching}
          isRefreshing={refresh.isPending}
          onRefresh={() => refresh.mutate()}
        />

        {runError && <p className="text-sm text-destructive">{runError}</p>}
        {pruneError && <p className="text-sm text-destructive">{pruneError}</p>}
        {unlockResult && <UnlockReport result={unlockResult} />}
        {unlockError && <p className="text-sm text-destructive">{unlockError}</p>}

        <div className="flex items-start gap-2.5 rounded-lg border border-warning/40 bg-warning/10 p-3 text-xs">
          <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden="true" />
          <span>
            <strong>Notice on Disk Space:</strong> Restic retention policies (forgetting snapshots)
            only remove snapshot metadata reference points. They <strong>do not</strong>{' '}
            automatically free physical disk space. To reclaim physical space and avoid silent disk
            space accumulation, you must click the <strong>Prune Old Files</strong> button above.
            Pruning is not scheduled or automated to avoid performance impact.
          </span>
        </div>

        {isEditing && (
          <div className="space-y-3 border-t border-b border-border py-4">
            {editError && (
              <div className="bg-destructive/10 border border-destructive/30 rounded-sm p-3 text-sm text-destructive">
                {editError}
              </div>
            )}
            <JobForm
              job={job}
              sourceMounts={sourceMounts ?? []}
              destinationMounts={destinationMounts ?? []}
              conflictingJob={editConflict ?? undefined}
              onSubmit={async (data) => {
                setEditError(null)
                setEditConflict(null)
                try {
                  await api.updateJob(job.id, data)
                  // Pull a fresh copy so the header + tabs + restore card reflect the change.
                  await Promise.all([
                    queryClient.invalidateQueries({ queryKey: queryKeys.job(id) }),
                    // The command preview and restore instructions are built from
                    // the job's own fields, so stale caches would keep showing
                    // the old excludes, retention, or source path.
                    queryClient.invalidateQueries({ queryKey: queryKeys.jobCommands(id) }),
                    queryClient.invalidateQueries({ queryKey: queryKeys.jobRestore(id) }),
                  ])
                  setIsEditing(false)
                } catch (err: unknown) {
                  // The duplicate-job 409 nests an object in detail; parseApiError
                  // flattens it (rendering it raw would crash React).
                  const { message, conflictingJob } = parseApiError(err)
                  setEditError(message || 'Failed to save changes.')
                  setEditConflict(conflictingJob)
                }
              }}
              onCancel={() => {
                setEditError(null)
                setEditConflict(null)
                setIsEditing(false)
              }}
            />
          </div>
        )}

        <Tabs value={tab} onValueChange={(v) => setTab(v as Tab)}>
          {/* The rule runs the full width; the tabs sit at its left end rather
              than stretching to fill it, so four short labels don't end up a
              screen apart. */}
          <div className="border-b border-border">
            <TabsList variant="line" className="w-fit justify-start">
              <TabsTrigger value="runs" className="flex-none px-3">
                Runs
              </TabsTrigger>
              <TabsTrigger value="snapshots" className="flex-none px-3">
                Snapshots
              </TabsTrigger>
              <TabsTrigger value="commands" className="flex-none px-3">
                Commands
              </TabsTrigger>
              <TabsTrigger value="settings" className="flex-none px-3">
                Settings
              </TabsTrigger>
            </TabsList>
          </div>

          <TabsContent value="runs">
            <JobRunsTab runs={runs ?? []} />
          </TabsContent>

          <TabsContent value="snapshots">
            <JobSnapshotsTab job={job} snapshots={snapshots ?? []} error={snapshotsError} />
          </TabsContent>

          <TabsContent value="commands">
            <JobCommandsTab commands={commands ?? []} error={commandsError} />
          </TabsContent>

          <TabsContent value="settings">
            <JobSettingsTab job={job} />
          </TabsContent>
        </Tabs>

        <RestoreCard
          instructions={restoreInstructions}
          error={restoreError}
          latestSnapshotBytes={newestSnapshot(snapshots)?.size_bytes}
        />

        <IntegrityCheckDialog
          open={isCheckModalOpen}
          onOpenChange={setIsCheckModalOpen}
          checkMode={checkMode}
          onCheckModeChange={setCheckMode}
          checkSubsetPercent={checkSubsetPercent}
          onCheckSubsetPercentChange={setCheckSubsetPercent}
          checkTimeoutHours={checkTimeoutHours}
          onCheckTimeoutHoursChange={setCheckTimeoutHours}
          checkError={checkError}
          onSubmit={handleCheckSubmit}
        />

        <StopRunDialog open={stopOpen} onOpenChange={setStopOpen} onConfirm={handleConfirmStop} />
      </div>
    </TooltipProvider>
  )
}

/**
 * Shown while the job itself is loading. Mirrors the real page's shape — a
 * header band, an action row, and a table — so the layout doesn't jump when
 * the data arrives.
 */
function JobDetailSkeleton() {
  return (
    <div className="space-y-4">
      <PageHeader title="Job" breadcrumb={[{ label: 'Jobs', to: '/jobs' }]} />
      <Card>
        <CardContent className="space-y-3">
          <Skeleton className="h-4 w-48" />
          {Array.from({ length: 4 }).map((_, i) => (
            <Skeleton key={i} className="h-8 w-full" />
          ))}
        </CardContent>
      </Card>
    </div>
  )
}
