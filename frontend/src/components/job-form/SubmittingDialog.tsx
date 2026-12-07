import { Loader2 } from 'lucide-react'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '../ui/dialog'

export interface SubmittingDialogProps {
  open: boolean
  isEdit: boolean
}

/**
 * Working modal shown while a create or save request is in flight.
 *
 * The request is already on its way and the form is frozen behind it, so the
 * dialog is deliberately undismissable: there is nothing to go back to until
 * the backend answers.
 */
export default function SubmittingDialog({ open, isEdit }: SubmittingDialogProps) {
  return (
    <Dialog open={open}>
      <DialogContent
        showCloseButton={false}
        onEscapeKeyDown={(e) => e.preventDefault()}
        onInteractOutside={(e) => e.preventDefault()}
        aria-busy="true"
      >
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
            {isEdit ? 'Saving changes…' : 'Creating job…'}
          </DialogTitle>
          <DialogDescription>
            {isEdit
              ? 'Applying the changes to this job and its schedule. This usually takes a moment — please keep this page open.'
              : 'Checking the source and destination are mounted, then setting up the restic repository on the destination drive. This can take a few seconds — please keep this page open.'}
          </DialogDescription>
        </DialogHeader>
      </DialogContent>
    </Dialog>
  )
}
