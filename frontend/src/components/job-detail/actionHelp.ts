// Hover/focus help for the header actions. Each one says what the action does
// *and* what it changes for this job's repository — the labels alone don't
// distinguish "forget" from "prune", or a read-only check from a write.
export const ACTION_HELP = {
  runNow:
    'Starts a backup of this job immediately, on top of its schedule. Writes a new snapshot to this job’s repository, then applies the retention policy. The schedule and next run time are unchanged.',
  stop: 'Cancels the run in progress. Data already uploaded stays in the repository and is reused by the next run, but no snapshot is written for the cancelled run. The schedule is unaffected.',
  prune:
    'Runs restic prune: deletes the data behind forgotten snapshots and is the only thing that frees space on the destination drive — retention alone just drops snapshot references. Heavy on disk and I/O, can take a long time, and no other run for this job can start until it finishes.',
  check:
    'Runs restic check to verify this job’s repository is complete and consistent. Read-only — nothing is backed up, changed or deleted. Subset and full modes also re-read pack data and can take a long time.',
  edit: 'Opens this job’s settings — schedule, retention, excludes and restic options. Name, destination and repository password are permanent: together they address the repository that already holds your snapshots.',
  editDisabled:
    'A run is in progress. Stop it before editing — the backup reads this job’s settings mid-run, so the server rejects changes until it finishes.',
  cancelEdit:
    'Closes the edit form and discards any unsaved changes. The job keeps its current settings.',
  unlock:
    'Removes every restic lock from this job’s repository — including the ones restic refuses to clear on its own, which is what a run killed mid-write leaves behind when every later run then fails with "repository is already locked". Only this job’s repository is touched, and snapshots and their data are not. The result lists the locks that were actually removed.',
  unlockDisabled:
    'Unavailable while this job has a run in progress or an integrity check still finishing — that run holds the lock, and removing a live lock risks corrupting the repository.',
} as const
