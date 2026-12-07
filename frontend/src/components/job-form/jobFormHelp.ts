import type { FieldHelp } from '../FieldLabel'

// Help text for every form field — kept in one place so labels, optional
// flags, descriptions, and examples are easy to read and update.
export const JOB_FORM_HELP = {
  name: {
    label: 'Name',
    description:
      'Names this job everywhere, and names its repository folder on the destination drive (/destinations/<destination>/<name>). Letters, numbers, spaces, dots and hyphens only. Cannot be changed later — pick a name you can remember, because recreating a job with the same name and destination is how you reconnect to an existing backup history.',
    example: 'Documents Daily',
  },
  source: {
    label: 'Source',
    description:
      'Mounted folder to back up. Sources come from /sources/<label> in docker-compose and are mounted read-only. The whole mount is backed up. IMPORTANT: it must contain a .billa_gates_check file at its root, or else the backup will fail.',
    example: 'documents',
  },
  destination: {
    label: 'Destination',
    description:
      'Where to store the restic repository. Permanent — the destination becomes part of the repo path on disk and cannot be changed later.',
    example: 'main',
  },
  password: {
    label: 'Password',
    description:
      'Encryption password for this job’s restic repository. Cannot be changed after a backup has written to the repository — use `restic key add/remove` to rotate.',
    example: 'a long, unique passphrase',
  },
  enabled: {
    label: 'Enabled',
    description:
      'When on, the scheduler runs this job on its schedule. Disabled jobs can still be run manually. Default: on.',
  },
  keepLast: {
    label: 'Keep Last',
    optional: true,
    description: 'Keep the N most recent snapshots regardless of age. Restic flag: --keep-last.',
    example: '5',
  },
  keepHourly: {
    label: 'Keep Hourly',
    optional: true,
    description:
      'Keep the most recent snapshot for each of the last N hours that contain a snapshot.',
    example: '24',
  },
  keepDaily: {
    label: 'Keep Daily',
    optional: true,
    description:
      'Keep the most recent snapshot for each of the last N days that contain a snapshot.',
    example: '7',
  },
  keepWeekly: {
    label: 'Keep Weekly',
    optional: true,
    description:
      'Keep the most recent snapshot for each of the last N weeks that contain a snapshot.',
    example: '4',
  },
  keepMonthly: {
    label: 'Keep Monthly',
    optional: true,
    description:
      'Keep the most recent snapshot for each of the last N months that contain a snapshot.',
    example: '12',
  },
  keepYearly: {
    label: 'Keep Yearly',
    optional: true,
    description:
      'Keep the most recent snapshot for each of the last N years that contain a snapshot.',
    example: '5',
  },
  keepWithin: {
    label: 'Keep Within',
    optional: true,
    description:
      'Keep every snapshot taken within this window. restic duration: one or more <number><unit> pairs using y, m, d, or h — weeks are not a unit, and a bare number is rejected.',
    example: '30d',
  },
  keepWithinHourly: {
    label: 'Keep Within Hourly',
    optional: true,
    description:
      'Keep one snapshot per hour for the snapshots within this window. Units: y, m, d, h.',
    example: '48h',
  },
  keepWithinDaily: {
    label: 'Keep Within Daily',
    optional: true,
    description:
      'Keep one snapshot per day for the snapshots within this window. Units: y, m, d, h.',
    example: '14d',
  },
  keepWithinWeekly: {
    label: 'Keep Within Weekly',
    optional: true,
    description:
      'Keep one snapshot per week for the snapshots within this window. Units: y, m, d, h — restic has no week unit, so express weeks in days (8 weeks = 56d).',
    example: '56d',
  },
  keepWithinMonthly: {
    label: 'Keep Within Monthly',
    optional: true,
    description:
      'Keep one snapshot per month for the snapshots within this window. Units: y, m, d, h.',
    example: '6m',
  },
  keepWithinYearly: {
    label: 'Keep Within Yearly',
    optional: true,
    description:
      'Keep one snapshot per year for the snapshots within this window. Units: y, m, d, h.',
    example: '2y',
  },
  excludePatterns: {
    label: 'Exclude patterns',
    optional: true,
    description: 'Glob patterns to skip. One per line.',
    example: 'node_modules/, *.tmp, .DS_Store',
  },
  excludeIfPresent: {
    label: 'Exclude if present',
    optional: true,
    description: 'Skip a directory when it contains a file with this name. One filename per line.',
    example: '.nobackup',
  },
  excludeCaches: {
    label: 'Exclude caches',
    optional: true,
    description:
      'Skip directories that contain a CACHEDIR.TAG file — the standard marker used by browsers, package managers, and build tools. Default: off.',
  },
  oneFileSystem: {
    label: 'One file system',
    optional: true,
    description:
      'Do not cross filesystem mount boundaries during backup. Useful when the source contains nested mounts you want to skip. Default: off.',
  },
  noScan: {
    label: 'No scan',
    optional: true,
    description:
      'Skip the pre-scan step that estimates the total size. The backup starts faster but no progress percentage is shown. Default: off.',
  },
  tags: {
    label: 'Tags',
    optional: true,
    description:
      'Labels attached to each snapshot — useful for filtering with `restic snapshots --tag`. Comma-separated.',
    example: 'daily, important',
  },
  compression: {
    label: 'Compression',
    optional: true,
    description:
      'Options: off | fastest | auto | better | max — zstd levels, weakest to strongest. `auto` compresses compressible data and is what you want unless you have a reason. `fastest` trades ratio for speed on a slow CPU; `better` and `max` spend more CPU for a smaller repo. `off` disables compression entirely. Default: auto.',
    example: 'auto',
  },
  packSize: {
    label: 'Pack size (MiB)',
    optional: true,
    description:
      'Internal pack file size in MiB. Increase for large repos to reduce the destination file count. restic accepts 4–128 MiB and fails the backup outside that range. Default: 16 MiB (leave blank).',
    example: '64',
  },
  readConcurrency: {
    label: 'Read concurrency',
    optional: true,
    description:
      'Number of source files read in parallel. Must be 1 or more. Default: restic’s automatic value (leave blank).',
    example: '2',
  },
  timeoutHours: {
    label: 'Timeout (hours)',
    optional: true,
    description:
      'Maximum hours the backup may run before it is killed and marked failed. Between 1 and 168 (one week). Default: the global value from Settings (leave blank).',
    example: '12',
  },
} satisfies Record<string, FieldHelp>

// The same surface the `Input` primitive renders (components/ui/input.tsx),
// applied as a class because this form drives ~30 native inputs, selects and
// textareas — several of which stay native on purpose (the source and
// destination pickers are real `<select>`s so the browser's own picker shows
// up on a phone). Keeping one string in step with the primitive is what stops
// the form drifting into its own visual language, as it had.
export const JOB_FORM_INPUT_CLS =
  'h-8 w-full min-w-0 rounded-lg border border-input bg-transparent px-2.5 py-1 text-sm transition-colors outline-none placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 disabled:cursor-not-allowed disabled:opacity-50'
