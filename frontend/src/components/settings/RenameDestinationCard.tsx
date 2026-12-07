import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import * as api from '../../lib/api'
import { queryKeys } from '../../lib/queryKeys'
import { getErrorStatus } from '../../lib/utils'
import FieldLabel, { helpId } from '../FieldLabel'
import { Button } from '../ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '../ui/card'
import { Input } from '../ui/input'
import { SETTINGS_HELP } from './settingsHelp'

export interface RenameDestinationCardProps {
  destinations: string[] | undefined
}

export default function RenameDestinationCard({ destinations }: RenameDestinationCardProps) {
  const queryClient = useQueryClient()
  const [oldLabel, setOldLabel] = useState('')
  const [newLabel, setNewLabel] = useState('')
  const [renameResult, setRenameResult] = useState<string | null>(null)
  const [renameError, setRenameError] = useState<string | null>(null)
  // The long-form help is collapsed; the one line that stops the destructive
  // misreading ("it moves my data") is rendered unconditionally above it.
  const [renameHelpOpen, setRenameHelpOpen] = useState(false)

  async function handleRename() {
    setRenameResult(null)
    setRenameError(null)
    try {
      const result = await api.renameDestination(oldLabel, newLabel)
      const count = result.affected_jobs.length
      setRenameResult(`${count} job${count !== 1 ? 's' : ''} affected.`)
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.jobs }),
        queryClient.invalidateQueries({ queryKey: queryKeys.destinationUsage }),
      ])
    } catch (err: unknown) {
      const status = getErrorStatus(err)
      if (status === 409) {
        setRenameError('Destination already exists (conflict).')
      } else if (status === 422) {
        setRenameError('Invalid label (validation error).')
      } else if (status === 404) {
        setRenameError('Source not found: directory no longer exists.')
      } else {
        setRenameError('Failed to rename destination.')
      }
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle as="h2">Rename Destination</CardTitle>
      </CardHeader>
      <CardContent>
        {/* The action's name reads like a filesystem operation, which it is
          not — it only repoints job rows at another mount label. Anyone
          who reads it the other way loses nothing on disk but breaks every
          later run, so the correction is stated before the controls and
          cannot be collapsed away. */}
        <p className="text-sm text-muted-foreground max-w-prose">
          Points jobs at a different mount label under /destinations. It rewrites the label stored
          on each job and nothing on disk is touched — no folder is created, moved or copied for
          you.
        </p>
        <button
          type="button"
          aria-expanded={renameHelpOpen}
          aria-controls="rename-help"
          onClick={() => setRenameHelpOpen((open) => !open)}
          className="text-sm underline text-muted-foreground hover:text-foreground mt-1"
        >
          {renameHelpOpen ? 'Hide the details' : 'When should I use this?'}
        </button>
        {renameHelpOpen && (
          <div
            id="rename-help"
            className="mt-2 mb-3 border rounded p-3 text-sm max-w-prose space-y-3 bg-muted/40"
          >
            <div>
              <h3 className="font-semibold">What it does</h3>
              <ul className="list-disc pl-5 space-y-1">
                <li>
                  Rewrites the mount label stored on every job that points at the old one, so later
                  runs read and write under the new one.
                </li>
                <li>
                  Takes hold on each job&apos;s next run. Run history and snapshots already recorded
                  stay exactly as they are.
                </li>
                <li>
                  Covers every job on that mount at once — there is no per-job choice, and no way to
                  move only some of them.
                </li>
              </ul>
            </div>
            <div>
              <h3 className="font-semibold">What it does not do</h3>
              <ul className="list-disc pl-5 space-y-1">
                <li>
                  It creates, moves and renames nothing on disk. The old folder is left where it is,
                  untouched.
                </li>
                <li>
                  It copies no repository data. If the backups live somewhere else now, you move the
                  repository folder over <em>yourself</em>, before pressing the button —{' '}
                  <code>/destinations/&lt;old&gt;/&lt;job name&gt;</code> →{' '}
                  <code>/destinations/&lt;new&gt;/&lt;job name&gt;</code>.
                </li>
                <li>
                  It does not confirm a repository is really there. That surfaces on the next run,
                  which stops at the repository step rather than starting a fresh empty repository —
                  your snapshots are never silently discarded.
                </li>
                <li>
                  It changes neither a job&apos;s name nor its repository password. Those two stay
                  fixed for the life of the job.
                </li>
              </ul>
            </div>
            <div>
              <h3 className="font-semibold">When to use it</h3>
              <ul className="list-disc pl-5 space-y-1">
                <li>
                  The mount label itself changed — the drive is now mapped to /destinations/wd-4tb
                  where it used to be /destinations/main.
                </li>
                <li>
                  The repositories moved to another drive, which is mounted under a label of its
                  own.
                </li>
                <li>You simply want a tidier label than the one you picked back then.</li>
                <li>
                  In all three cases this is the only route: a destination addresses the repository,
                  so the job edit form keeps it fixed once the job is created.
                </li>
              </ul>
            </div>
            <div>
              <h3 className="font-semibold">Before you use it</h3>
              <ol className="list-decimal pl-5 space-y-1">
                <li>
                  Mount the new drive or folder at /destinations/&lt;new label&gt;. It has to be
                  there already, or the request is turned down.
                </li>
                <li>
                  Put the <code>.billa_gates_check</code> marker file at its root, or later runs
                  stop at the mount probe.
                </li>
                <li>Bring each job&apos;s repository folder across, as described above.</li>
                <li>
                  Pick a moment when no job on that mount is running — the request is turned down
                  while one is in flight.
                </li>
              </ol>
            </div>
          </div>
        )}
        <div className="mt-3 grid grid-cols-1 gap-4 sm:grid-cols-2">
          {destinations !== undefined && (
            <div>
              <FieldLabel htmlFor="old-label" help={SETTINGS_HELP.renameOldLabel} />
              <select
                id="old-label"
                value={oldLabel}
                onChange={(e) => setOldLabel(e.target.value)}
                aria-describedby={helpId('old-label')}
                className="h-8 w-full rounded-md border border-input bg-background px-2.5 text-sm"
              >
                <option value="">— select —</option>
                {destinations.map((d) => (
                  <option key={d} value={d}>
                    {d}
                  </option>
                ))}
              </select>
            </div>
          )}
          <div>
            <FieldLabel htmlFor="new-label" help={SETTINGS_HELP.renameNewLabel} />
            <Input
              id="new-label"
              type="text"
              value={newLabel}
              onChange={(e) => setNewLabel(e.target.value)}
              aria-describedby={helpId('new-label')}
            />
          </div>
        </div>
        <Button variant="outline" size="lg" className="mt-4" onClick={handleRename}>
          Rename
        </Button>
        {renameResult && (
          <p className="mt-2 text-sm text-success-subtle-foreground">{renameResult}</p>
        )}
        {renameError && <p className="mt-2 text-sm text-destructive">{renameError}</p>}
      </CardContent>
    </Card>
  )
}
