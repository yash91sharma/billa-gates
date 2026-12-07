import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import FieldLabel, { HelpIcon, helpId, labelId } from './FieldLabel'
import { TooltipProvider } from './ui/tooltip'

function wrap(ui: React.ReactElement) {
  return render(<TooltipProvider>{ui}</TooltipProvider>)
}

describe('FieldLabel', () => {
  it('derives deterministic help and label IDs', () => {
    expect(helpId('job-name')).toBe('job-name-help')
    expect(labelId('job-name')).toBe('job-name-label')
  })

  it('renders block label with optional chip, trigger button, and sr-only description + example', () => {
    wrap(
      <FieldLabel
        htmlFor="pack-size"
        help={{
          label: 'Pack size',
          optional: true,
          description: 'Internal pack file size in MiB.',
          example: '64',
        }}
      />
    )

    const label = screen.getByText('Pack size')
    expect(label).toHaveAttribute('for', 'pack-size')
    expect(label).toHaveAttribute('id', 'pack-size-label')
    expect(screen.getByText('(optional)')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'More info' })).toBeInTheDocument()

    const srHelp = document.getElementById('pack-size-help')
    expect(srHelp?.textContent).toBe('Internal pack file size in MiB. Example: 64')
    expect(label.parentElement).toHaveClass('mb-1')
  })

  it('omits optional chip and bottom margin for inline variant', () => {
    wrap(
      <FieldLabel
        htmlFor="job-enabled"
        variant="inline"
        help={{
          label: 'Enabled',
          description: 'Runs on schedule.',
        }}
      />
    )

    const label = screen.getByText('Enabled')
    expect(label.parentElement).not.toHaveClass('mb-1')
    expect(screen.queryByText('(optional)')).not.toBeInTheDocument()
    expect(document.getElementById('job-enabled-help')?.textContent).toBe('Runs on schedule.')
  })

  it('renders HelpIcon standalone with sr-only text', () => {
    wrap(<HelpIcon htmlFor="custom" help={{ label: 'Custom', description: 'Helpful details.' }} />)
    expect(screen.getByRole('button', { name: 'More info' })).toBeInTheDocument()
    expect(document.getElementById('custom-help')?.textContent).toBe('Helpful details.')
  })
})
