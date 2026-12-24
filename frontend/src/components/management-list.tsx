import { useEffect, useState, type ReactNode } from 'react'
import { CircleCheck, Inbox, Plus, SearchX } from 'lucide-react'
import { ConfirmDialog } from './saas-ui/confirm-dialog'
import { DataListPage, type Column } from './saas-ui/data-list-page'
import { MoreActions } from './saas-ui/list-controls'
import type { Collection } from '../hooks/use-collection'
import type { ListQuery } from '../hooks/use-list-query'

export function Identity({ name, detail, note }: { name: string; detail?: string | null; note?: string | null }) {
  const initial = Array.from(name)[0]?.toUpperCase()
  return (
    <div className='af-identity'>
      <span className='af-initial' aria-hidden='true'>{initial}</span>
      <div>
        <div className='af-name' title={name}>{name}{note && <span className='af-note' title={note}>{note}</span>}</div>
        {detail && <div className='af-detail' title={detail}>{detail}</div>}
      </div>
    </div>
  )
}

type ManagementProps<T> = {
  title: string
  noun: string
  name: (item: T) => string
  data: Collection<T>
  options?: Pick<Collection<unknown>, 'error' | 'loading' | 'reload'>
  query: ListQuery
  detail?: (item: T) => ReactNode
  detailError?: { actionError: string; setActionError: (message: string) => void }
  columns: Column<T>[]
  searchLabel: string
  filters?: ReactNode
  emptyHint: ReactNode
  prerequisite?: ReactNode
  create: () => void
  edit: (item: T) => void
  toggle: (id: number, enabled: boolean) => Promise<unknown>
  remove: (id: number) => Promise<void>
  deleteHint: string
  extraAction?: (item: T) => ReactNode
  notice: string
  setNotice: (text: string) => void
}

export function EnabledBadge({ enabled }: { enabled: boolean }) {
  return (
    <span className={'af-badge' + (enabled ? ' af-badge-success' : '')}>
      <span className='af-dot' aria-hidden='true' />{enabled ? '已启用' : '已停用'}
    </span>
  )
}

type RowActions<T> = Pick<ManagementProps<T>,
  'noun' | 'name' | 'options' | 'edit' | 'toggle' | 'remove' | 'deleteHint' | 'extraAction' | 'setNotice'
> & { data: Pick<Collection<T>, 'loading' | 'reload'> }

export function useRowActions<T extends { id: number; enabled: boolean }>({
  noun, name, data, options, edit, toggle, remove, deleteHint, extraAction, setNotice,
}: RowActions<T>) {
  const [target, setTarget] = useState<T | null>(null)
  const [busyId, setBusyId] = useState<number | null>(null)
  const [actionError, setActionError] = useState('')
  const label = noun === 'Agent' ? ' Agent' : noun

  async function mutate(item: T, deleting = false) {
    if (busyId !== null) return
    setBusyId(item.id)
    setNotice('')
    setActionError('')
    try {
      if (deleting) await remove(item.id)
      else await toggle(item.id, !item.enabled)
      setNotice('已' + (deleting ? '删除' : item.enabled ? '停用' : '启用') + label + '「' + name(item) + '」')
      data.reload()
    } catch (error) {
      setActionError(error instanceof Error ? error.message : '操作失败，请重试')
    } finally {
      setBusyId(null)
      setTarget(null)
    }
  }

  return {
    actionError, setActionError,
    renderActions: (item: T) => (
      <div className='af-row-actions'>
        {extraAction?.(item)}
        <button type='button' disabled={busyId === item.id || !!options?.error || !!options?.loading}
          onClick={() => edit(item)}>编辑</button>
        <MoreActions name={name(item)} enabled={item.enabled} busy={busyId === item.id} disabled={busyId !== null || data.loading}
          onToggle={() => void mutate(item)} onDelete={() => setTarget(item)} />
      </div>
    ),
    confirmation: (
      <ConfirmDialog open={!!target} title={target ? '删除' + label + '「' + name(target) + '」？' : ''}
        description={deleteHint} confirmLabel='确认删除' busy={busyId !== null}
        onConfirm={() => { if (target) void mutate(target, true) }} onCancel={() => setTarget(null)} />
    ),
  }
}

export function ManagementList<T extends { id: number; enabled: boolean }>({
  title, noun, name, query, data, options, columns, detail, detailError, filters, searchLabel,
  emptyHint, prerequisite, create, edit, toggle, remove, deleteHint, extraAction, notice, setNotice,
}: ManagementProps<T>) {
  const label = noun === 'Agent' ? ' Agent' : noun
  const { renderActions, confirmation, actionError, setActionError } = useRowActions({
    noun, name, data, options, edit, toggle, remove, deleteHint, extraAction, setNotice,
  })
  const refreshing = data.loading || !!options?.loading
  const loadError = data.error || options?.error

  useEffect(() => {
    if (!notice) return
    const timer = window.setTimeout(() => setNotice(''), 3500)
    return () => window.clearTimeout(timer)
  }, [notice, setNotice])

  function clearError() {
    setActionError('')
    detailError?.setActionError('')
  }

  function refresh() {
    data.reload()
    options?.reload()
    clearError()
  }

  const canCreate = !prerequisite && !options?.error && !options?.loading
  const allColumns: Column<T>[] = [
    ...columns,
    {
      id: 'status', label: '状态', mobile: 'badge', width: '6.25rem',
      cell: (item) => <EnabledBadge enabled={item.enabled} />,
    },
    {
      id: 'actions', label: '操作', mobile: 'action', width: extraAction ? '9.5rem' : '7rem',
      cell: renderActions,
    },
  ]
  return (
    <>
      <DataListPage title={title} query={query} data={data} columns={allColumns} detail={detail}
        searchLabel={searchLabel} filters={filters} onRefresh={refresh} refreshing={refreshing}
        status={notice && <span role='status'><CircleCheck size={15} />{notice}</span>}
        actions={
          <button type='button' className='su-primary' disabled={!canCreate} onClick={() => create()}>
            <Plus size={16} />{'新建' + label}
          </button>
        }
        failure={loadError || actionError || detailError?.actionError ? (
          <div className='af-alert-box' role='alert'>
            <span>{actionError || detailError?.actionError || loadError}</span>
            {loadError
              ? <button type='button' disabled={refreshing} onClick={refresh}>重试</button>
              : <button type='button' onClick={clearError}>关闭</button>}
          </div>
        ) : prerequisite && data.rows.length > 0 && !options?.loading ? (
          <div role='status' className='af-muted'>{prerequisite}</div>
        ) : null}
        empty={
          <div className='af-empty'>
            {query.hasFilters ? <SearchX size={24} /> : <Inbox size={24} />}
            <strong>{query.hasFilters ? '没有匹配的' + label : '暂未配置' + label}</strong>
            {query.hasFilters
              ? <button type='button' className='af-link-btn' onClick={query.clear}>清除筛选条件</button>
              : <span>{prerequisite || emptyHint}</span>}
          </div>
        }
      />
      {confirmation}
    </>
  )
}
