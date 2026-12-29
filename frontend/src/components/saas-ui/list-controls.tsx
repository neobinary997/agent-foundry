import { useState, type ReactNode } from 'react'
import {
  Check, ChevronFirst, ChevronLast, ChevronLeft, ChevronRight, CirclePlus,
  Ellipsis, RefreshCw, Search, SlidersHorizontal, Trash2, X,
} from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Pagination as PaginationRoot } from '@/components/ui/pagination'
import { Popover, PopoverContent, PopoverTitle, PopoverTrigger } from '@/components/ui/popover'
import { Hint } from '@/components/saas-ui/hint'
import { PAGE_SIZES, type ListQuery } from '../../hooks/use-list-query'
import { Select } from './select'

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
  const [open, setOpen] = useState(false)
  const name = '按' + label + '筛选' + (value ? '，' + caption : '')
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger render={<Button type='button' variant='outline' className={'su-filter' + (value ? ' is-active' : '')} />}
        aria-label={name}>
        <CirclePlus size={15} /><span>{caption}</span>
      </PopoverTrigger>
      <PopoverContent align='start' aria-label={name}
        className='w-max min-w-36 max-w-60 max-h-(--available-height) gap-0 overflow-y-auto p-1'>
        <FilterChoices label={label} value={value} options={options}
          onSelect={(choice) => { setOpen(false); onSelect(choice) }} />
      </PopoverContent>
    </Popover>
  )
}

function FilterChoices({ label, value, options, onSelect }: FilterProps) {
  const [search, setSearch] = useState('')
  const visible = options.filter((item) => item.label.toLowerCase().includes(search.trim().toLowerCase()))
  return (
    <>
      {options.length > 5 && (
        <Input type='search' aria-label={'搜索' + label} placeholder={'搜索' + label}
          value={search} onChange={(event) => setSearch(event.target.value)} />
      )}
      {[{ value: '', label: '全部' + label }, ...visible].map((item) => (
        <Button type='button' variant='ghost' key={item.value}
          className='h-auto min-h-(--su-control) justify-between text-left font-normal whitespace-normal wrap-anywhere aria-pressed:text-primary'
          aria-pressed={item.value === value} onClick={() => onSelect(item.value)}>
          {item.label}{item.value === value && <Check size={15} />}
        </Button>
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
      <Label className='su-search'>
        <Search size={15} aria-hidden='true' />
        <Input type='search' placeholder={searchLabel} aria-label={searchLabel} value={query.search}
          onChange={(event) => query.setSearch(event.target.value)}
          onCompositionStart={() => query.setComposing(true)}
          onCompositionEnd={() => query.setComposing(false)} />
      </Label>
      {filters}
      <ListFilter label={query.enabledLabel} value={query.filters.enabled}
        options={[{ value: 'true', label: '已启用' }, { value: 'false', label: '已停用' }]}
        onSelect={(value) => query.setFilter('enabled', value)} />
      {query.hasFilters && (
        <Hint text='清除筛选条件'>
          <Button variant='ghost' className='su-clear' type='button' onClick={query.clear} aria-label='清除筛选条件'>
            <X size={15} /><span>清除</span>
          </Button>
        </Hint>
      )}
      <div className='su-view-options'>
        <Hint text='刷新'>
          <Button type='button' variant='ghost' size='icon' disabled={busy} onClick={refresh} aria-label={busy ? '刷新中' : '刷新'}>
            <RefreshCw size={15} className={busy ? 'su-spin' : undefined} />
          </Button>
        </Hint>
        <Popover>
          <Hint text='显示列'>
            <PopoverTrigger render={<Button type='button' variant='ghost' size='icon' />} aria-label='显示列'>
              <SlidersHorizontal size={16} />
            </PopoverTrigger>
          </Hint>
          <PopoverContent align='end' className='w-max min-w-36 max-h-(--available-height) gap-0 overflow-y-auto p-1'>
            <PopoverTitle className='px-2 py-1.5 text-xs text-muted-foreground'>显示列</PopoverTitle>
            {columns.map((col) => (
              <Label key={col.id} className='min-h-(--su-control) cursor-pointer rounded-md px-2 font-normal hover:bg-accent'>
                <Checkbox checked={!hidden.includes(col.id)} onCheckedChange={() => toggle(col.id)} />
                {col.label}
              </Label>
            ))}
          </PopoverContent>
        </Popover>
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
    <DropdownMenu>
      <Hint text={name + '的更多操作'}>
        <DropdownMenuTrigger render={<Button type='button' variant='ghost' size='icon' />}
          disabled={disabled} aria-label={name + '的更多操作'}>
          {busy ? <RefreshCw size={15} className='su-spin' /> : <Ellipsis size={18} />}
        </DropdownMenuTrigger>
      </Hint>
      <DropdownMenuContent align='end'>
        <DropdownMenuItem onClick={onToggle}>{enabled ? '停用' : '启用'}</DropdownMenuItem>
        <DropdownMenuItem variant='destructive' onClick={onDelete}>
          删除<Trash2 className='ml-auto' />
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

type PaginationProps = { total: number | null; page: number; pages: number; hasMore?: boolean } & (
  | { query: ListQuery }
  | { onPageChange: (page: number) => void; disabled: boolean }
)

export function Pagination(props: PaginationProps) {
  const { total, page, pages } = props
  const query = 'query' in props ? props.query : null
  const setPage = 'query' in props ? props.query.setPage : props.onPageChange
  const disabled = 'disabled' in props && props.disabled
  return (
    <PaginationRoot className='su-pagination mx-0 w-auto justify-end' aria-label='分页'>
      {total != null && <span>共 {total} 条</span>}
      {query && <>
        <Select aria-label='每页行数' value={String(query.pageSize)}
          onValueChange={(value) => query.setPageSize(Number(value))}
          options={PAGE_SIZES.map((size) => ({ value: String(size), label: '每页 ' + size + ' 条' }))} />
        <Button type='button' variant='ghost' size='icon' className='su-end-page' aria-label='首页'
          disabled={page <= 1} onClick={() => setPage(1)}><ChevronFirst size={16} /></Button>
      </>}
      <Button type='button' variant='ghost' size='icon' aria-label='上一页' disabled={disabled || page <= 1}
        onClick={() => setPage(page - 1)}><ChevronLeft size={16} /></Button>
      <span aria-live='polite' className='su-page-index'>{total == null ? `第 ${page} 页` : `${page} / ${pages}`}</span>
      <Button type='button' variant='ghost' size='icon' aria-label='下一页' disabled={disabled || (props.hasMore == null ? page >= pages : !props.hasMore)}
        onClick={() => setPage(page + 1)}><ChevronRight size={16} /></Button>
      {query && (
        <Button type='button' variant='ghost' size='icon' className='su-end-page' aria-label='末页'
          disabled={page >= pages} onClick={() => setPage(pages)}><ChevronLast size={16} /></Button>
      )}
    </PaginationRoot>
  )
}
