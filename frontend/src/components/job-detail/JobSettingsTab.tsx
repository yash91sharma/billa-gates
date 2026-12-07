import type { BackupJob } from '../../lib/types'
import { Card, CardContent } from '../ui/card'

export default function JobSettingsTab({
  job,
}: {
  job: Pick<BackupJob, 'source_label' | 'destination_label' | 'schedule_value'>
}) {
  return (
    <Card>
      <CardContent>
        <dl className="grid grid-cols-1 gap-x-6 gap-y-4 sm:grid-cols-3">
          <div>
            <dt className="text-xs text-muted-foreground">Source</dt>
            <dd className="text-sm">{job.source_label}</dd>
          </div>
          <div>
            <dt className="text-xs text-muted-foreground">Destination</dt>
            <dd className="text-sm">{job.destination_label}</dd>
          </div>
          <div>
            <dt className="text-xs text-muted-foreground">Schedule</dt>
            <dd className="text-sm tabular-nums">{job.schedule_value}</dd>
          </div>
        </dl>
      </CardContent>
    </Card>
  )
}
