import type { FieldHelp } from '../FieldLabel'

export const SETTINGS_HELP = {
  notifyOnStart: {
    label: 'Notify on start',
    description:
      'Send a message when a backup run begins — useful to confirm scheduled jobs are firing.',
  },
  notifyOnSuccess: {
    // The visible label keeps a split-span layout to stay invisible to broad
    // getByText regexes used elsewhere in the page tests.
    label: 'Notify on success',
    description: 'Send a message when a backup completes cleanly without any failures.',
  },
  notifyOnFailure: {
    label: 'Notify on failure',
    description: 'Send a message when a backup ends in a failure.',
  },
  notifyOnWarning: {
    label: 'Notify on warning',
    description:
      'Send a message when a backup completes with partial results (restic exit code 3).',
  },
  notifyOnVerification: {
    label: 'Notify on verification',
    description:
      'Also send a message for restic check / repository verification results, not only for the backup itself.',
  },
  defaultTimeout: {
    label: 'Default timeout hours',
    description:
      'Maximum wall time for a single backup run before the runner aborts it. Each job can override this on its own form.',
    example: '24',
  },
  keepLastRuns: {
    label: 'Keep last runs (per job)',
    description:
      'Older run records past this count are removed from the database after every run. Restic snapshots are never touched by this — only the run history.',
    example: '100',
  },
  autoUnlock: {
    label: 'Auto-clear stale restic locks before each backup',
    description:
      'Runs restic unlock at the start of every backup so a lock left behind by an abrupt termination (OOM, container restart) does not block all future runs.',
  },
  renameOldLabel: {
    label: 'Current label',
    description:
      'The mount label the jobs point at today. Only labels mounted right now are listed, so a drive that has already been unplugged does not appear here.',
  },
  renameNewLabel: {
    label: 'New label',
    description:
      'The mount label those jobs should point at from now on. It has to be mounted under /destinations, and must be one folder name — no slashes.',
    example: 'wd-4tb',
  },
} satisfies Record<string, FieldHelp>
