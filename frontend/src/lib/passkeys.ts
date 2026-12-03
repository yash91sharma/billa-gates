// Browser WebAuthn passkey helpers: feature detection, native create/get
// ceremonies via webauthn-polyfills, and WebAuthn Signal API synchronization.
import 'webauthn-polyfills'

import { useEffect, useState } from 'react'
import type {
  AuthenticationCredentialIn,
  PasskeyLoginOptions,
  PasskeyRegisterOptions,
  RegistrationCredentialIn,
} from './types'

interface SignalPublicKeyCredential {
  signalAllAcceptedCredentials?: (options: {
    rpId: string
    userId: string
    allAcceptedCredentialIds: string[]
  }) => Promise<void>
  signalUnknownCredential?: (options: { rpId: string; credentialId: string }) => Promise<void>
}

export class PasskeyCancelledError extends Error {
  constructor() {
    super('Passkey prompt was cancelled.')
    this.name = 'PasskeyCancelledError'
  }
}

const BASE64URL_RE = /^[A-Za-z0-9_-]+$/
const DEVICE_PASSKEY_KEY = 'billa_gates_passkey_device'

export function isDevicePasskeyPreferred(): boolean {
  try {
    return typeof window !== 'undefined' && window.localStorage.getItem(DEVICE_PASSKEY_KEY) === '1'
  } catch {
    return false
  }
}

export function setDevicePasskeyPreferred(enabled: boolean): void {
  try {
    if (typeof window === 'undefined') return
    if (enabled) {
      window.localStorage.setItem(DEVICE_PASSKEY_KEY, '1')
    } else {
      window.localStorage.removeItem(DEVICE_PASSKEY_KEY)
    }
  } catch {
    // Ignore storage errors in restricted/private browser contexts.
  }
}

export function isValidBase64Url(value: string): boolean {
  return value.length > 0 && value.length % 4 !== 1 && BASE64URL_RE.test(value)
}

export function defaultDeviceLabel(userAgent?: string): string {
  const ua = userAgent ?? (typeof navigator !== 'undefined' ? navigator.userAgent : '')
  if (/android/i.test(ua)) return 'Android'
  if (/iphone/i.test(ua)) return 'iPhone'
  if (/ipad/i.test(ua)) return 'iPad'
  if (/macintosh|mac os x/i.test(ua)) return 'macOS'
  if (/windows/i.test(ua)) return 'Windows'
  if (/linux/i.test(ua)) return 'Linux'
  return 'This device'
}

export async function isPasskeySupported(): Promise<boolean> {
  if (
    typeof window === 'undefined' ||
    !('PublicKeyCredential' in window) ||
    !('credentials' in navigator) ||
    typeof navigator.credentials.create !== 'function' ||
    typeof navigator.credentials.get !== 'function' ||
    typeof PublicKeyCredential.parseCreationOptionsFromJSON !== 'function' ||
    typeof PublicKeyCredential.parseRequestOptionsFromJSON !== 'function'
  ) {
    return false
  }
  if (typeof PublicKeyCredential.getClientCapabilities === 'function') {
    try {
      await PublicKeyCredential.getClientCapabilities()
    } catch {
      return false
    }
  }
  return true
}

export function usePasskeySupported(): boolean | undefined {
  const [supported, setSupported] = useState<boolean | undefined>(undefined)
  useEffect(() => {
    let active = true
    void isPasskeySupported().then((result) => {
      if (active) setSupported(result)
    })
    return () => {
      active = false
    }
  }, [])
  return supported
}

function errorName(error: unknown): string {
  if (
    typeof error === 'object' &&
    error !== null &&
    'name' in error &&
    typeof error.name === 'string'
  ) {
    return error.name
  }
  return ''
}

export async function createBrowserPasskey(
  options: PasskeyRegisterOptions
): Promise<RegistrationCredentialIn> {
  const publicKey = PublicKeyCredential.parseCreationOptionsFromJSON(
    options as unknown as PublicKeyCredentialCreationOptionsJSON
  )
  let credential: Credential | null
  try {
    credential = await navigator.credentials.create({ publicKey })
  } catch (error) {
    const name = errorName(error)
    if (name === 'NotAllowedError' || name === 'AbortError') {
      throw new PasskeyCancelledError()
    }
    if (name === 'InvalidStateError') {
      throw new Error('This device already has a passkey for Billa-Gates.')
    }
    if (name === 'SecurityError') {
      throw new Error('Passkeys need HTTPS (or localhost) and a domain name.')
    }
    throw new Error('Could not create the passkey.')
  }
  if (!credential) {
    throw new Error('Could not create the passkey.')
  }
  return (credential as PublicKeyCredential).toJSON() as unknown as RegistrationCredentialIn
}

export async function getBrowserPasskey(
  options: PasskeyLoginOptions,
  opts?: { signal?: AbortSignal }
): Promise<AuthenticationCredentialIn> {
  const publicKey = PublicKeyCredential.parseRequestOptionsFromJSON(
    options as unknown as PublicKeyCredentialRequestOptionsJSON
  )
  let credential: Credential | null
  try {
    credential = await navigator.credentials.get({
      publicKey,
      ...(opts?.signal ? { signal: opts.signal } : {}),
    })
  } catch (error) {
    const name = errorName(error)
    if (name === 'NotAllowedError' || name === 'AbortError') {
      throw new PasskeyCancelledError()
    }
    if (name === 'SecurityError') {
      throw new Error('Passkeys need HTTPS (or localhost) and a domain name.')
    }
    throw new Error('Could not read the passkey.')
  }
  if (!credential) {
    throw new Error('Could not read the passkey.')
  }
  return (credential as PublicKeyCredential).toJSON() as unknown as AuthenticationCredentialIn
}

function signalApi(): SignalPublicKeyCredential | null {
  if (typeof window === 'undefined' || !('PublicKeyCredential' in window)) {
    return null
  }
  return PublicKeyCredential as unknown as SignalPublicKeyCredential
}

export async function syncAcceptedPasskeys(
  rpId: string | null,
  userId: string,
  credentialIds: string[]
): Promise<void> {
  const api = signalApi()
  if (!api?.signalAllAcceptedCredentials || !rpId) return
  if (!isValidBase64Url(userId) || !credentialIds.every(isValidBase64Url)) {
    console.warn('SignalAllAcceptedCredentials skipped: invalid Base64URL ID.')
    return
  }
  try {
    await api.signalAllAcceptedCredentials({
      rpId,
      userId,
      allAcceptedCredentialIds: credentialIds,
    })
  } catch (error) {
    console.warn('SignalAllAcceptedCredentials warning:', error)
  }
}

export async function signalUnknownPasskey(rpId: string, credentialId: string): Promise<void> {
  const api = signalApi()
  if (!api?.signalUnknownCredential) return
  if (!rpId || !isValidBase64Url(credentialId)) {
    console.warn('SignalUnknownCredential skipped: invalid rpId or credentialId.')
    return
  }
  try {
    await api.signalUnknownCredential({ rpId, credentialId })
  } catch (error) {
    console.warn('SignalUnknownCredential warning:', error)
  }
}
