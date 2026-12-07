import { AlertTriangle, History } from 'lucide-react'
import type { BackupJob, Snapshot } from '../../lib/types'
import { parseApiError } from '../../lib/utils'
import EmptyState from '../EmptyState'
import { Card, CardContent } from '../ui/card'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '../ui/table'

export interface JobSnapshotsTabProps {
  job: Pick<BackupJob, 'destination_label' | 'name'>
  snapshots: Snapshot[]
  error: unknown
}

export default function JobSnapshotsTab({ job, snapshots, error }: JobSnapshotsTabProps) {
  return (
    <Card>
      <CardContent>
        {error ? (
          // Never render a failed listing as "no snapshots" — the repository
          // is created with the job, so a failure here means the drive is
          // detached, not that the backups are gone. Saying "none" would
          // invite the user to delete and recreate the job.
          <div className="flex items-start gap-2.5 rounded-lg border border-warning/40 bg-warning/10 p-3 text-sm">
            <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden="true" />
            <div className="space-y-1">
              <p>
                <strong>Could not list snapshots.</strong> The repository at{' '}
                <code className="font-mono">
                  /destinations/{job.destination_label}/{job.name}
                </code>{' '}
                is not reachable — check that the destination drive is mounted. Your snapshots are
                not affected by this.
              </p>
              <p className="text-xs text-muted-foreground">
                {parseApiError(error).message ?? 'The listing request failed.'}
              </p>
            </div>
          </div>
        ) : snapshots.length === 0 ? (
          <EmptyState
            icon={History}
            title="No snapshots yet."
            description="The repository is reachable but holds nothing yet — the first successful backup writes a snapshot here."
          />
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Snapshot</TableHead>
                <TableHead>Taken</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {snapshots.map((s) => (
                <TableRow key={s.snapshot_id}>
                  <TableCell className="font-mono">{s.snapshot_id.substring(0, 8)}</TableCell>
                  <TableCell className="tabular-nums">
                    {new Date(s.snapshot_time).toLocaleString()}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </CardContent>
    </Card>
  )
}
