import { Fragment, useEffect, useRef, useState, type ReactNode } from 'react'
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
  const { keyword, protocol, enabled, modelEnabled, providerId, role } = query.filters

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
  }, [current, query.pageSize, keyword, protocol, enabled, modelEnabled, providerId, role])

  let content: ReactNode
  if (loading && !rows.length) {
    content = (
      <div className='af-skeleton-list' role='status'>
        <span className='su-sr'>正在加载{page.title}</span>
        {[1, 2, 3].map((key) => <div key={key} className='af-skeleton-row' aria-hidden='true' />)}
      </div>
    )
  } else if (compact) {
    content = items.length ? (
      <ul className='su-cards'>
        {items.map((item) => (
          <li key={item.id} data-disabled={!item.enabled}>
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
          </li>
        ))}
      </ul>
    ) : empty
  } else {
    content = (
      <table className='su-table' data-empty={!items.length}>
        <caption className='su-sr'>{page.title}</caption>
        <colgroup>
          {visible.map((col) => <col key={col.id} style={{ width: col.width }} />)}
        </colgroup>
        <thead><tr>
          {visible.map((col) => <th key={col.id} scope='col'>{col.label}</th>)}
        </tr></thead>
        <tbody>
          {!items.length && <tr><td colSpan={visible.length}>{empty}</td></tr>}
          {items.map((item) => {
            const content = detail?.(item)
            return (
              <Fragment key={item.id}>
                <tr data-disabled={!item.enabled}>
                  {visible.map((col) => <td key={col.id}>{col.cell(item)}</td>)}
                </tr>
                {content && <tr className='su-detail-row'><td colSpan={visible.length}>{content}</td></tr>}
              </Fragment>
            )
          })}
        </tbody>
      </table>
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
