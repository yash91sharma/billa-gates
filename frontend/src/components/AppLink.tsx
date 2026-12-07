import type { ReactNode } from 'react'
import { Link, useInRouterContext } from 'react-router-dom'

export interface AppLinkProps {
  to: string
  className?: string
  children: ReactNode
}

/**
 * SPA-safe link that navigates via React Router when mounted inside a router
 * (preserving the RAM-only auth tab token without a full page reload), and
 * gracefully falls back to a plain anchor in isolated routerless renders.
 */
export default function AppLink({ to, className, children }: AppLinkProps) {
  const inRouter = useInRouterContext()
  if (inRouter) {
    return (
      <Link to={to} className={className}>
        {children}
      </Link>
    )
  }
  return (
    <a href={to} className={className}>
      {children}
    </a>
  )
}
