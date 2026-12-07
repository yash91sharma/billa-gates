import type { ResticUpdateCheck } from '../../lib/types'
import { Button } from '../ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '../ui/card'

export interface ResticVersionCardProps {
  installedVersion: string | null | undefined
  updateCheck: ResticUpdateCheck | undefined
  onCheckNow: () => void
}

export default function ResticVersionCard({
  installedVersion,
  updateCheck,
  onCheckNow,
}: ResticVersionCardProps) {
  let versionDisplay: string
  if (updateCheck) {
    if (updateCheck.update_available === true) {
      versionDisplay = `Update available! Latest: ${updateCheck.latest} (current: ${updateCheck.current})`
    } else if (updateCheck.update_available === false) {
      const installed = installedVersion ?? 'not detected'
      versionDisplay = `${installed} — up to date`
    } else {
      versionDisplay = 'Update check unavailable'
    }
  } else {
    const installed = installedVersion ?? 'not detected'
    versionDisplay = `restic ${installed}`
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle as="h2">Restic</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        <p className="text-sm">{versionDisplay}</p>
        <Button variant="outline" size="lg" onClick={onCheckNow}>
          Check Now
        </Button>
      </CardContent>
    </Card>
  )
}
