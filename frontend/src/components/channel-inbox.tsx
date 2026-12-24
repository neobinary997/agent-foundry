import { useEffect, useRef, useState } from 'react'
import { Link, useLocation, useSearchParams } from 'react-router'
import { ChevronLeft, ChevronRight, CircleCheck, CircleMinus, CircleX, Clock3, Hourglass, Loader, RefreshCw, TimerOff } from 'lucide-react'
import { Alert } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button, buttonVariants } from '@/components/ui/button'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import { Dialog, DialogContent, DialogFooter } from '@/components/ui/dialog'
import { Empty, EmptyDescription } from '@/components/ui/empty'
import { Label } from '@/components/ui/label'
import { Pagination } from '@/components/ui/pagination'
import { listInbox, processInbox, type ChannelView, type InboxPage, type InboxStatus, type PendingAction } from '../api/channels'
import { ModalHeader } from './saas-ui/form-dialog'
import { Select } from './saas-ui/select'
import { ConfirmDialog } from './saas-ui/confirm-dialog'

const statuses = {
  PENDING_AGENT: { label: '等待 Agent', tone: 'af-badge-warning', icon: Hourglass },
  QUEUED: { label: '排队中', tone: 'af-badge-info', icon: Clock3 },
  PROCESSING: { label: '处理中', tone: 'af-badge-info', icon: Loader },
  COMPLETED: { label: '已完成', tone: 'af-badge-success', icon: CircleCheck },
  FAILED: { label: '失败', tone: 'af-badge-danger', icon: CircleX },
  EXPIRED: { label: '已过期', tone: 'af-badge-warning', icon: TimerOff },
  IGNORED: { label: '已忽略', tone: '', icon: CircleMinus },
} satisfies Record<InboxStatus, { label: string; tone: string; icon: typeof CircleCheck }>

function InboxStatusBadge({ status }: { status: InboxStatus }) {
  const badge = statuses[status]
  if (!badge) return <Badge variant='secondary' className='af-badge'>{status}</Badge>
  const Icon = badge.icon
  return <Badge variant='secondary' className={`af-badge ${badge.tone}`}><Icon size={13} aria-hidden='true' />{badge.label}</Badge>
}

function senderLabel(name: string | null, id: string) {
  const label = name?.trim()
  // 旧消息可能没有姓名，也可能保存了 open_id 的前 8 位。
  if (label && label !== id && label !== id.slice(0, 8)) return label
  return '飞书用户 · ' + id.slice(-6)
}

function formatTime(value: string | null) {
  if (!value) return '—'
  const date = new Date(/[zZ]|[+-]\d\d:\d\d$/.test(value) ? value : value + 'Z')
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN', { hour12: false })
}

export function ChannelInbox({ channel, onClose, onChanged }: { channel: ChannelView; onClose: () => void; onChanged: () => void }) {
  const silentRefresh = useRef(false)
  const location = useLocation()
  const [params, setParams] = useSearchParams()
  const rawStatus = params.get('inboxStatus') ?? ''
  const status = Object.keys(statuses).includes(rawStatus) ? rawStatus : ''
  const rawPage = Number(params.get('inboxPage') ?? 1)
  const page = Number.isSafeInteger(rawPage) && rawPage > 0 ? rawPage : 1
  const rawSize = Number(params.get('inboxSize') ?? 20)
  const size = [10, 20, 50, 100].includes(rawSize) ? rawSize : 20
  function updateQuery(changes: Record<string, string>) {
    const next = new URLSearchParams(params)
    for (const [key, value] of Object.entries(changes)) {
      if (value) next.set(key, value)
      else next.delete(key)
    }
    setParams(next, { replace: true })
  }
  function setStatus(value: string) { updateQuery({ inboxStatus: value, inboxPage: '' }) }
  function setPage(value: number) { updateQuery({ inboxPage: value > 1 ? String(value) : '' }) }
  function setSize(value: number) { updateQuery({ inboxSize: String(value), inboxPage: '' }) }
  const [revision, setRevision] = useState(0)
  const [result, setResult] = useState<InboxPage | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [action, setAction] = useState<PendingAction | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    const controller = new AbortController()
    const silent = silentRefresh.current
    silentRefresh.current = false
    if (!silent) setLoading(true)
    setError('')
    listInbox(channel.id, status, page, size, controller.signal).then(
      (data) => {
        if (controller.signal.aborted) return
        const last = Math.max(1, Math.ceil(data.total / size))
        if (page > last) setPage(last)
        else setResult(data)
        setLoading(false)
      },
      (e: unknown) => {
        if (controller.signal.aborted) return
        setError(e instanceof Error ? e.message : '加载收件箱失败')
        setLoading(false)
      },
    )
    return () => controller.abort()
  }, [channel.id, status, page, size, revision])

  useEffect(() => {
    if (busy || action || loading) return
    function refreshVisible() {
      if (document.visibilityState !== 'visible') return
      silentRefresh.current = true
      setRevision((v) => v + 1)
    }
    const timer = window.setInterval(refreshVisible, 15000)
    document.addEventListener('visibilitychange', refreshVisible)
    return () => {
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', refreshVisible)
    }
  }, [busy, action, loading])

  async function perform() {
    if (!action || busy) return
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const count = await processInbox(channel.id, action)
      setNotice('已' + (action === 'REPLAY' ? '补处理' : '忽略') + ' ' + count + ' 条待处理消息')
      setRevision((v) => v + 1)
      onChanged()
    } catch (e) {
      setError(e instanceof Error ? e.message : '处理失败')
    } finally {
      setBusy(false)
      setAction(null)
    }
  }
  const pages = Math.max(1, Math.ceil((result?.total ?? 0) / size))
  return (
    <Dialog open onOpenChange={(next) => { if (!next && !busy && !action) onClose() }}>
      <DialogContent className='su-modal channel-inbox' data-size='large' showCloseButton={false}>
        <div className='su-modal-form'>
          <ModalHeader title={'渠道收件箱 · ' + channel.name} description='查看入站消息及处理状态' busy={busy} />
          <div className='su-scroll su-modal-body channel-inbox-body'>
            <div className='channel-inbox-toolbar'>
              <Label>状态 <Select value={status} onValueChange={(value) => { setStatus(value); setResult(null) }}
                options={[
                  { value: '', label: '全部状态' },
                  ...Object.entries(statuses).map(([value, { label }]) => ({ value, label })),
                ]} /></Label>
              <Button variant='ghost' size='icon' aria-label='刷新收件箱' disabled={loading} onClick={() => setRevision((v) => v + 1)}><RefreshCw size={15} /></Button>
            </div>
            {notice && <p role='status'>{notice}</p>}
            {error && <Alert className='af-alert-box' variant='destructive'>{error}<Button variant='outline' onClick={() => setRevision((v) => v + 1)}>刷新</Button></Alert>}
            <div aria-busy={loading}>
              {loading && !result ? <p role='status'>正在加载收件箱…</p> : !result?.items.length ? <Empty><EmptyDescription>暂无匹配的消息</EmptyDescription></Empty> :
                <ul className='channel-inbox-items'>{result.items.map((item) => <li key={item.id}>
                  <div className='channel-inbox-heading'>
                    <strong>{senderLabel(item.senderName, item.senderId)}</strong>
                    <InboxStatusBadge status={item.status} />
                  </div>
                  <p className='channel-inbox-content'>{item.content}</p>
                  <small className='af-muted'>{formatTime(item.receivedAt)} · {item.chatType === 'DM' ? '私聊' : item.chatType === 'GROUP' ? '群聊' : item.chatType}</small>
                  {item.statusReason && <p className='channel-inbox-reason'><strong>处理说明</strong> {item.statusReason}</p>}
                  {item.runId !== null && <div><Link className={buttonVariants({ variant: 'link', className: 'px-0' })} to={`/runs?runId=${item.runId}&channelId=${channel.id}&fromInbox=${channel.id}`} state={{ returnTo: location.pathname + location.search }}>查看运行 #{item.runId}</Link></div>}
                  <Collapsible>
                    <CollapsibleTrigger>消息详情</CollapsibleTrigger>
                    <CollapsibleContent><dl>
                      <div><dt>消息 ID</dt><dd>{item.externalMessageId}</dd></div>
                      <div><dt>入站会话键</dt><dd>{item.sessionKey}</dd></div>
                      <div><dt>执行会话键</dt><dd>{item.executionSessionKey ??
                        (item.status === 'PENDING_AGENT' ? '待分派' : item.status === 'QUEUED' ? '等待执行' : '—')}</dd></div>
                      <div><dt>会话 ID</dt><dd>{item.externalChatId}</dd></div>
                      <div><dt>发送者 ID</dt><dd>{item.senderId}</dd></div>
                      <div><dt>处理 Agent</dt><dd>{item.boundAgentId == null ? '—' : `Agent #${item.boundAgentId}`}</dd></div>
                      <div><dt>运行 ID</dt><dd>{item.runId ?? '—'}</dd></div>
                      <div><dt>处理时间</dt><dd>{formatTime(item.processedAt)}</dd></div>
                    </dl></CollapsibleContent>
                  </Collapsible>
                </li>)}</ul>}
            </div>
            <Pagination className='su-pagination flex-wrap justify-start' aria-label='收件箱分页'>
              <span>共 {result?.total ?? 0} 条</span>
              <Select aria-label='每页消息数' value={String(size)}
                onValueChange={(value) => { setSize(Number(value)); setResult(null) }}
                options={[10, 20, 50, 100].map((n) => ({ value: String(n), label: '每页 ' + n + ' 条' }))} />
              <Button variant='ghost' size='icon' aria-label='上一页' disabled={page <= 1 || loading} onClick={() => { setPage(page - 1); setResult(null) }}><ChevronLeft size={16} /></Button>
              <span aria-live='polite' className='su-page-index'>{page} / {pages}</span>
              <Button variant='ghost' size='icon' aria-label='下一页' disabled={page >= pages || loading} onClick={() => { setPage(page + 1); setResult(null) }}><ChevronRight size={16} /></Button>
            </Pagination>
          </div>
          <DialogFooter className='su-footer su-modal-footer m-0 flex-row'>
            <Button variant='outline' disabled={busy} onClick={() => setAction('REPLAY')}>补处理待办</Button>
            <Button variant='outline' disabled={busy} onClick={() => setAction('IGNORE')}>忽略待办</Button>
            <Button variant='outline' onClick={onClose} disabled={busy}>关闭</Button>
          </DialogFooter>
        </div>
      </DialogContent>
      <ConfirmDialog open={action !== null} title={action === 'REPLAY' ? '补处理待办消息？' : '忽略待办消息？'}
        description={action === 'REPLAY' ? '将向当前渠道绑定的可用 Agent 投递待处理消息，超过 24 小时的消息将过期。' : '将忽略当前渠道的待处理消息，此操作无法恢复。'}
        confirmLabel={action === 'REPLAY' ? '确认补处理' : '确认忽略'} danger={action === 'IGNORE'} busy={busy}
        onConfirm={() => void perform()} onCancel={() => setAction(null)} />
    </Dialog>
  )
}
