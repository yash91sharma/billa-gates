import type { FormEvent } from 'react'
import type { CheckMode } from '../../lib/types'
import { Button } from '../ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '../ui/dialog'

export interface IntegrityCheckDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  checkMode: CheckMode
  onCheckModeChange: (mode: CheckMode) => void
  checkSubsetPercent: string
  onCheckSubsetPercentChange: (value: string) => void
  checkTimeoutHours: string
  onCheckTimeoutHoursChange: (value: string) => void
  checkError: string | null
  onSubmit: (e: FormEvent) => void
}

export default function IntegrityCheckDialog({
  open,
  onOpenChange,
  checkMode,
  onCheckModeChange,
  checkSubsetPercent,
  onCheckSubsetPercentChange,
  checkTimeoutHours,
  onCheckTimeoutHoursChange,
  checkError,
  onSubmit,
}: IntegrityCheckDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Trigger Integrity Check</DialogTitle>
          <DialogDescription>
            Verify the structural consistency and completeness of your backup repository.
          </DialogDescription>
        </DialogHeader>

        {checkError && (
          <div className="bg-destructive/10 border border-destructive/30 rounded-sm p-3 text-sm text-destructive">
            {checkError}
          </div>
        )}

        <form onSubmit={onSubmit} className="space-y-4">
          <div className="space-y-1">
            <label
              htmlFor="modal-check-mode"
              className="text-xs font-semibold text-muted-foreground block"
            >
              Check Mode
            </label>
            <select
              id="modal-check-mode"
              value={checkMode}
              onChange={(e) => onCheckModeChange(e.target.value as CheckMode)}
              className="h-8 w-full rounded-md border border-input bg-background px-2.5 text-sm focus-visible:border-ring"
            >
              <option value="structural">Structural</option>
              <option value="subset">Subset</option>
              <option value="full">Full</option>
            </select>
          </div>

          {checkMode === 'subset' && (
            <div className="space-y-1">
              <label
                htmlFor="modal-check-subset-percent"
                className="text-xs font-semibold text-muted-foreground block"
              >
                Subset Percent
              </label>
              <input
                id="modal-check-subset-percent"
                type="number"
                min={1}
                max={100}
                value={checkSubsetPercent}
                onChange={(e) => onCheckSubsetPercentChange(e.target.value)}
                className="h-8 w-full rounded-md border border-input bg-background px-2.5 text-sm focus-visible:border-ring"
                required
              />
            </div>
          )}

          <div className="space-y-1">
            <label
              htmlFor="modal-check-timeout-hours"
              className="text-xs font-semibold text-muted-foreground block"
            >
              Check Timeout (hours)
            </label>
            <input
              id="modal-check-timeout-hours"
              type="number"
              min={1}
              max={168}
              value={checkTimeoutHours}
              onChange={(e) => onCheckTimeoutHoursChange(e.target.value)}
              placeholder="24"
              className="h-8 w-full rounded-md border border-input bg-background px-2.5 text-sm focus-visible:border-ring"
            />
          </div>

          <DialogFooter className="mt-4 border-t pt-4">
            <Button type="button" variant="outline" size="lg" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" size="lg">
              Run Check
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
