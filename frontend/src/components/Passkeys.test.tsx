import { beforeEach, describe, expect, it, vi } from 'vitest'
import Passkeys from './Passkeys'
import * as api from '../lib/api'
import * as passkeyLib from '../lib/passkeys'
import { act, renderWithProviders, screen, userEvent, waitFor } from '../test/utils'

vi.mock('../lib/api')
vi.mock('../lib/passkeys', async () => {
  const actual = await vi.importActual<typeof import('../lib/passkeys')>('../lib/passkeys')
  return {
    ...actual,
    usePasskeySupported: vi.fn(() => true),
    createBrowserPasskey: vi.fn(),
    syncAcceptedPasskeys: vi.fn().mockResolvedValue(undefined),
    signalUnknownPasskey: vi.fn().mockResolvedValue(undefined),
  }
})

describe('Passkeys component', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    window.localStorage.clear()
    vi.mocked(passkeyLib.usePasskeySupported).mockReturnValue(true)
  })

  it('lists saved passkeys, registers a new passkey, and removes one', async () => {
    vi.mocked(api.getPasskeys).mockResolvedValue({
      rp_id: 'bg.example.com',
      user_id: 'userHandle123456789012',
      passkeys: [
        {
          id: 1,
          credential_id: 'credIdExisting',
          label: 'Pixel 10 Pro',
          rp_id: 'bg.example.com',
          backed_up: true,
          created_at: '2026-12-01T10:00:00Z',
          last_used_at: null,
        },
      ],
    })
    vi.mocked(api.passkeyRegisterBegin).mockResolvedValue({
      rp: { id: 'bg.example.com', name: 'Billa-Gates' },
      user: { id: 'userHandle123456789012', name: 'admin', displayName: 'Billa-Gates Admin' },
      challenge: 'challenge1234',
      pubKeyCredParams: [{ type: 'public-key', alg: -7 }],
      timeout: 60000,
      excludeCredentials: [],
      authenticatorSelection: {
        residentKey: 'required',
        requireResidentKey: true,
        userVerification: 'required',
      },
      attestation: 'none',
    })
    vi.mocked(passkeyLib.createBrowserPasskey).mockResolvedValue({
      id: 'newCredId1234',
      rawId: 'newCredId1234',
      type: 'public-key',
      response: {
        clientDataJSON: 'cdj',
        attestationObject: 'ao',
      },
    })
    vi.mocked(api.passkeyRegisterFinish).mockResolvedValue({
      id: 2,
      credential_id: 'newCredId1234',
      label: 'MacBook Touch ID',
      rp_id: 'bg.example.com',
      backed_up: true,
      created_at: '2026-12-03T10:00:00Z',
      last_used_at: null,
    })
    vi.mocked(api.deletePasskey).mockResolvedValue(undefined)

    const user = userEvent.setup()
    renderWithProviders(<Passkeys />)

    await waitFor(() => {
      expect(screen.getByText('Pixel 10 Pro')).toBeInTheDocument()
    })
    expect(screen.getByText('Synced')).toBeInTheDocument()

    const nameInput = screen.getByLabelText(/passkey name/i)
    await user.clear(nameInput)
    await user.type(nameInput, 'MacBook Touch ID')
    await user.click(screen.getByRole('button', { name: /add passkey/i }))

    await waitFor(() => {
      expect(api.passkeyRegisterFinish).toHaveBeenCalledWith(
        'MacBook Touch ID',
        expect.objectContaining({ id: 'newCredId1234' })
      )
    })
    expect(passkeyLib.isDevicePasskeyPreferred()).toBe(true)

    const autoPromptSwitch = screen.getByRole('switch', {
      name: /prompt automatically on this device/i,
    })
    expect(autoPromptSwitch).toBeChecked()
    await user.click(autoPromptSwitch)
    expect(autoPromptSwitch).not.toBeChecked()
    expect(passkeyLib.isDevicePasskeyPreferred()).toBe(false)

    await user.click(screen.getByRole('button', { name: /remove/i }))
    await waitFor(() => {
      expect(api.deletePasskey).toHaveBeenCalledWith(1)
    })
  })

  it('ignores rapid double-click on Remove while deletePasskey is in flight', async () => {
    vi.mocked(api.getPasskeys).mockResolvedValue({
      rp_id: 'bg.example.com',
      user_id: 'userHandle123456789012',
      passkeys: [
        {
          id: 7,
          credential_id: 'credIdExisting',
          label: 'Pixel 10 Pro',
          rp_id: 'bg.example.com',
          backed_up: true,
          created_at: '2026-12-01T10:00:00Z',
          last_used_at: null,
        },
      ],
    })
    let resolveDelete!: () => void
    vi.mocked(api.deletePasskey).mockImplementation(
      () => new Promise<void>((res) => (resolveDelete = res))
    )

    const user = userEvent.setup()
    renderWithProviders(<Passkeys />)
    const removeBtn = await screen.findByRole('button', { name: /remove pixel 10 pro/i })

    await user.click(removeBtn)
    await user.click(removeBtn)
    expect(api.deletePasskey).toHaveBeenCalledTimes(1)

    await act(async () => {
      resolveDelete()
      await Promise.resolve()
    })
  })
})
