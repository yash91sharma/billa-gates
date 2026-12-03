import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  PasskeyCancelledError,
  createBrowserPasskey,
  defaultDeviceLabel,
  getBrowserPasskey,
  isValidBase64Url,
  signalUnknownPasskey,
  syncAcceptedPasskeys,
} from './passkeys'

describe('passkeys helpers', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
  })

  it('validates unpadded base64url strings', () => {
    expect(isValidBase64Url('abcDEF012_-')).toBe(true)
    expect(isValidBase64Url('')).toBe(false)
    expect(isValidBase64Url('bad+char=')).toBe(false)
    expect(isValidBase64Url('a')).toBe(false) // len % 4 === 1
  })

  it('derives a sensible default device label', () => {
    expect(defaultDeviceLabel('Mozilla/5.0 (Linux; Android 15; Pixel 10 Pro)')).toBe('Android')
    expect(defaultDeviceLabel('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)')).toBe('macOS')
    expect(defaultDeviceLabel('Mozilla/5.0 (iPhone; CPU iPhone OS 18_0)')).toBe('iPhone')
    expect(defaultDeviceLabel('Mozilla/5.0 (Windows NT 10.0; Win64)')).toBe('Windows')
    expect(defaultDeviceLabel('Unknown')).toBe('This device')
  })

  it('converts NotAllowedError into PasskeyCancelledError on create and get', async () => {
    const parseCreate = vi.fn().mockReturnValue({ challenge: new ArrayBuffer(8) })
    const parseReq = vi.fn().mockReturnValue({ challenge: new ArrayBuffer(8) })
    vi.stubGlobal('PublicKeyCredential', {
      parseCreationOptionsFromJSON: parseCreate,
      parseRequestOptionsFromJSON: parseReq,
    })
    Object.defineProperty(navigator, 'credentials', {
      configurable: true,
      value: {
        create: vi
          .fn()
          .mockRejectedValue(Object.assign(new Error('cancel'), { name: 'NotAllowedError' })),
        get: vi.fn().mockRejectedValue(Object.assign(new Error('cancel'), { name: 'AbortError' })),
      },
    })

    await expect(
      createBrowserPasskey({
        rp: { id: 'bg.example.com', name: 'Billa-Gates' },
        user: { id: 'uid', name: 'admin', displayName: 'Billa-Gates Admin' },
        challenge: 'ch',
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
    ).rejects.toBeInstanceOf(PasskeyCancelledError)

    await expect(
      getBrowserPasskey({
        challenge: 'ch',
        timeout: 60000,
        rpId: 'bg.example.com',
        allowCredentials: [],
        userVerification: 'required',
      })
    ).rejects.toBeInstanceOf(PasskeyCancelledError)

    vi.unstubAllGlobals()
  })

  it('calls WebAuthn Signal API when supported', async () => {
    const signalAll = vi.fn().mockResolvedValue(undefined)
    const signalUnknown = vi.fn().mockResolvedValue(undefined)
    vi.stubGlobal('PublicKeyCredential', {
      signalAllAcceptedCredentials: signalAll,
      signalUnknownCredential: signalUnknown,
    })

    await syncAcceptedPasskeys('bg.example.com', 'validUserId1234', ['credId1234'])
    expect(signalAll).toHaveBeenCalledWith({
      rpId: 'bg.example.com',
      userId: 'validUserId1234',
      allAcceptedCredentialIds: ['credId1234'],
    })

    await signalUnknownPasskey('bg.example.com', 'credId1234')
    expect(signalUnknown).toHaveBeenCalledWith({
      rpId: 'bg.example.com',
      credentialId: 'credId1234',
    })

    vi.unstubAllGlobals()
  })
})
