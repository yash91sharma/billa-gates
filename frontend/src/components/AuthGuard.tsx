import { useEffect } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Navigate, Outlet, useLocation, useNavigate } from 'react-router-dom'
import * as api from '@/lib/api'
import { clearTabToken, safeReturnPath, setUnauthorizedHandler } from '@/lib/auth'
import { queryKeys } from '@/lib/queryKeys'
import { Skeleton } from './ui/skeleton'

export default function AuthGuard() {
  const location = useLocation()
  const navigate = useNavigate()
  const queryClient = useQueryClient()

  const { data: authState, isLoading } = useQuery({
    queryKey: queryKeys.authState,
    queryFn: api.getAuthState,
    retry: false,
  })

  useEffect(() => {
    setUnauthorizedHandler(() => {
      clearTabToken()
      queryClient.clear()
      const current = safeReturnPath(`${location.pathname}${location.search}`)
      navigate('/login', { replace: true, state: { from: current } })
    })
    return () => setUnauthorizedHandler(null)
  }, [location.pathname, location.search, navigate, queryClient])

  if (isLoading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-background p-6">
        <div className="w-full max-w-sm space-y-3">
          <Skeleton className="h-8 w-40" />
          <Skeleton className="h-32 w-full" />
        </div>
      </div>
    )
  }

  if (authState?.setup_required) {
    return <Navigate to="/setup" replace />
  }

  if (!authState?.logged_in) {
    const from = safeReturnPath(`${location.pathname}${location.search}`)
    return <Navigate to="/login" replace state={{ from }} />
  }

  return <Outlet />
}
