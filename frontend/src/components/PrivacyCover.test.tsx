import { describe, expect, it } from 'vitest'
import PrivacyCover from './PrivacyCover'
import { renderWithProviders, screen } from '../test/utils'

describe('PrivacyCover', () => {
  it('renders an opaque full-screen cover with the Billa-Gates brand', () => {
    renderWithProviders(<PrivacyCover />)
    const cover = screen.getByTestId('privacy-cover')
    expect(cover).toBeInTheDocument()
    expect(screen.getByText('Billa-Gates')).toBeInTheDocument()
  })
})
