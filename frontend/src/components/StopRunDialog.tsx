import { Button } from './ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from './ui/dialog'

export interface StopRunDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  onConfirm: () => void
}

/**
 * Confirmation for cancelling a live run.
 *
 * This was a `window.confirm()`, which renders in the browser's own chrome,
 * cannot say anything in more than one flat line, and looks like the page has
 * been taken over by something else at the moment the user is deciding whether
 * to interrupt a backup.
 */
export function StopRunDialog({ open, onOpenChange, onConfirm }: StopRunDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Cancel this running backup?</DialogTitle>
          <DialogDescription>
            Data already uploaded is kept in the repository and reused by the next run, so nothing
            transferred so far is wasted. No snapshot is written for the cancelled run, and the
            schedule is unaffected.
          </DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <Button variant="outline" size="lg" onClick={() => onOpenChange(false)}>
            Keep running
          </Button>
          <Button
            size="lg"
            className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
            onClick={onConfirm}
          >
            Stop backup
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
