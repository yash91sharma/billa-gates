import { useCallback, useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { useLocation, useNavigate } from 'react-router-dom'
import * as api from './api'
import { clearTabToken, getTabToken, safeReturnPath } from './auth'

const KEEPALIVE_THROTTLE_MS = 60_000
const IDLE_CHECK_INTERVAL_MS = 15_000
const DEFAULT_IDLE_TIMEOUT_SECONDS = 300
const ACTIVITY_EVENTS = ['pointerdown', 'keydown', 'wheel', 'touchstart', 'scroll'] as const

export interface SessionLockOptions {
  idleTimeoutSeconds?: number
}

/**
 * Enforce per-tab idle timeout, activity-driven keepalive, privacy cover while
 * hidden, bfcache resume checks, and best-effort pagehide logout.
 *
 * Intentionally does NOT lock on `window.blur` so OS passkey / biometric
 * dialogs are never interrupted.
 */
export function useSessionLock(options?: SessionLockOptions) {
  const idleTimeoutMs = (options?.idleTimeoutSeconds ?? DEFAULT_IDLE_TIMEOUT_SECONDS) * 1000
  const location = useLocation()
  const navigate = useNavigate()
  const queryClient = useQueryClient()

  const [coverVisible, setCoverVisible] = useState(false)
  const lastActivityRef = useRef<number>(Date.now())
  const lastKeepaliveRef = useRef<number>(Date.now())
  const hiddenAtRef = useRef<number | null>(null)
  const lockingRef = useRef(false)
  const pathRef = useRef(`${location.pathname}${location.search}`)
  pathRef.current = `${location.pathname}${location.search}`

  const lockNow = useCallback(
    (callLogout: boolean) => {
      if (lockingRef.current) return
      lockingRef.current = true
      const token = getTabToken()
      if (callLogout && token) {
        api.logout().catch(() => {
          // Best-effort server revoke; local lock proceeds regardless.
        })
      }
      clearTabToken()
      queryClient.clear()
      const from = safeReturnPath(pathRef.current)
      navigate('/login', { replace: true, state: { from } })
    },
    [navigate, queryClient]
  )

  useEffect(() => {
    if (!getTabToken()) return

    let mounted = true
    lockingRef.current = false
    const now = Date.now()
    lastActivityRef.current = now
    lastKeepaliveRef.current = now

    function maybeSendKeepalive() {
      if (document.hidden || !getTabToken() || lockingRef.current) return
      const current = Date.now()
      if (current - lastKeepaliveRef.current < KEEPALIVE_THROTTLE_MS) return
      lastKeepaliveRef.current = current
      api.keepalive().catch(() => {
        // 401 is handled globally by api.ts unauthorizedHandler; network errors
        // will be caught by the next activity check or idle expiry.
      })
    }

    function handleActivity() {
      if (document.hidden || !getTabToken()) return
      lastActivityRef.current = Date.now()
      maybeSendKeepalive()
    }

    function verifyResume() {
      if (!getTabToken()) return
      const current = Date.now()
      const hiddenElapsed = hiddenAtRef.current !== null ? current - hiddenAtRef.current : 0
      const idleElapsed = current - lastActivityRef.current
      hiddenAtRef.current = null

      if (hiddenElapsed >= idleTimeoutMs || idleElapsed >= idleTimeoutMs) {
        lockNow(true)
        return
      }

      api
        .getAuthState()
        .then((state) => {
          if (!mounted) return
          if (!state.logged_in) {
            lockNow(false)
          } else if (!document.hidden) {
            setCoverVisible(false)
          }
        })
        .catch(() => {
          if (!mounted) return
          lockNow(false)
        })
    }

    function handleVisibilityChange() {
      if (!getTabToken()) return
      if (document.hidden) {
        hiddenAtRef.current = Date.now()
        setCoverVisible(true)
      } else {
        verifyResume()
      }
    }

    function handlePageShow(event: PageTransitionEvent) {
      if (!event.persisted || !getTabToken()) return
      setCoverVisible(true)
      verifyResume()
    }

    function handlePageHide() {
      const token = getTabToken()
      if (!token) return
      try {
        void fetch('/api/auth/logout', {
          method: 'POST',
          keepalive: true,
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${token}`,
          },
        })
      } catch {
        // Best-effort cleanup on tab close / reload.
      }
    }

    const interval = window.setInterval(() => {
      if (!getTabToken() || lockingRef.current) return
      if (Date.now() - lastActivityRef.current >= idleTimeoutMs) {
        lockNow(true)
      }
    }, IDLE_CHECK_INTERVAL_MS)

    for (const evt of ACTIVITY_EVENTS) {
      window.addEventListener(evt, handleActivity, { passive: true })
    }
    document.addEventListener('visibilitychange', handleVisibilityChange)
    window.addEventListener('pageshow', handlePageShow)
    window.addEventListener('pagehide', handlePageHide)

    return () => {
      mounted = false
      window.clearInterval(interval)
      for (const evt of ACTIVITY_EVENTS) {
        window.removeEventListener(evt, handleActivity)
      }
      document.removeEventListener('visibilitychange', handleVisibilityChange)
      window.removeEventListener('pageshow', handlePageShow)
      window.removeEventListener('pagehide', handlePageHide)
    }
  }, [idleTimeoutMs, lockNow])

  return { coverVisible }
}
