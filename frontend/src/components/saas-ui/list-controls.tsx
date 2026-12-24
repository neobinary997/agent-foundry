import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import {
  Check, ChevronFirst, ChevronLast, ChevronLeft, ChevronRight, CirclePlus,
  Ellipsis, RefreshCw, Search, SlidersHorizontal, Trash2, X,
} from 'lucide-react'
import { PAGE_SIZES, type ListQuery } from '../../hooks/use-list-query'
import { Checkbox } from './checkbox'
import { Select } from './select'

type PopupProps = {
  label: string
  trigger: ReactNode
  className?: string
  disabled?: boolean
  children: (close: () => void) => ReactNode
}

function Popup({ label, trigger, className, disabled, children }: PopupProps) {
  const id = useId()
  const button = useRef<HTMLButtonElement>(null)
  const panel = useRef<HTMLDivElement>(null)
  const [open, setOpen] = useState(false)
  useEffect(() => {
    if (!open) return
    function dismiss(event: Event) {
      if (event.target instanceof Node && panel.current?.contains(event.target)) return
      panel.current?.hidePopover()
    }
    window.addEventListener('resize', dismiss)
    window.addEventListener('scroll', dismiss, true)
    return () => {
      window.removeEventListener('resize', dismiss)
      window.removeEventListener('scroll', dismiss, true)
    }
  }, [open])

  function close() {
    panel.current?.hidePopover()
    button.current?.focus()
  }
  return (
    <>
      <button ref={button} type='button' className={className ?? 'su-icon-button'}
        popoverTarget={id} aria-label={label} title={label} disabled={disabled}>
        {trigger}
      </button>
      <div id={id} popover='auto' ref={panel} className='su-popup' role='group' aria-label={label}
        onBeforeToggle={(event) => {
          const anchor = button.current
          const opening = event.newState === 'open'
          setOpen(opening)
          if (!opening || !anchor) return
          const rect = anchor.getBoundingClientRect()
          const style = event.currentTarget.style
          const above = innerHeight - rect.bottom < 240 && rect.top > innerHeight - rect.bottom
          style.top = above ? 'auto' : (rect.bottom + 5) + 'px'
          style.bottom = above ? (innerHeight - rect.top + 5) + 'px' : 'auto'
          style.maxHeight = Math.max(80, (above ? rect.top : innerHeight - rect.bottom) - 16) + 'px'
          const right = rect.left + 256 > innerWidth
          style.left = right ? 'auto' : Math.max(8, rect.left) + 'px'
          style.right = right ? Math.max(8, Math.min(innerWidth - 256, innerWidth - rect.right)) + 'px' : 'auto'
        }}
        onToggle={(event) => {
          if (event.newState === 'open') {
            panel.current?.querySelector<HTMLElement>('input:not([type=hidden]),button:enabled')?.focus({ preventScroll: true })
          }
        }}>
        {open && children(close)}
      </div>
    </>
  )
}

type FilterOption = { value: string; label: string }

type FilterProps = {
  label: string
  value: string
  options: FilterOption[]
  onSelect: (value: string) => void
}

export function ListFilter({ label, value, options, onSelect }: FilterProps) {
  const selected = options.find((item) => item.value === value)
  const caption = selected?.label ?? (value ? '#' + value : label)
  return (
    <Popup label={'按' + label + '筛选' + (value ? '，' + caption : '')}
      className={'su-filter' + (value ? ' is-active' : '')}
      trigger={<><CirclePlus size={15} /><span>{caption}</span></>}>
      {(close) => (
        <FilterChoices label={label} value={value} options={options}
          onSelect={(choice) => { close(); onSelect(choice) }} />
      )}
    </Popup>
  )
}

function FilterChoices({ label, value, options, onSelect }: FilterProps) {
  const [search, setSearch] = useState('')
  const visible = options.filter((item) => item.label.toLowerCase().includes(search.trim().toLowerCase()))
  return (
    <>
      {options.length > 5 && (
        <input type='search' aria-label={'搜索' + label} placeholder={'搜索' + label}
          value={search} onChange={(event) => setSearch(event.target.value)} />
      )}
      {[{ value: '', label: '全部' + label }, ...visible].map((item) => (
        <button type='button' key={item.value} aria-pressed={item.value === value}
          onClick={() => onSelect(item.value)}>
          {item.label}{item.value === value && <Check size={15} />}
        </button>
      ))}
      {visible.length === 0 && <span className='af-muted'>没有匹配的{label}</span>}
    </>
  )
}

export function ListToolbar({ query, searchLabel, filters, refresh, busy, columns, hidden, toggle }: {
  query: ListQuery
  searchLabel: string
  filters?: ReactNode
  refresh: () => void
  busy: boolean
  columns: { id: string; label: string }[]
  hidden: string[]
  toggle: (id: string) => void
}) {
  return (
    <div className='su-toolbar'>
      <label className='su-search'>
        <Search size={15} aria-hidden='true' />
        <input type='search' placeholder={searchLabel} aria-label={searchLabel} value={query.search}
          onChange={(event) => query.setSearch(event.target.value)}
          onCompositionStart={() => query.setComposing(true)}
          onCompositionEnd={() => query.setComposing(false)} />
      </label>
      {filters}
      <ListFilter label={query.enabledLabel} value={query.filters.enabled}
        options={[{ value: 'true', label: '已启用' }, { value: 'false', label: '已停用' }]}
        onSelect={(value) => query.setFilter('enabled', value)} />
      {query.hasFilters && (
        <button className='su-clear' type='button' onClick={query.clear} aria-label='清除筛选条件' title='清除筛选条件'>
          <X size={15} /><span>清除</span>
        </button>
      )}
      <div className='su-view-options'>
        <button type='button' aria-disabled={busy} className='su-icon-button' onClick={busy ? undefined : refresh}
          title='刷新' aria-label={busy ? '刷新中' : '刷新'}>
          <RefreshCw size={15} className={busy ? 'su-spin' : undefined} />
        </button>
        <Popup label='显示列' trigger={<SlidersHorizontal size={16} />}>
          {() => <>
            <strong>显示列</strong>
            {columns.map((col) => (
              <label key={col.id}>
                <Checkbox checked={!hidden.includes(col.id)} onChange={() => toggle(col.id)} />
                {col.label}
              </label>
            ))}
          </>}
        </Popup>
      </div>
    </div>
  )
}

export function MoreActions({ name, enabled, busy, disabled, onToggle, onDelete }: {
  name: string
  enabled: boolean
  busy: boolean
  disabled: boolean
  onToggle: () => void
  onDelete: () => void
}) {
  return (
    <Popup label={name + '的更多操作'} disabled={disabled}
      trigger={busy ? <RefreshCw size={15} className='su-spin' /> : <Ellipsis size={18} />}>
      {(close) => <>
        <button type='button' onClick={() => { close(); onToggle() }}>{enabled ? '停用' : '启用'}</button>
        <button type='button' className='af-field-error' onClick={() => { close(); onDelete() }}>
          删除<Trash2 size={14} />
        </button>
      </>}
    </Popup>
  )
}

export function Pagination({ query, total, page, pages }: {
  query: ListQuery
  total: number
  page: number
  pages: number
}) {
  return (
    <nav className='su-pagination' aria-label='分页'>
      <span>共 {total} 条</span>
      <Select aria-label='每页行数' value={String(query.pageSize)}
        onValueChange={(value) => query.setPageSize(Number(value))}
        options={PAGE_SIZES.map((size) => ({ value: String(size), label: '每页 ' + size + ' 条' }))} />
      <button type='button' className='su-icon-button su-end-page' aria-label='首页' disabled={page === 1}
        onClick={() => query.setPage(1)}><ChevronFirst size={16} /></button>
      <button type='button' className='su-icon-button' aria-label='上一页' disabled={page === 1}
        onClick={() => query.setPage(page - 1)}><ChevronLeft size={16} /></button>
      <span aria-live='polite' className='su-page-index'>{page} / {pages}</span>
      <button type='button' className='su-icon-button' aria-label='下一页' disabled={page === pages}
        onClick={() => query.setPage(page + 1)}><ChevronRight size={16} /></button>
      <button type='button' className='su-icon-button su-end-page' aria-label='末页' disabled={page === pages}
        onClick={() => query.setPage(pages)}><ChevronLast size={16} /></button>
    </nav>
  )
}
