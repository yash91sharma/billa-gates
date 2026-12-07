/**
 * Central TanStack Query key factory.
 *
 * Keeping every key in one module prevents silent cache drift across pages
 * (such as Settings and Jobs reading the same endpoint under different keys).
 */
export const queryKeys = {
  jobs: ['jobs'] as const,
  job: (id: string | undefined) => ['job', id] as const,
  jobRuns: (id: string | undefined) => ['jobRuns', id] as const,
  jobSnapshots: (id: string | undefined) => ['jobSnapshots', id] as const,
  jobCommands: (id: string | undefined) => ['jobCommands', id] as const,
  jobRestore: (id: string | undefined) => ['jobRestore', id] as const,
  recentRuns: ['recentRuns'] as const,
  run: (id: string | undefined) => ['run', id] as const,
  health: ['health'] as const,
  settings: ['settings'] as const,
  resticUpdate: ['resticUpdate'] as const,
  mounts: {
    sources: ['mounts', 'sources'] as const,
    destinations: ['mounts', 'destinations'] as const,
  },
  destinationUsage: ['destinationUsage'] as const,
  authState: ['authState'] as const,
  passkeys: ['passkeys'] as const,
  pushState: ['pushState'] as const,
} as const
