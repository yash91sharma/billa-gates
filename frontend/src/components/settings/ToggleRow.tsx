import type { ReactNode } from 'react'
import { helpId, labelId } from '../FieldLabel'
import { Switch } from '../ui/switch'

export interface ToggleRowProps {
  id: string
  checked: boolean
  onCheckedChange: (checked: boolean) => void
  label: ReactNode
  disabled?: boolean
}

/**
 * One setting, one switch, one row.
 *
 * These were native `<input type="checkbox">`, which is why the notification
 * block read as a form to fill in rather than a set of switches to flip. A
 * `<label for>` cannot name a Radix switch (it renders a button, which is not
 * a labelable element), so the row wires `aria-labelledby` to the label's id
 * instead — without it the control has no accessible name at all.
 */
export default function ToggleRow({
  id,
  checked,
  onCheckedChange,
  label,
  disabled = false,
}: ToggleRowProps) {
  return (
    <div className="flex items-center justify-between gap-4 px-3 py-2.5">
      {label}
      <Switch
        id={id}
        checked={checked}
        onCheckedChange={onCheckedChange}
        disabled={disabled}
        aria-labelledby={labelId(id)}
        aria-describedby={helpId(id)}
      />
    </div>
  )
}
