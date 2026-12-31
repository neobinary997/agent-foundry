import { useCallback, useEffect, useState, type CSSProperties, type ReactNode } from 'react'
import { Inbox, Plus, SearchX } from 'lucide-react'
import { Alert } from '@/components/ui/alert'
import { Avatar, AvatarFallback } from '@/components/ui/avatar'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Empty, EmptyTitle } from '@/components/ui/empty'
import { Hint } from '@/components/saas-ui/hint'
import { ConfirmDialog } from './saas-ui/confirm-dialog'
import { DataListPage, type Column } from './saas-ui/data-list-page'
import { MoreActions } from './saas-ui/list-controls'
import { toast } from './saas-ui/toast'
import { useListResult, type Collection } from '../hooks/use-collection'
import type { ListQuery } from '../hooks/use-list-query'

export type IdentityTone = 'indigo' | 'blue' | 'amber' | 'emerald' | 'slate'

export function Identity({
  name,
  detail,
  note,
  icon,
  tone,
}: {
  name: string
  detail?: string | null
  note?: string | null
  icon?: ReactNode
  tone?: IdentityTone
}) {
  const initial = Array.from(name)[0]?.toUpperCase()
  const toneStyle = tone ? ({ '--badge-tone': `var(--tone-${tone})` } as CSSProperties) : undefined
  return (
    <div className='af-identity'>
      {icon ? (
        <span
          className={tone ? 'af-icon-badge size-7.5 rounded-(--radius-control)' : 'af-initial'}
          style={toneStyle}
          aria-hidden='true'
        >
          {icon}
        </span>
      ) : (
        <Avatar className='size-7.5 rounded-(--radius-control)' aria-hidden='true'>
          <AvatarFallback
            className={tone ? 'af-icon-badge size-7.5 rounded-(--radius-control) text-xs font-semibold' : 'af-initial'}
            style={toneStyle}
          >
            {initial}
          </AvatarFallback>
        </Avatar>
      )}
      <div>
        <Hint text={note ? name + ' · ' + note : name}>
          <div className='af-name'>
            {name}
            {note && <span className='af-note'>{note}</span>}
          </div>
        </Hint>
        {detail && (
          <Hint text={detail}>
            <div className='af-detail'>{detail}</div>
          </Hint>
        )}
      </div>
    </div>
  )
}

type ManagementProps<T> = {
  title: string
  subtitle?: ReactNode
  noun: string
  name: (item: T) => string
  data: Collection<T>
  options?: Pick<Collection<unknown>, 'error' | 'loading' | 'reload'>
  query: ListQuery
  serverTotal?: number
  detail?: (item: T) => ReactNode
  detailError?: { actionError: string; setActionError: (message: string) => void }
  columns: Column<T>[]
  searchLabel: string
  filters?: ReactNode
  emptyHint: ReactNode
  prerequisite?: ReactNode
  create: () => void
  headerAction?: ReactNode
  createDisabled?: boolean
  edit: (item: T) => void
  toggle: (id: number, enabled: boolean, item: T) => Promise<unknown>
  remove: (id: number) => Promise<void>
  deleteHint: string | ((item: T, count?: number) => string)
  toggleHint?: (item: T, count?: number) => string
  loadBindingCount?: (id: number, signal: AbortSignal) => Promise<number>
  extraAction?: (item: T) => ReactNode
  notice: string
  setNotice: (text: string) => void
}

export function EnabledBadge({ enabled }: { enabled: boolean }) {
  return (
    <Badge variant='secondary' className={'af-badge' + (enabled ? ' af-badge-success' : '')}>
      <span className='af-dot' aria-hidden='true' />
      {enabled ? '已启用' : '已停用'}
    </Badge>
  )
}

type RowActions<T> = Pick<
  ManagementProps<T>,
  'noun' | 'name' | 'options' | 'edit' | 'toggle' | 'remove' | 'deleteHint' | 'toggleHint' | 'loadBindingCount' | 'extraAction' | 'setNotice'
> & { data: Pick<Collection<T>, 'loading' | 'reload'> }

export function useRowActions<T extends { id: number; enabled: boolean }>({
  noun,
  name,
  data,
  options,
  edit,
  toggle,
  remove,
  deleteHint,
  toggleHint,
  loadBindingCount,
  extraAction,
  setNotice,
}: RowActions<T>) {
  const [confirmation, setConfirmation] = useState<{ item: T; deleting: boolean } | null>(null)
  const target = confirmation?.item
  const deleting = confirmation?.deleting ?? false
  const bindings = useListResult(useCallback(
    (signal) => target && loadBindingCount ? loadBindingCount(target.id, signal) : Promise.resolve(undefined),
    [target, loadBindingCount],
  ))
  const loadingCount = !!target && !!loadBindingCount && bindings.loading
  const action = deleting ? '删除' : target?.enabled ? '停用' : '启用'
  let hint = ''
  if (target && deleting) hint = typeof deleteHint === 'string' ? deleteHint : deleteHint(target, bindings.data)
  if (target && !deleting) hint = toggleHint?.(target, bindings.data) ?? ''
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
      else await toggle(item.id, !item.enabled, item)
      setNotice('已' + (deleting ? '删除' : item.enabled ? '停用' : '启用') + label + '「' + name(item) + '」')
      data.reload()
    } catch (error) {
      setActionError(error instanceof Error ? error.message : '操作失败，请重试')
    } finally {
      setBusyId(null)
      setConfirmation(null)
    }
  }

  return {
    actionError,
    setActionError,
    renderActions: (item: T) => (
      <div className='af-row-actions'>
        {extraAction?.(item)}
        <Button
          variant='ghost'
          size='sm'
          type='button'
          disabled={busyId === item.id || !!options?.error || !!options?.loading}
          onClick={() => edit(item)}
        >
          编辑
        </Button>
        <MoreActions
          name={name(item)}
          enabled={item.enabled}
          busy={busyId === item.id}
          disabled={busyId !== null || data.loading}
          onToggle={() => toggleHint ? setConfirmation({ item, deleting: false }) : void mutate(item)}
          onDelete={() => setConfirmation({ item, deleting: true })}
        />
      </div>
    ),
    confirmation: (
      <ConfirmDialog
        open={!!target}
        title={target ? action + label + '「' + name(target) + '」？' : ''}
        description={hint + (loadingCount ? ' 正在查询绑定数量…' : bindings.error ? ' 暂时无法获取绑定数量。' : '')}
        confirmDisabled={loadingCount}
        confirmLabel={'确认' + action}
        danger={deleting || target?.enabled}
        busy={busyId !== null}
        onConfirm={() => {
          if (target) void mutate(target, deleting)
        }}
        onCancel={() => setConfirmation(null)}
      />
    ),
  }
}

export function ManagementList<T extends { id: number; enabled: boolean }>({
  title,
  subtitle,
  noun,
  name,
  query,
  serverTotal,
  data,
  options,
  columns,
  detail,
  detailError,
  filters,
  searchLabel,
  emptyHint,
  prerequisite,
  create,
  headerAction,
  createDisabled,
  edit,
  toggle,
  remove,
  deleteHint,
  toggleHint,
  loadBindingCount,
  extraAction,
  notice,
  setNotice,
}: ManagementProps<T>) {
  const label = noun === 'Agent' ? ' Agent' : noun
  const { renderActions, confirmation, actionError, setActionError } = useRowActions({
    noun,
    name,
    data,
    options,
    edit,
    toggle,
    remove,
    deleteHint,
    toggleHint,
    loadBindingCount,
    extraAction,
    setNotice,
  })
  const refreshing = data.loading || !!options?.loading
  const loadError = data.error || options?.error

  useEffect(() => {
    if (!notice) return
    toast.success(notice)
    setNotice('')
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

  const canCreate = !createDisabled && !prerequisite && !options?.error && !options?.loading
  const allColumns: Column<T>[] = [
    ...columns,
    {
      id: 'status',
      label: '状态',
      mobile: 'badge',
      width: '6.5rem',
      cell: (item) => <EnabledBadge enabled={item.enabled} />,
    },
    {
      id: 'actions',
      label: '操作',
      mobile: 'action',
      width: extraAction ? '10rem' : '7.5rem',
      cell: renderActions,
    },
  ]
  return (
    <>
      <DataListPage
        title={title}
        subtitle={subtitle}
        query={query}
        serverTotal={serverTotal}
        data={data}
        columns={allColumns}
        detail={detail}
        searchLabel={searchLabel}
        filters={filters}
        onRefresh={refresh}
        refreshing={refreshing}
        actions={<>
          {headerAction}
          <Button type='button' size='sm' disabled={!canCreate} onClick={() => create()}>
            <Plus className='size-4' />
            {'新建' + label}
          </Button>
        </>}
        failure={
          loadError || actionError || detailError?.actionError ? (
            <Alert variant='destructive' className='af-alert-box'>
              <span>{actionError || detailError?.actionError || loadError}</span>
              {loadError ? (
                <Button variant='outline' size='sm' type='button' disabled={refreshing} onClick={refresh}>
                  重试
                </Button>
              ) : (
                <Button variant='outline' size='sm' type='button' onClick={clearError}>
                  关闭
                </Button>
              )}
            </Alert>
          ) : prerequisite && data.rows.length > 0 && !options?.loading ? (
            <div role='status' className='af-muted'>
              {prerequisite}
            </div>
          ) : null
        }
        empty={
          <Empty className='af-empty'>
            {query.hasFilters ? <SearchX size={24} /> : <Inbox size={24} />}
            <EmptyTitle>{query.hasFilters ? '没有匹配的' + label : '暂未配置' + label}</EmptyTitle>
            {query.hasFilters ? (
              <Button variant='link' type='button' className='af-link-btn' onClick={query.clear}>
                清除筛选条件
              </Button>
            ) : (
              <span>{prerequisite || emptyHint}</span>
            )}
          </Empty>
        }
      />
      {confirmation}
    </>
  )
}
