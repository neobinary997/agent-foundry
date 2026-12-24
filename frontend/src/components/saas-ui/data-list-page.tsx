import { Fragment, useEffect, useRef, useState, type ReactNode } from 'react'
import { Card } from '@/components/ui/card'
import { Skeleton } from '@/components/ui/skeleton'
import {
  Table, TableBody, TableCaption, TableCell, TableHead, TableHeader, TableRow,
} from '@/components/ui/table'
import type { Collection } from '../../hooks/use-collection'
import type { ListQuery } from '../../hooks/use-list-query'
import { ListToolbar, Pagination } from './list-controls'
import { SectionPage, type SectionProps } from './section-page'

export type Column<T> = {
  id: string
  label: string
  cell: (item: T) => ReactNode
  mobile?: 'title' | 'badge' | 'action'
  width?: string
}

type ListProps<T> = SectionProps & {
  query: ListQuery
  data: Pick<Collection<T>, 'rows' | 'loading' | 'error'>
  detail?: (item: T) => ReactNode
  serverTotal?: number
  columns: Column<T>[]
  searchLabel: string
  filters?: ReactNode
  onRefresh: () => void
  refreshing: boolean
  empty: ReactNode
  failure?: ReactNode
}

export function ListSkeleton({ title }: { title: ReactNode }) {
  return (
    <div className='af-skeleton-list' role='status'>
      <span className='su-sr'>正在加载{title}</span>
      {[1, 2, 3].map((key) => <Skeleton key={key} className='af-skeleton-row' aria-hidden='true' />)}
    </div>
  )
}

export function DataListPage<T extends { id: number; enabled: boolean }>({
  query, data, columns, filters, searchLabel, onRefresh, refreshing, empty, failure, serverTotal, detail, ...page
}: ListProps<T>) {
  const results = useRef<HTMLDivElement>(null)
  const [compact, setCompact] = useState(false)
  const [hidden, setHidden] = useState<string[]>([])
  const optional = columns.filter((col) => !col.mobile)
  const visible = columns.filter((col) => !hidden.includes(col.id))
  const { rows, loading, error } = data
  const total = serverTotal ?? rows.length
  const pages = Math.max(1, Math.ceil(total / query.pageSize))
  const current = Math.min(query.page, pages)
  const offset = (current - 1) * query.pageSize
  const items = serverTotal === undefined ? rows.slice(offset, offset + query.pageSize) : rows
  const showError = !!failure && !items.length
  const { keyword, protocol, enabled, modelEnabled, modelType, providerId, role } = query.filters

  useEffect(() => {
    const node = results.current
    if (!node) return
    const observer = new ResizeObserver(() => {
      const rem = parseFloat(getComputedStyle(document.documentElement).fontSize)
      setCompact(node.offsetWidth < 51 * rem)
    })
    observer.observe(node)
    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    if (!loading && !error && query.page > pages) query.setPage(pages)
  }, [loading, error, pages, query])

  useEffect(() => {
    results.current?.scrollTo(0, 0)
  }, [current, query.pageSize, keyword, protocol, enabled, modelEnabled, modelType, providerId, role])

  let content: ReactNode
  if (loading && !rows.length) {
    content = <ListSkeleton title={page.title} />
  } else if (compact) {
    content = items.length ? (
      <ul className='su-cards'>
        {items.map((item) => (
          <li key={item.id} data-disabled={!item.enabled}>
            <Card size='sm' className='rounded-none px-3 ring-0'>
              <div className='su-summary'>
                {visible.filter((col) => col.mobile === 'title' || col.mobile === 'badge')
                  .map((col) => <div key={col.id}>{col.cell(item)}</div>)}
              </div>
              <dl>
                {visible.filter((col) => !col.mobile).map((col) => (
                  <div key={col.id}><dt>{col.label}</dt><dd>{col.cell(item)}</dd></div>
                ))}
              </dl>
              {visible.find((col) => col.mobile === 'action')?.cell(item)}
              {detail?.(item)}
            </Card>
          </li>
        ))}
      </ul>
    ) : empty
  } else {
    content = (
      <Table className='su-table' data-empty={!items.length}>
        <TableCaption className='sr-only mt-0'>{page.title}</TableCaption>
        <colgroup>
          {visible.map((col) => <col key={col.id} style={{ width: col.width }} />)}
        </colgroup>
        <TableHeader><TableRow>
          {visible.map((col) => <TableHead key={col.id} scope='col'>{col.label}</TableHead>)}
        </TableRow></TableHeader>
        <TableBody>
          {!items.length && <TableRow><TableCell colSpan={visible.length}>{empty}</TableCell></TableRow>}
          {items.map((item) => {
            const content = detail?.(item)
            return (
              <Fragment key={item.id}>
                <TableRow data-disabled={!item.enabled}>
                  {visible.map((col) => <TableCell key={col.id}>{col.cell(item)}</TableCell>)}
                </TableRow>
                {content && <TableRow className='su-detail-row'><TableCell colSpan={visible.length}>{content}</TableCell></TableRow>}
              </Fragment>
            )
          })}
        </TableBody>
      </Table>
    )
  }

  return (
    <SectionPage {...page} innerScroll footer={
      <Pagination query={query} total={total} page={current} pages={pages} />
    }>
      <ListToolbar query={query} searchLabel={searchLabel} filters={filters}
        refresh={onRefresh} busy={refreshing} columns={optional} hidden={hidden}
        toggle={(id) => setHidden((ids) => ids.includes(id) ? ids.filter((key) => key !== id) : [...ids, id])} />
      {failure}
      <div ref={results} className='su-scroll su-results' hidden={showError} data-compact-empty={compact && !items.length}
        aria-busy={loading}>
        {!showError && content}
      </div>
    </SectionPage>
  )
}
