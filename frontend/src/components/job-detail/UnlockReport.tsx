import type { LockInfo, UnlockResult } from '../../lib/types'

function formatLockAge(seconds: number): string {
  if (seconds < 60) return `${seconds}s`
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m`
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h`
  return `${Math.floor(seconds / 86400)}d`
}

/** One lock, in the terms that decide what the operator does next: whether it
 *  blocked everything or only writers, who held it, and how old it was. */
function LockLine({ lock }: { lock: LockInfo }) {
  const held = [
    lock.pid != null ? `PID ${lock.pid}` : null,
    lock.hostname ? `on ${lock.hostname}` : null,
  ]
    .filter(Boolean)
    .join(' ')
  return (
    <li className="font-mono text-xs">
      <span className="font-semibold">{lock.short_id}</span>
      {lock.exclusive != null && <> · {lock.exclusive ? 'exclusive' : 'shared'}</>}
      {held && <> · held by {held}</>}
      {lock.age_seconds != null && <> · {formatLockAge(lock.age_seconds)} old</>}
    </li>
  )
}

/** What Unlock did, taken from the lock listings the server made on both sides
 *  of the removal.
 *
 * Never phrased from the fact that the request succeeded: `restic unlock`
 * exits 0 whether it removed every lock or none of them, so a page that
 * reports "unlocked" on a 200 tells an operator their repository is usable at
 * the exact moment it is not. The three outcomes are visually distinct on
 * purpose — locks removed, nothing there to remove, and locks that survived —
 * because only the last one means the job is still stuck.
 */
export default function UnlockReport({ result }: { result: UnlockResult }) {
  const { removed, remaining } = result
  return (
    <div className="space-y-2">
      {removed.length > 0 ? (
        <div className="rounded-lg border border-success/30 bg-success-subtle px-3 py-2 text-sm text-success-subtle-foreground">
          <p>
            Removed {removed.length} lock{removed.length === 1 ? '' : 's'}:
          </p>
          <ul className="mt-1 space-y-0.5">
            {removed.map((lock) => (
              <LockLine key={lock.id} lock={lock} />
            ))}
          </ul>
        </div>
      ) : (
        remaining.length === 0 && (
          <p className="rounded-lg border border-border bg-muted px-3 py-2 text-sm text-muted-foreground">
            No locks were present on this repository — nothing to remove.
          </p>
        )
      )}
      {remaining.length > 0 && (
        <div className="rounded-lg border border-warning/40 bg-warning/10 px-3 py-2 text-sm">
          <p>
            {remaining.length} lock{remaining.length === 1 ? '' : 's'} could not be removed. Another
            process may be using this repository — check that no restic command is running against
            it, then try again.
          </p>
          <ul className="mt-1 space-y-0.5">
            {remaining.map((lock) => (
              <LockLine key={lock.id} lock={lock} />
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}
