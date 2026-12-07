import { Skeleton } from './ui/skeleton'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from './ui/table'

export interface TableSkeletonProps {
  columns: number
  rows?: number
  headWidthClass?: string
  cellMaxWidthClass?: string
}

/**
 * Shared loading placeholder shaped like a real table so pages don't flash an
 * empty frame while their first fetch is in flight.
 */
export default function TableSkeleton({
  columns,
  rows = 3,
  headWidthClass = 'w-16',
  cellMaxWidthClass = 'max-w-28',
}: TableSkeletonProps) {
  return (
    <Table>
      <TableHeader>
        <TableRow>
          {Array.from({ length: columns }).map((_, i) => (
            <TableHead key={i}>
              <Skeleton className={`h-3 ${headWidthClass}`} />
            </TableHead>
          ))}
        </TableRow>
      </TableHeader>
      <TableBody>
        {Array.from({ length: rows }).map((_, row) => (
          <TableRow key={row}>
            {Array.from({ length: columns }).map((_, col) => (
              <TableCell key={col}>
                <Skeleton className={`h-4 w-full ${cellMaxWidthClass}`} />
              </TableCell>
            ))}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}
