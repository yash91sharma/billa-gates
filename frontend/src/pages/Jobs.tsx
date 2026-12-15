import { useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { HardDriveDownload, Play, Plus, Trash2 } from 'lucide-react'
import { Link, useNavigate } from 'react-router-dom'
import EmptyState from '../components/EmptyState'
import JobForm from '../components/JobForm'
import PageHeader from '../components/PageHeader'
import RunStatusBadge from '../components/RunStatusBadge'
import TableSkeleton from '../components/TableSkeleton'
import { Button } from '../components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '../components/ui/card'
import { Checkbox } from '../components/ui/checkbox'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '../components/ui/dialog'
import { Switch } from '../components/ui/switch'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '../components/ui/table'
import * as api from '../lib/api'
import { POLL_INTERVAL_MS, hasRunningJob } from '../lib/polling'
import { queryKeys } from '../lib/queryKeys'
import type { BackupJob } from '../lib/types'
import { getErrorStatus, parseApiError, type ConflictingJob } from '../lib/utils'

const COLUMN_COUNT = 7

export default function Jobs() {
  const navigate = useNavigate()
  const [jobToDelete, setJobToDelete] = useState<BackupJob | null>(null)
  const [deleteRepository, setDeleteRepository] = useState(false)
  const [deleteError, setDeleteError] = useState<string | null>(null)
  const [runError, setRunError] = useState<string | null>(null)
  const [toggleError, setToggleError] = useState<string | null>(null)
  const [deletePending, setDeletePending] = useState(false)
  // Refs, not state: a double-click delivers both clicks before a re-render,
  // so only a ref can see the first one. Same guard JobDetail uses.
  const runPendingRef = useRef(false)
  const deletePendingRef = useRef(false)
  const [showCreateForm, setShowCreateForm] = useState(false)
  const [createError, setCreateError] = useState<string | null>(null)
  const [createConflict, setCreateConflict] = useState<ConflictingJob | null>(null)

  const {
    data: jobs,
    error: jobsError,
    isPending,
    refetch,
  } = useQuery({
    queryKey: queryKeys.jobs,
    queryFn: api.listJobs,
    refetchOnWindowFocus: true,
    refetchInterval: (query) => (hasRunningJob(query.state.data ?? []) ? POLL_INTERVAL_MS : false),
  })

  // Mounts populate the Source/Destination dropdowns in the create form.
  // Fetched here (rather than inside JobForm) so the form stays a pure
  // presentation component and stays easy to test in isolation.
  const { data: sourceMounts } = useQuery({
    queryKey: queryKeys.mounts.sources,
    queryFn: api.listSourceMounts,
  })
  const { data: destinationMounts } = useQuery({
    queryKey: queryKeys.mounts.destinations,
    queryFn: api.listDestinationMounts,
  })

  if (jobsError) {
    return (
      <>
        <PageHeader title="Jobs" />
        <Card className="border border-destructive/30 bg-destructive/5">
          <CardContent className="text-destructive">Error: could not load jobs.</CardContent>
        </Card>
      </>
    )
  }

  async function handleRunNow(job: BackupJob) {
    if (runPendingRef.current) return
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

  async function handleToggleEnabled(job: BackupJob) {
    setToggleError(null)
    try {
      if (job.enabled) {
        await api.disableJob(job.id)
      } else {
        await api.enableJob(job.id)
      }
      refetch()
    } catch {
      // Swallowing this left the switch where it was with no word why, which
      // reads as a schedule that changed when it did not.
      setToggleError(`Could not ${job.enabled ? 'disable' : 'enable'} “${job.name}”.`)
    }
  }

  // Always reset the destructive checkbox when opening the dialog — a value
  // carried over from a previous job would delete a repository unasked.
  function openDeleteDialog(job: BackupJob) {
    setDeleteRepository(false)
    setJobToDelete(job)
  }

  async function handleConfirmDelete() {
    if (!jobToDelete || deletePendingRef.current) return
    deletePendingRef.current = true
    setDeletePending(true)
    setDeleteError(null)
    try {
      await api.deleteJob(jobToDelete.id, deleteRepository)
      setJobToDelete(null)
      setDeleteRepository(false)
      refetch()
    } catch (err: unknown) {
      const status = getErrorStatus(err)
      const detail = parseApiError(err).message
      setDeleteError(
        status === 409
          ? 'Cannot delete: a run is in progress for this job.'
          : status === 422 && detail
            ? `Error: ${detail}`
            : 'Error: failed to delete job.'
      )
      setJobToDelete(null)
      setDeleteRepository(false)
    } finally {
      deletePendingRef.current = false
      setDeletePending(false)
    }
  }

  return (
    <>
      <PageHeader
        title="Jobs"
        description="Every configured backup, its schedule, and how its last run went."
        actions={
          !showCreateForm && (
            <Button size="lg" onClick={() => setShowCreateForm(true)}>
              <Plus aria-hidden="true" />
              Create Job
            </Button>
          )
        }
      />

      {(runError || deleteError || toggleError) && (
        <div className="mb-4 space-y-2">
          {runError && (
            <p className="rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
              {runError}
            </p>
          )}
          {deleteError && (
            <p className="rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
              {deleteError}
            </p>
          )}
          {toggleError && (
            <p className="rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
              {toggleError}
            </p>
          )}
        </div>
      )}

      {showCreateForm ? (
        <Card>
          <CardHeader>
            <CardTitle>New backup job</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            {createError && (
              <div className="rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-sm text-destructive">
                {createError}
              </div>
            )}
            <JobForm
              sourceMounts={sourceMounts ?? []}
              destinationMounts={destinationMounts ?? []}
              conflictingJob={createConflict ?? undefined}
              onSubmit={async (data) => {
                setCreateError(null)
                setCreateConflict(null)
                try {
                  await api.createJob(data)
                  setShowCreateForm(false)
                  refetch()
                } catch (err: unknown) {
                  // Surface backend detail strings; the duplicate-job 409 nests
                  // an object, which parseApiError flattens (rendering it raw
                  // would crash React).
                  const { message, conflictingJob } = parseApiError(err)
                  setCreateError(message || 'Failed to create job.')
                  setCreateConflict(conflictingJob)
                }
              }}
              onCancel={() => {
                setCreateError(null)
                setCreateConflict(null)
                setShowCreateForm(false)
              }}
            />
          </CardContent>
        </Card>
      ) : (
        <Card>
          <CardContent>
            {isPending ? (
              <TableSkeleton columns={COLUMN_COUNT} />
            ) : jobs && jobs.length > 0 ? (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Name</TableHead>
                    <TableHead>Source → Dest</TableHead>
                    <TableHead>Schedule</TableHead>
                    <TableHead>Last Run</TableHead>
                    <TableHead>Next Run</TableHead>
                    <TableHead>Status</TableHead>
                    <TableHead className="text-right">Actions</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {jobs.map((job) => (
                    // `last_run` is the most recent run, so `running` here means
                    // this job is backing up right now.
                    <TableRow key={job.id} active={job.last_run?.status === 'running'}>
                      <TableCell className="font-medium">
                        <Link to={`/jobs/${job.id}`} className="text-primary hover:underline">
                          {job.name}
                        </Link>
                      </TableCell>
                      <TableCell className="text-muted-foreground">
                        <span className="text-foreground">{job.source_label}</span>
                        {' → '}
                        <span className="text-foreground">{job.destination_label}</span>
                      </TableCell>
                      <TableCell className="tabular-nums">{job.schedule_value}</TableCell>
                      <TableCell>
                        {job.last_run ? <RunStatusBadge status={job.last_run.status} /> : '—'}
                      </TableCell>
                      <TableCell className="tabular-nums whitespace-nowrap">
                        {job.next_run_time ? new Date(job.next_run_time).toLocaleString() : '—'}
                      </TableCell>
                      <TableCell>
                        <div className="flex items-center gap-2">
                          <Switch
                            checked={job.enabled}
                            onCheckedChange={() => handleToggleEnabled(job)}
                            aria-label="enabled"
                          />
                          <span className="text-muted-foreground">
                            {job.enabled ? 'Enabled' : 'Disabled'}
                          </span>
                        </div>
                      </TableCell>
                      <TableCell>
                        <div className="flex items-center justify-end gap-1">
                          <Button variant="ghost" size="sm" onClick={() => handleRunNow(job)}>
                            <Play aria-hidden="true" />
                            Run Now
                          </Button>
                          <Button
                            variant="ghost"
                            size="sm"
                            className="text-destructive hover:bg-destructive/10 hover:text-destructive"
                            onClick={() => openDeleteDialog(job)}
                          >
                            <Trash2 aria-hidden="true" />
                            Delete
                          </Button>
                        </div>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            ) : (
              <EmptyState
                icon={HardDriveDownload}
                title="No backup jobs configured yet"
                description="A job pairs a source mount with a destination repository and a schedule. Create one to start backing up."
                action={
                  <Button onClick={() => setShowCreateForm(true)}>
                    <Plus aria-hidden="true" />
                    Create Job
                  </Button>
                }
              />
            )}
          </CardContent>
        </Card>
      )}

      <Dialog
        open={jobToDelete !== null}
        onOpenChange={(open) => {
          if (!open) {
            setJobToDelete(null)
            setDeleteRepository(false)
          }
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Delete “{jobToDelete?.name}”?</DialogTitle>
            <DialogDescription>
              Are you sure you want to delete this job? This cannot be undone.
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-4 text-sm">
            <p className="text-muted-foreground">
              The backup repository is kept by default, so a new job named “{jobToDelete?.name}” on{' '}
              <code className="font-mono">{jobToDelete?.destination_label}</code> will continue its
              history.
            </p>
            <label className="flex items-start gap-2.5">
              <Checkbox
                className="mt-0.5"
                checked={deleteRepository}
                onCheckedChange={(checked) => setDeleteRepository(checked === true)}
              />
              <span>
                Also permanently delete the repository and all its snapshots at{' '}
                <code className="font-mono">
                  /destinations/{jobToDelete?.destination_label}/{jobToDelete?.name}
                </code>
                . <span className="text-destructive">This cannot be undone.</span>
              </span>
            </label>
          </div>

          <DialogFooter>
            <Button
              variant="outline"
              size="lg"
              onClick={() => {
                setJobToDelete(null)
                setDeleteRepository(false)
              }}
            >
              Cancel
            </Button>
            <Button
              size="lg"
              className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
              onClick={handleConfirmDelete}
              disabled={deletePending}
            >
              {deleteRepository ? 'Yes, Delete Job and Repository' : 'Yes, Delete'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}
