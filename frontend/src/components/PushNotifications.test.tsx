import { beforeEach, describe, expect, it, vi } from 'vitest'
import PushNotifications from './PushNotifications'
import * as api from '../lib/api'
import * as pushLib from '../lib/push'
import { act, renderWithProviders, screen, userEvent, waitFor } from '../test/utils'

vi.mock('../lib/api')
vi.mock('../lib/push', async () => {
  const actual = await vi.importActual<typeof import('../lib/push')>('../lib/push')
  return {
    ...actual,
    isPushSupported: vi.fn(() => true),
    getCurrentPushSubscription: vi.fn(async () => null),
    subscribeBrowserPush: vi.fn(),
    unsubscribeBrowserPush: vi.fn(async () => undefined),
    sha256Hex: vi.fn(async (s: string) => `hash-${s}`),
  }
})

describe('PushNotifications', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(pushLib.isPushSupported).mockReturnValue(true)
    vi.mocked(pushLib.getCurrentPushSubscription).mockResolvedValue(null)
  })

  it('enables notifications on this device, shows This device badge, sends test, and removes', async () => {
    vi.mocked(api.getPushState).mockResolvedValue({
      vapid_public_key: 'BTestVapidKey',
      subscriptions: [
        {
          id: 1,
          endpoint_hash: 'hash-https://fcm.googleapis.com/fcm/send/dev1',
          label: 'Pixel 10 Pro',
          created_at: '2026-12-03T10:00:00Z',
        },
      ],
    })
    vi.mocked(pushLib.subscribeBrowserPush).mockResolvedValue({
      endpoint: 'https://fcm.googleapis.com/fcm/send/dev2',
      keys: { p256dh: 'p256', auth: 'auth' },
    })
    vi.mocked(api.addPushSubscription).mockResolvedValue({
      id: 2,
      endpoint_hash: 'hash-https://fcm.googleapis.com/fcm/send/dev2',
      label: 'MacBook',
      created_at: '2026-12-03T11:00:00Z',
    })
    vi.mocked(api.sendTestPush).mockResolvedValue(undefined)
    vi.mocked(api.deletePushSubscription).mockResolvedValue(undefined)

    const user = userEvent.setup()
    renderWithProviders(<PushNotifications />)

    await waitFor(() => {
      expect(screen.getByText('Pixel 10 Pro')).toBeInTheDocument()
    })

    const input = screen.getByLabelText(/device name/i)
    await user.clear(input)
    await user.type(input, 'MacBook')
    await user.click(screen.getByRole('button', { name: /enable on this device/i }))

    await waitFor(() => {
      expect(api.addPushSubscription).toHaveBeenCalledWith(
        expect.objectContaining({ label: 'MacBook' })
      )
    })

    await user.click(screen.getByRole('button', { name: /send test notification/i }))
    await waitFor(() => {
      expect(screen.getByText(/delivered/i)).toBeInTheDocument()
    })

    await user.click(screen.getByRole('button', { name: /remove pixel 10 pro/i }))
    await waitFor(() => {
      expect(api.deletePushSubscription).toHaveBeenCalledWith(1)
    })
  })

  it('ignores rapid double-click on Remove while deletePushSubscription is in flight', async () => {
    vi.mocked(api.getPushState).mockResolvedValue({
      vapid_public_key: 'BTestVapidKey',
      subscriptions: [
        {
          id: 9,
          endpoint_hash: 'hash-dev9',
          label: 'Pixel 10 Pro',
          created_at: '2026-12-03T10:00:00Z',
        },
      ],
    })
    let resolveDelete!: () => void
    vi.mocked(api.deletePushSubscription).mockImplementation(
      () => new Promise<void>((res) => (resolveDelete = res))
    )

    const user = userEvent.setup()
    renderWithProviders(<PushNotifications />)
    const removeBtn = await screen.findByRole('button', { name: /remove pixel 10 pro/i })

    await user.click(removeBtn)
    await user.click(removeBtn)
    expect(api.deletePushSubscription).toHaveBeenCalledTimes(1)

    await act(async () => {
      resolveDelete()
      await Promise.resolve()
    })
  })
})
