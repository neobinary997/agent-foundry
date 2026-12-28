import { useCallback, useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router'
import { Inbox, MessagesSquare, Plus } from 'lucide-react'
import { Alert } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Empty, EmptyDescription, EmptyTitle } from '@/components/ui/empty'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Spinner } from '@/components/ui/spinner'
import { Switch } from '@/components/ui/switch'
import { Hint } from '@/components/saas-ui/hint'
import { listAgents } from '../api/agents'
import {
  deleteChannel,
  listChannels,
  restartChannel,
  saveChannel,
  setChannelEnabled,
  type ChannelView,
  type PendingAction,
} from '../api/channels'
import { Identity } from '../components/management-list'
import { ChannelInbox } from '../components/channel-inbox'
import { Select } from '../components/saas-ui/select'
import { ConfirmDialog } from '../components/saas-ui/confirm-dialog'
import { DataListPage } from '../components/saas-ui/data-list-page'
import { FieldGroup, FormDialog, SwitchField } from '../components/saas-ui/form-dialog'
import { toast } from '../components/saas-ui/toast'
import { useCollection } from '../hooks/use-collection'
import { useEditor } from '../hooks/use-editor'
import { useListQuery } from '../hooks/use-list-query'

const pendingOptions = [
  { value: 'REPLAY', label: '立即补处理' },
  { value: 'IGNORE', label: '清空忽略' },
]

const FAST_POLL_MS = 1500
const IDLE_POLL_MS = 15000
const MUTATION_FAST_WINDOW_MS = 12000

type Draft = { name: string; agentId: string; appId: string; appSecret: string; enabled: boolean; pendingAction: PendingAction }
const empty: Draft = { name: '', agentId: '', appId: '', appSecret: '', enabled: false, pendingAction: 'REPLAY' }
const toDraft = (item: ChannelView): Draft => ({
  ...empty,
  name: item.name,
  agentId: item.agentId === null ? '' : String(item.agentId),
  enabled: item.enabled,
})
const loadAgents = (signal: AbortSignal) => listAgents({}, signal)

function isTransitional(item: ChannelView) {
  return (
    item.runtimeStatus === 'CONNECTING' ||
    (item.enabled && item.runtimeStatus === 'STOPPED') ||
    (!item.enabled && item.runtimeStatus !== 'STOPPED')
  )
}

function runtimeBadge(item: ChannelView) {
  const labels = { STOPPED: '已停止', CONNECTING: '连接中', CONNECTED: '已连接', ERROR: '连接异常' }
  const tone =
    item.runtimeStatus === 'CONNECTED'
      ? ' af-badge-success'
      : item.runtimeStatus === 'ERROR'
        ? ' af-badge-danger'
        : item.runtimeStatus === 'CONNECTING'
          ? ' af-badge-warning'
          : ''
  return (
    <Badge variant='secondary' className={'af-badge' + tone}>
      {item.runtimeStatus === 'CONNECTING' ? (
        <Spinner className='size-3' aria-hidden='true' />
      ) : (
        <span className={item.runtimeStatus === 'CONNECTED' ? 'af-dot af-dot-pulse' : 'af-dot'} aria-hidden='true' />
      )}
      {labels[item.runtimeStatus]}
    </Badge>
  )
}

export function ChannelsPage() {
  const query = useListQuery()
  const { keyword, enabled } = query.filters
  const data = useCollection(useCallback((signal: AbortSignal) => listChannels(keyword, enabled, signal), [keyword, enabled]))
  const agents = useCollection(loadAgents)
  const fastUntilRef = useRef(0)
  const reloadRef = useRef(data.reload)
  reloadRef.current = data.reload

  const reloadWithFastTrack = useCallback(() => {
    fastUntilRef.current = Date.now() + MUTATION_FAST_WINDOW_MS
    reloadRef.current()
  }, [])

  const editor = useEditor(empty, toDraft, reloadWithFastTrack)
  const { draft, setDraft, editing } = editor
  const [params, setParams] = useSearchParams()
  const inboxId = params.get('inboxId')
  const inbox = data.rows.find((item) => String(item.id) === inboxId) ?? null
  function openInbox(id: number | null) {
    const next = new URLSearchParams(params)
    if (id === null) {
      for (const key of ['inboxId', 'inboxStatus', 'inboxPage', 'inboxSize']) next.delete(key)
    } else next.set('inboxId', String(id))
    setParams(next, { replace: true })
  }
  const [target, setTarget] = useState<{ item: ChannelView; action: 'toggle' | 'delete' | 'restart' } | null>(null)
  const [pendingAction, setPendingAction] = useState<PendingAction>('REPLAY')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!editor.notice) return
    toast.success(editor.notice)
    editor.setNotice('')
  }, [editor.notice, editor.setNotice])

  const hasTransitional = data.rows.some(isTransitional)
  const hasActiveOrError = data.rows.some((item) => item.enabled || item.runtimeStatus === 'ERROR')
  const inFastWindow = Date.now() < fastUntilRef.current
  const shouldFastPoll = hasTransitional || inFastWindow
  const shouldPoll = shouldFastPoll || hasActiveOrError

  useEffect(() => {
    if (!shouldPoll || data.loading || editor.dialog.open || target || inbox || busy) return
    const delay = shouldFastPoll ? FAST_POLL_MS : IDLE_POLL_MS
    const timer = window.setTimeout(() => {
      if (document.visibilityState === 'visible') reloadRef.current()
    }, delay)
    function refreshNow() {
      if (document.visibilityState === 'visible') reloadRef.current()
    }
    document.addEventListener('visibilitychange', refreshNow)
    window.addEventListener('focus', refreshNow)
    return () => {
      window.clearTimeout(timer)
      document.removeEventListener('visibilitychange', refreshNow)
      window.removeEventListener('focus', refreshNow)
    }
  }, [shouldPoll, shouldFastPoll, data.loading, data.rows, editor.dialog.open, target, inbox, busy])

  async function perform() {
    if (!target || busy) return
    setBusy(true)
    setError('')
    try {
      const { item, action } = target
      if (action === 'delete') await deleteChannel(item.id)
      else if (action === 'restart') await restartChannel(item.id)
      else await setChannelEnabled(item.id, !item.enabled, pendingAction)
      editor.setNotice(
        action === 'restart'
          ? '已发起渠道「' + item.name + '」重连'
          : '已' + (action === 'delete' ? '删除' : item.enabled ? '停用' : '启用') + '渠道「' + item.name + '」',
      )
      setTarget(null)
      reloadWithFastTrack()
    } catch (e) {
      setError(e instanceof Error ? e.message : '操作失败')
      setTarget(null)
    } finally {
      setBusy(false)
    }
  }

  function request(item: ChannelView, action: 'toggle' | 'delete' | 'restart') {
    setError('')
    setPendingAction('REPLAY')
    setTarget({ item, action })
  }

  function save() {
    if (!draft.name.trim()) {
      editor.setError('请填写渠道名称')
      return
    }
    if (!editing && (!draft.appId.trim() || !draft.appSecret.trim())) {
      editor.setError('请填写 App ID 和 App Secret')
      return
    }
    const payload = {
      name: draft.name.trim(),
      type: 'FEISHU' as const,
      agentId: draft.agentId ? Number(draft.agentId) : null,
      appId: draft.appId.trim() || undefined,
      appSecret: draft.appSecret.trim() || undefined,
      enabled: draft.enabled,
      pendingAction: draft.pendingAction,
    }
    void editor.save(() => saveChannel(editing?.id ?? null, payload), '已' + (editing ? '更新' : '创建') + '渠道「' + payload.name + '」')
  }

  return (
    <>
      <DataListPage
        title='渠道管理'
        subtitle='配置飞书机器人长连接渠道，实时监控在线状态并处理入站积压消息。'
        query={query}
        data={{ ...data, loading: data.loading && data.rows.length === 0 }}
        searchLabel='搜索渠道名称'
        refreshing={data.loading && data.rows.length === 0}
        onRefresh={data.reload}
        actions={
          <Button size='sm' onClick={() => editor.create()}>
            <Plus className='size-4' />
            新建渠道
          </Button>
        }
        failure={
          (error || data.error) && (
            <Alert variant='destructive' className='af-alert-box'>
              {error || data.error}
              <Button
                variant='outline'
                size='sm'
                onClick={() => {
                  setError('')
                  data.reload()
                }}
              >
                重试
              </Button>
            </Alert>
          )
        }
        empty={
          <Empty className='af-empty'>
            <Inbox size={24} />
            <EmptyTitle>{query.hasFilters ? '没有匹配的渠道' : '暂未配置渠道'}</EmptyTitle>
            {query.hasFilters ? (
              <Button variant='link' onClick={query.clear}>
                清除筛选
              </Button>
            ) : (
              <EmptyDescription>新建飞书渠道以接收消息。</EmptyDescription>
            )}
          </Empty>
        }
        columns={[
          {
            id: 'name',
            label: '渠道名称',
            mobile: 'title',
            cell: (item) => <Identity tone='slate' icon={<MessagesSquare className='size-4' />} name={item.name} detail={item.configSummary} />,
          },
          { id: 'type', label: '类型', width: '5rem', cell: () => <Badge variant='secondary' className='af-badge'>飞书</Badge> },
          {
            id: 'agent',
            label: '绑定 Agent',
            cell: (item) =>
              item.agentId === null ? (
                <span className='af-muted'>未绑定</span>
              ) : (
                <div className='flex flex-wrap items-center gap-1.5'>
                  <span>{item.agentName ?? '#' + item.agentId}</span>
                  {item.agentEnabled === false && (
                    <Badge variant='secondary' className='af-badge af-badge-warning'>
                      已停用
                    </Badge>
                  )}
                </div>
              ),
          },
          {
            id: 'runtime',
            label: '连接状态',
            mobile: 'badge',
            cell: (item) => (
              <div>
                {runtimeBadge(item)}
                {item.lastError && (
                  <Hint text={item.lastError}>
                    <div className='af-detail mt-0.5'>{item.lastError}</div>
                  </Hint>
                )}
              </div>
            ),
          },
          {
            id: 'pending',
            label: '待处理',
            width: '5rem',
            cell: (item) =>
              item.pendingCount > 0 ? (
                <Badge variant='secondary' className='af-badge af-badge-warning af-mono'>
                  {item.pendingCount}
                </Badge>
              ) : (
                <span className='af-mono af-muted'>0</span>
              ),
          },
          {
            id: 'enabled',
            label: '启用状态',
            width: '5.5rem',
            cell: (item) => (
              <Hint text={item.enabled ? '点击停用渠道' : '点击启用渠道'}>
                <span className='inline-flex items-center'>
                  <Switch
                    checked={item.enabled}
                    disabled={busy}
                    aria-label={(item.enabled ? '停用 ' : '启用 ') + item.name}
                    onCheckedChange={() => request(item, 'toggle')}
                  />
                </span>
              </Hint>
            ),
          },
          {
            id: 'actions',
            label: '操作',
            mobile: 'action',
            width: '9.5rem',
            cell: (item) => (
              <div className='channel-actions-grid'>
                <Button variant='ghost' size='xs' onClick={() => editor.edit(item)}>
                  编辑
                </Button>
                <Button variant='ghost' size='xs' onClick={() => openInbox(item.id)}>
                  收件箱
                </Button>
                {item.enabled && (
                  <Button
                    variant='ghost'
                    size='xs'
                    disabled={busy}
                    aria-label={'重连 ' + item.name}
                    onClick={() => request(item, 'restart')}
                  >
                    重连
                  </Button>
                )}
                <Button
                  variant='ghost'
                  size='xs'
                  disabled={busy}
                  className='hover:text-destructive'
                  onClick={() => request(item, 'delete')}
                >
                  删除
                </Button>
              </div>
            ),
          },
        ]}
      />

      <FormDialog
        {...editor.dialog}
        title={editing ? '编辑渠道 · ' + editing.name : '新建渠道'}
        labels={{ cancel: '取消', save: editing ? '保存修改' : '创建渠道', saving: '保存中...' }}
        onSave={save}
      >
        <FieldGroup title='基本信息'>
          <Label>
            <span>渠道名称 *</span>
            <Input
              required
              maxLength={64}
              value={draft.name}
              onChange={(e) => setDraft({ ...draft, name: e.target.value })}
              placeholder='例如，研发支持飞书机器人'
            />
          </Label>
          <Label>
            <span>渠道类型</span>
            <Select value='FEISHU' options={[{ value: 'FEISHU', label: '飞书' }]} onValueChange={() => {}} />
          </Label>
          <Label>
            <span>绑定 Agent</span>
            <Select
              value={draft.agentId}
              onValueChange={(agentId) => setDraft({ ...draft, agentId })}
              options={[
                { value: '', label: '暂不绑定' },
                ...agents.rows.map((agent) => ({
                  value: String(agent.id),
                  label: agent.name + (agent.enabled ? '' : '（已停用）'),
                })),
                ...(draft.agentId && !agents.rows.some((a) => String(a.id) === draft.agentId)
                  ? [{ value: draft.agentId, label: '#' + draft.agentId }]
                  : []),
              ]}
            />
          </Label>
          {agents.error && (
            <Alert variant='destructive' className='af-alert-box'>
              {agents.error}
              <Button variant='outline' onClick={agents.reload}>
                重试
              </Button>
            </Alert>
          )}
        </FieldGroup>
        <FieldGroup paired title='飞书凭据'>
          <Label>
            <span>App ID</span>
            <Input
              autoComplete='off'
              value={draft.appId}
              placeholder={editing ? '留空则保持不变' : '请输入 App ID'}
              onChange={(e) => setDraft({ ...draft, appId: e.target.value })}
            />
          </Label>
          <Label>
            <span>App Secret</span>
            <Input
              type='password'
              autoComplete='new-password'
              value={draft.appSecret}
              placeholder={editing ? '留空则保持不变' : '请输入 App Secret'}
              onChange={(e) => setDraft({ ...draft, appSecret: e.target.value })}
            />
          </Label>
        </FieldGroup>
        <FieldGroup title='运行设置'>
          <SwitchField label='启用渠道' checked={draft.enabled} onChange={(value) => setDraft({ ...draft, enabled: value })} />
          <Label>
            <span>待处理消息</span>
            <Select
              value={draft.pendingAction}
              options={editing?.pendingCount ? pendingOptions : pendingOptions.slice(0, 1)}
              onValueChange={(value) => setDraft({ ...draft, pendingAction: value === 'IGNORE' ? 'IGNORE' : 'REPLAY' })}
            />
            <small>
              {draft.pendingAction === 'IGNORE'
                ? '保存后立即忽略积压消息，此操作不可撤销。'
                : '绑定可用 Agent 后，按所选方式处理积压消息。'}
            </small>
          </Label>
        </FieldGroup>
      </FormDialog>

      <ConfirmDialog
        open={!!target && !(target.action === 'toggle' && !target.item.enabled && target.item.pendingCount > 0)}
        title={
          target
            ? (target.action === 'delete'
                ? '删除'
                : target.action === 'restart'
                  ? '重连'
                  : target.item.enabled
                    ? '停用'
                    : '启用') +
              '渠道「' +
              target.item.name +
              '」？'
            : ''
        }
        description={
          target?.action === 'delete'
            ? '删除后无法恢复。'
            : target?.action === 'restart'
              ? '将断开并重新建立飞书连接。'
              : '确认变更渠道启用状态。'
        }
        confirmLabel='确认操作'
        danger={target?.action === 'delete' || (target?.action === 'toggle' && target.item.enabled)}
        busy={busy}
        onConfirm={() => void perform()}
        onCancel={() => setTarget(null)}
      />

      {target?.action === 'toggle' && !target.item.enabled && target.item.pendingCount > 0 && (
        <PendingChoice
          name={target.item.name}
          value={pendingAction}
          onChange={setPendingAction}
          busy={busy}
          onConfirm={() => void perform()}
          onCancel={() => setTarget(null)}
        />
      )}

      {inbox && (
        <ChannelInbox
          channel={inbox}
          onClose={() => {
            openInbox(null)
            data.reload()
          }}
          onChanged={data.reload}
        />
      )}
    </>
  )
}

function PendingChoice({
  name,
  value,
  onChange,
  busy,
  onConfirm,
  onCancel,
}: {
  name: string
  value: PendingAction
  onChange: (value: PendingAction) => void
  busy: boolean
  onConfirm: () => void
  onCancel: () => void
}) {
  return (
    <ConfirmDialog
      open
      title={'启用渠道「' + name + '」？'}
      description='请选择积压消息的处理方式。'
      danger={false}
      confirmLabel='确认启用'
      busy={busy}
      onConfirm={onConfirm}
      onCancel={onCancel}
    >
      <Label className='grid gap-2'>
        积压消息处理方式
        <Select
          value={value}
          disabled={busy}
          options={pendingOptions}
          onValueChange={(action) => onChange(action === 'IGNORE' ? 'IGNORE' : 'REPLAY')}
        />
      </Label>
    </ConfirmDialog>
  )
}
