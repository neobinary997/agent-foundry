import { useCallback, useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router'
import { CircleCheck, Inbox, Plus, RefreshCw } from 'lucide-react'
import { listAgents } from '../api/agents'
import { deleteChannel, listChannels, restartChannel, saveChannel, setChannelEnabled, type ChannelView, type PendingAction } from '../api/channels'
import { Identity } from '../components/management-list'
import { ChannelInbox } from '../components/channel-inbox'
import { Select } from '../components/saas-ui/select'
import { ConfirmDialog } from '../components/saas-ui/confirm-dialog'
import { DataListPage } from '../components/saas-ui/data-list-page'
import { FieldGroup, FormDialog, SwitchField } from '../components/saas-ui/form-dialog'
import { useCollection } from '../hooks/use-collection'
import { useEditor } from '../hooks/use-editor'
import { useListQuery } from '../hooks/use-list-query'

const pendingOptions = [
  { value: 'REPLAY', label: '立即补处理' },
  { value: 'IGNORE', label: '清空忽略' },
]

type Draft = { name: string; agentId: string; appId: string; appSecret: string; enabled: boolean; pendingAction: PendingAction }
const empty: Draft = { name: '', agentId: '', appId: '', appSecret: '', enabled: false, pendingAction: 'REPLAY' }
const toDraft = (item: ChannelView): Draft => ({ ...empty, name: item.name, agentId: item.agentId === null ? '' : String(item.agentId), enabled: item.enabled })
const loadAgents = (signal: AbortSignal) => listAgents({}, signal)

function runtimeBadge(item: ChannelView) {
  const labels = { STOPPED: '已停止', CONNECTING: '连接中', CONNECTED: '已连接', ERROR: '连接异常' }
  return <span className={'af-badge' + (item.runtimeStatus === 'CONNECTED' ? ' af-badge-success' : item.runtimeStatus === 'ERROR' ? ' af-badge-danger' : ' af-badge-warning')}><span className='af-dot' />{labels[item.runtimeStatus]}</span>
}

export function ChannelsPage() {
  const query = useListQuery()
  const { keyword, enabled } = query.filters
  const data = useCollection(useCallback((signal: AbortSignal) => listChannels(keyword, enabled, signal), [keyword, enabled]))
  const agents = useCollection(loadAgents)
  const editor = useEditor(empty, toDraft, data.reload)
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

  const reloadRef = useRef(data.reload)
  reloadRef.current = data.reload
  const hasEnabledChannels = data.rows.some((item) => item.enabled)
  useEffect(() => {
    if (!hasEnabledChannels || data.loading || editor.dialog.open || target || inbox || busy) return
    const timer = window.setInterval(() => {
      if (document.visibilityState === 'visible') reloadRef.current()
    }, 15000)
    function onVisibilityChange() {
      if (document.visibilityState === 'visible') reloadRef.current()
    }
    document.addEventListener('visibilitychange', onVisibilityChange)
    return () => {
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', onVisibilityChange)
    }
  }, [hasEnabledChannels, data.loading, editor.dialog.open, target, inbox, busy])

  async function perform() {
    if (!target || busy) return
    setBusy(true)
    setError('')
    try {
      const { item, action } = target
      if (action === 'delete') await deleteChannel(item.id)
      else if (action === 'restart') await restartChannel(item.id)
      else await setChannelEnabled(item.id, !item.enabled, pendingAction)
      editor.setNotice(action === 'restart' ? '已发起渠道「' + item.name + '」重连' : '已' + (action === 'delete' ? '删除' : item.enabled ? '停用' : '启用') + '渠道「' + item.name + '」')
      setTarget(null)
      data.reload()
    } catch (e) {
      setError(e instanceof Error ? e.message : '操作失败')
      setTarget(null)
    } finally { setBusy(false) }
  }
  function request(item: ChannelView, action: 'toggle' | 'delete' | 'restart') {
    setError('')
    setPendingAction('REPLAY')
    setTarget({ item, action })
  }
  function save() {
    if (!draft.name.trim()) { editor.setError('请填写渠道名称'); return }
    if (!editing && (!draft.appId.trim() || !draft.appSecret.trim())) { editor.setError('请填写 App ID 和 App Secret'); return }
    const payload = {
      name: draft.name.trim(), type: 'FEISHU' as const,
      agentId: draft.agentId ? Number(draft.agentId) : null,
      appId: draft.appId.trim() || undefined, appSecret: draft.appSecret.trim() || undefined,
      enabled: draft.enabled, pendingAction: draft.pendingAction,
    }
    void editor.save(() => saveChannel(editing?.id ?? null, payload), '已' + (editing ? '更新' : '创建') + '渠道「' + payload.name + '」')
  }
  return <>
    <DataListPage title='渠道管理' query={query} data={{ ...data, loading: data.loading && data.rows.length === 0 }} searchLabel='搜索渠道名称'
      refreshing={data.loading && data.rows.length === 0} onRefresh={data.reload}
      actions={<button type='button' className='su-primary' onClick={() => editor.create()}><Plus size={16} />新建渠道</button>}
      status={editor.notice && <span role='status'><CircleCheck size={15} />{editor.notice}</span>}
      failure={(error || data.error) && <div className='af-alert-box' role='alert'>{error || data.error}<button type='button' onClick={() => { setError(''); data.reload() }}>重试</button></div>}
      empty={<div className='af-empty'><Inbox size={24} /><strong>{query.hasFilters ? '没有匹配的渠道' : '暂未配置渠道'}</strong>{query.hasFilters ? <button type='button' className='af-link-btn' onClick={query.clear}>清除筛选</button> : <span>新建飞书渠道以接收消息。</span>}</div>}
      columns={[
        { id: 'name', label: '渠道名称', mobile: 'title', cell: (item) => <Identity name={item.name} detail={item.configSummary} /> },
        { id: 'type', label: '类型', width: '5rem', cell: () => <span className='af-badge'>飞书</span> },
        { id: 'agent', label: '绑定 Agent', cell: (item) => item.agentId === null ? <span className='af-muted'>未绑定</span> : <div>{item.agentName ?? '#' + item.agentId}{item.agentEnabled === false && <div className='af-badge af-badge-warning'>已停用</div>}</div> },
        { id: 'runtime', label: '连接状态', mobile: 'badge', cell: (item) => <div>{runtimeBadge(item)}{item.lastError && <div className='af-detail' title={item.lastError}>{item.lastError}</div>}</div> },
        { id: 'pending', label: '待处理', width: '5rem', cell: (item) => item.pendingCount },
        { id: 'enabled', label: '启用状态', width: '6rem', cell: (item) => <span className='af-badge'>{item.enabled ? '已启用' : '已停用'}</span> },
        { id: 'actions', label: '操作', mobile: 'action', width: '14rem', cell: (item) => <div className='af-row-actions channel-actions'>
          <button type='button' onClick={() => editor.edit(item)}>编辑</button>
          <button type='button' onClick={() => openInbox(item.id)}>收件箱</button>
          <button type='button' disabled={busy} onClick={() => request(item, 'toggle')}>{item.enabled ? '停用' : '启用'}</button>
          {item.enabled && <button type='button' aria-label={'重连 ' + item.name} title='重连' onClick={() => request(item, 'restart')}><RefreshCw size={15} /></button>}
          <button type='button' onClick={() => request(item, 'delete')}>删除</button>
        </div> },
      ]}
    />
    <FormDialog {...editor.dialog} title={editing ? '编辑渠道 · ' + editing.name : '新建渠道'}
      labels={{ cancel: '取消', save: editing ? '保存修改' : '创建渠道', saving: '保存中...' }} onSave={save}>
      <FieldGroup title='基本信息'>
        <label><span>渠道名称 *</span><input required maxLength={64} value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} placeholder='例如，研发支持飞书机器人' /></label>
        <label><span>渠道类型</span><Select value='FEISHU' options={[{ value: 'FEISHU', label: '飞书' }]} onValueChange={() => {}} /></label>
        <label><span>绑定 Agent</span><Select value={draft.agentId} onValueChange={(agentId) => setDraft({ ...draft, agentId })}
          options={[
            { value: '', label: '暂不绑定' },
            ...agents.rows.map((agent) => ({ value: String(agent.id), label: agent.name + (agent.enabled ? '' : '（已停用）') })),
            ...(draft.agentId && !agents.rows.some((a) => String(a.id) === draft.agentId)
              ? [{ value: draft.agentId, label: '#' + draft.agentId }] : []),
          ]} /></label>
        {agents.error && <div role='alert'>{agents.error}<button type='button' onClick={agents.reload}>重试</button></div>}
      </FieldGroup>
      <FieldGroup paired title='飞书凭据'>
        <label><span>App ID</span><input autoComplete='off' value={draft.appId} placeholder={editing ? '留空则保持不变' : '请输入 App ID'} onChange={(e) => setDraft({ ...draft, appId: e.target.value })} /></label>
        <label><span>App Secret</span><input type='password' autoComplete='new-password' value={draft.appSecret} placeholder={editing ? '留空则保持不变' : '请输入 App Secret'} onChange={(e) => setDraft({ ...draft, appSecret: e.target.value })} /></label>
      </FieldGroup>
      <FieldGroup title='运行设置'>
        <SwitchField label='启用渠道' checked={draft.enabled} onChange={(value) => setDraft({ ...draft, enabled: value })} />
        <label><span>待处理消息</span><Select value={draft.pendingAction}
          options={editing?.pendingCount ? pendingOptions : pendingOptions.slice(0, 1)}
          onValueChange={(value) => setDraft({ ...draft, pendingAction: value === 'IGNORE' ? 'IGNORE' : 'REPLAY' })} /><small>{draft.pendingAction === 'IGNORE' ? '保存后立即忽略积压消息，此操作不可撤销。' : '绑定可用 Agent 后，按所选方式处理积压消息。'}</small></label>
      </FieldGroup>
    </FormDialog>
    <ConfirmDialog open={!!target && !(target.action === 'toggle' && !target.item.enabled && target.item.pendingCount > 0)} title={target ? (target.action === 'delete' ? '删除' : target.action === 'restart' ? '重连' : target.item.enabled ? '停用' : '启用') + '渠道「' + target.item.name + '」？' : ''}
      description={target?.action === 'delete' ? '删除后无法恢复。' : target?.action === 'restart' ? '将断开并重新建立飞书连接。' : '确认变更渠道启用状态。'}
      confirmLabel='确认操作' busy={busy} onConfirm={() => void perform()} onCancel={() => setTarget(null)} />
    {target?.action === 'toggle' && !target.item.enabled && target.item.pendingCount > 0 && <PendingChoice name={target.item.name} value={pendingAction} onChange={setPendingAction} busy={busy} onConfirm={() => void perform()} onCancel={() => setTarget(null)} />}
    {inbox && <ChannelInbox channel={inbox} onClose={() => { openInbox(null); data.reload() }} onChanged={data.reload} />}
  </>
}

function PendingChoice({ name, value, onChange, busy, onConfirm, onCancel }: {
  name: string; value: PendingAction; onChange: (value: PendingAction) => void; busy: boolean; onConfirm: () => void; onCancel: () => void
}) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const node = ref.current
    node?.showModal()
    return () => node?.close()
  }, [])
  return <dialog ref={ref} className='af-confirm-dialog' aria-label='启用渠道' onCancel={(e) => { e.preventDefault(); if (!busy) onCancel() }}>
    <h2>启用渠道「{name}」？</h2>
    <p>请选择积压消息的处理方式。</p>
    <label>积压消息处理方式 <Select value={value} disabled={busy} options={pendingOptions}
      onValueChange={(action) => onChange(action === 'IGNORE' ? 'IGNORE' : 'REPLAY')} /></label>
    <div className='af-confirm-actions'><button type='button' disabled={busy} onClick={onCancel}>取消</button><button type='button' className='su-primary' disabled={busy} onClick={onConfirm}>{busy ? '处理中...' : '确认启用'}</button></div>
  </dialog>
}
