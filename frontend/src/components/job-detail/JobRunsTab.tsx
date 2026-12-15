import { History } from 'lucide-react'
import { Link } from 'react-router-dom'
import type { BackupRun } from '../../lib/types'
import { formatBytes, formatDuration } from '../../lib/utils'
import EmptyState from '../EmptyState'
import RunStatusBadge from '../RunStatusBadge'
import TriggeredByIcon from '../TriggeredByIcon'
import { Card, CardContent } from '../ui/card'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '../ui/table'

export default function JobRunsTab({ runs }: { runs: BackupRun[] }) {
  return (
    <Card>
      <CardContent className="space-y-3">
        <p className="text-xs text-muted-foreground">
          Run history is capped by the global "Keep last runs" setting (default 100). Older run
          records are deleted automatically after each run. Backup snapshots in the repo are not
          affected — those are governed by this job's Retention Policy.
        </p>
        {runs.length === 0 ? (
          <EmptyState
            icon={History}
            title="No runs yet"
            description="This job has not run. It will appear here on its next scheduled run, or as soon as you use Run Now."
          />
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Kind</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Retention</TableHead>
                <TableHead>Started</TableHead>
                <TableHead numeric>Duration</TableHead>
                <TableHead numeric>Total Size</TableHead>
                <TableHead numeric>Added</TableHead>
                <TableHead numeric>Files</TableHead>
                <TableHead>Snapshot</TableHead>
                <TableHead>Triggered By</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {runs.map((r) => (
                <TableRow key={r.id} active={r.status === 'running'}>
                  <TableCell className="capitalize">{r.kind}</TableCell>
                  <TableCell>
                    <Link to={`/runs/${r.id}`} className="hover:underline">
                      <RunStatusBadge status={r.status} />
                    </Link>
                  </TableCell>
                  {/* `restic forget` is the retention policy; when it fails
                    it keeps failing, so the pattern has to be visible
                    across the history rather than one run at a time. */}
                  <TableCell>
                    <RunStatusBadge status={r.prune_status} />
                  </TableCell>
                  <TableCell className="tabular-nums whitespace-nowrap">
                    {new Date(r.started_at).toLocaleString()}
                  </TableCell>
                  <TableCell numeric>
                    {r.duration_seconds != null ? formatDuration(r.duration_seconds) : '—'}
                  </TableCell>
                  <TableCell numeric>
                    {formatBytes(
                      r.kind === 'prune' ? r.prune_bytes_remaining : r.total_bytes_processed
                    )}
                  </TableCell>
                  <TableCell
                    numeric
                    title={
                      r.kind === 'prune' && r.prune_bytes_freed != null
                        ? `${formatBytes(r.prune_bytes_freed)} freed`
                        : undefined
                    }
                  >
                    {r.kind === 'prune'
                      ? r.prune_bytes_freed != null
                        ? r.prune_bytes_freed > 0
                          ? `−${formatBytes(r.prune_bytes_freed)}`
                          : formatBytes(0)
                        : '—'
                      : formatBytes(r.data_added_bytes)}
                  </TableCell>
                  <TableCell numeric className="whitespace-nowrap">
                    {r.files_new != null || r.files_changed != null || r.files_unmodified != null
                      ? `+${r.files_new ?? 0} / ~${r.files_changed ?? 0} / =${r.files_unmodified ?? 0}`
                      : '—'}
                  </TableCell>
                  <TableCell className="font-mono">
                    {r.snapshot_id ? r.snapshot_id.substring(0, 8) : '—'}
                  </TableCell>
                  <TableCell>
                    <TriggeredByIcon value={r.triggered_by} />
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
