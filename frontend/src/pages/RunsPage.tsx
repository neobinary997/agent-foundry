import { useCallback, useEffect, useState, type CSSProperties } from 'react'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router'
import { Activity, Inbox, MessageSquareCode, MessagesSquare, RefreshCw, X } from 'lucide-react'
import { Alert } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Empty, EmptyDescription, EmptyMedia, EmptyTitle } from '@/components/ui/empty'
import {
  Table, TableBody, TableCaption, TableCell, TableHead, TableHeader, TableRow,
} from '@/components/ui/table'
import { Hint } from '@/components/saas-ui/hint'
import { ListSkeleton } from '../components/saas-ui/data-list-page'
import { SectionPage } from '../components/saas-ui/section-page'
import { ListFilter, Pagination } from '../components/saas-ui/list-controls'
import { RunDetailDialog } from '../components/run-detail-dialog'
import { useCollection } from '../hooks/use-collection'
import { listChannels } from '../api/channels'
import { listAgents } from '../api/agents'
import { listRuns, type AgentRunView, type PageResult } from '../api/runs'

const STATUS_OPTIONS = [
  { value: 'COMPLETED', label: '已完成' },
  { value: 'RUNNING', label: '运行中' },
  { value: 'MAX_STEPS_EXCEEDED', label: '达到步数上限' },
  { value: 'TIMEOUT', label: '执行超时' },
  { value: 'FAILED', label: '执行失败' },
  { value: 'QUEUED', label: '排队中' },
]

const SOURCE_OPTIONS = [
  { value: 'PLAYGROUND', label: 'Playground' },
  { value: 'CHANNEL', label: 'IM 渠道' },
]

const loadChannels = (signal: AbortSignal) => listChannels('', '', signal)
const loadAgents = (signal: AbortSignal) => listAgents({}, signal)

function renderStatusBadge(status: string) {
  const warning = ['RUNNING', 'QUEUED', 'MAX_STEPS_EXCEEDED'].includes(status)
  const tone = status === 'COMPLETED' ? 'success' : warning ? 'warning' : 'danger'
  const text = status === 'TIMEOUT' ? '超时' : status === 'FAILED' ? '失败'
    : STATUS_OPTIONS.find((option) => option.value === status)?.label ?? '失败'
  return (
    <Badge variant='secondary' className={'af-badge af-badge-' + tone}>
      <span className='af-dot' aria-hidden='true' />{text}
    </Badge>
  )
}

function sourceMeta(sourceType: string | null) {
  switch (sourceType) {
    case 'PLAYGROUND':
      return { label: 'Playground', icon: MessageSquareCode, tone: 'var(--tone-emerald)' }
    case 'FEISHU':
    case 'CHANNEL':
      return { label: 'IM 渠道', icon: MessagesSquare, tone: 'var(--tone-slate)' }
    default:
      return { label: sourceType || '会话运行', icon: Activity, tone: 'var(--tone-indigo)' }
  }
}

function formatUtcTime(iso: string | null) {
  if (!iso) return '—'
  const date = new Date(iso.endsWith('Z') ? iso : `${iso}Z`)
  if (Number.isNaN(date.getTime())) return iso
  return date.toLocaleString('zh-CN', { hour12: false })
}

export function RunsPage() {
  const [params, setParams] = useSearchParams()
  const location = useLocation()
  const navigate = useNavigate()
  const fromInbox = params.get('fromInbox') ?? ''
  const returnTo = typeof location.state?.returnTo === 'string' && location.state.returnTo.startsWith('/channels?')
    ? location.state.returnTo : '/channels?inboxId=' + fromInbox
  const agents = useCollection(loadAgents)
  const channels = useCollection(loadChannels)
  const channelId = params.get('channelId') ?? ''
  const rawRunId = params.get('runId') ?? ''
  const runId = /^[1-9]\d*$/.test(rawRunId) && Number.isSafeInteger(Number(rawRunId)) ? Number(rawRunId) : null
  const agentId = params.get('agentId') ?? ''
  const status = params.get('status') ?? ''
  const sourceType = params.get('sourceType') ?? ''
  const page = Math.max(1, Number(params.get('page') ?? '1') || 1)
  const pageSize = 20

  const [revision, setRevision] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<PageResult<AgentRunView>>({
    items: [],
    total: 0,
    page: 1,
    pageSize,
  })

  const updateParam = useCallback((key: string, value: string) => {
    const next = new URLSearchParams(params)
    if (key !== 'page' && key !== 'runId') next.delete('page')
    if (value) next.set(key, value)
    else next.delete(key)
    setParams(next, { replace: key !== 'runId' })
  }, [params, setParams])

  useEffect(() => {
    const controller = new AbortController()
    setLoading(true)
    setError(null)
    listRuns({ agentId, channelId, status, sourceType, page, pageSize }, controller.signal).then(
      (data) => {
        if (!controller.signal.aborted) {
          setResult(data)
          setLoading(false)
        }
      },
      (err: unknown) => {
        if (!controller.signal.aborted) {
          setError(err instanceof Error ? err.message : '加载运行记录失败')
          setLoading(false)
        }
      },
    )
    return () => controller.abort()
  }, [agentId, channelId, status, sourceType, page, pageSize, revision])

  const totalPages = Math.max(1, Math.ceil(result.total / pageSize))
  const hasFilters = Boolean(agentId || channelId || status || sourceType)

  return (
    <>
      <SectionPage
        title='运行记录'
        subtitle='检索每一次 Agent 执行的步数、知识库召回、工具调用与 Token 消耗轨迹。'
        innerScroll
        footer={
          <Pagination total={result.total} page={page} pages={totalPages} disabled={loading}
            onPageChange={(value) => updateParam('page', String(value))} />
        }
      >
        {/^[1-9]\d*$/.test(fromInbox) && (
          <Button variant='link' nativeButton={false} className='af-link-btn self-start' render={<Link to={returnTo} />}>
            返回渠道收件箱
          </Button>
        )}
        <div className='su-toolbar'>
          <ListFilter
            label='Agent'
            value={agentId}
            options={agents.rows.map((a) => ({ value: String(a.id), label: a.name }))}
            onSelect={(value) => updateParam('agentId', value)}
          />
          <ListFilter label='渠道' value={channelId}
            options={channels.rows.map((c) => ({ value: String(c.id), label: c.name }))}
            onSelect={(value) => updateParam('channelId', value)} />
          <ListFilter
            label='状态'
            value={status}
            options={STATUS_OPTIONS}
            onSelect={(value) => updateParam('status', value)}
          />
          <ListFilter
            label='来源'
            value={sourceType}
            options={SOURCE_OPTIONS}
            onSelect={(value) => updateParam('sourceType', value)}
          />
          {hasFilters && (
            <Button
              type='button'
              variant='ghost' className='su-clear' aria-label='清除筛选'
              onClick={() => setParams(new URLSearchParams(), { replace: true })}
            >
              <X size={15} /><span>清除筛选</span>
            </Button>
          )}
          <div className='su-view-options'>
            <Button
              type='button'
              variant='ghost' size='icon'
              aria-label='刷新'
              disabled={loading}
              onClick={() => setRevision((v) => v + 1)}
            >
              <RefreshCw size={15} className={loading ? 'su-spin' : undefined} aria-hidden='true' />
            </Button>
          </div>
        </div>

        {error && (
          <Alert variant='destructive' className='af-alert-box'>
            <span>{error}</span>
            <Button type='button' variant='outline' onClick={() => setRevision((v) => v + 1)}>重试</Button>
          </Alert>
        )}

        <div className='su-scroll su-results' aria-busy={loading}>
          {loading && result.items.length === 0 ? (
            <ListSkeleton title='运行记录' />
          ) : (
            <Table className='su-table su-runs-table' data-empty={result.items.length === 0}>
              <TableCaption className='sr-only mt-0'>Agent 运行记录列表</TableCaption>
              <colgroup>
                <col style={{ width: '21%' }} />
                <col />
                <col style={{ width: '10rem' }} />
                <col style={{ width: '15%' }} />
                <col style={{ width: '7.5rem' }} />
                <col style={{ width: '5rem' }} />
              </colgroup>
              <TableHeader>
                <TableRow>
                  <TableHead scope='col'>Agent / 来源</TableHead>
                  <TableHead scope='col'>触发输入</TableHead>
                  <TableHead scope='col'>步数 / 工具 / Tokens</TableHead>
                  <TableHead scope='col'>耗时 / 时间</TableHead>
                  <TableHead scope='col'>状态</TableHead>
                  <TableHead scope='col'>操作</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {result.items.length === 0 ? (
                  <TableRow>
                    <TableCell colSpan={6}>
                      <Empty className='af-empty'>
                        <EmptyMedia><Inbox size={24} aria-hidden='true' /></EmptyMedia>
                        <EmptyTitle>暂无运行记录</EmptyTitle>
                        <EmptyDescription>在 Playground 发起对话后，每次任务执行的步数、工具调用与 Token 消耗将在此记录。</EmptyDescription>
                      </Empty>
                    </TableCell>
                  </TableRow>
                ) : (
                  result.items.map((run) => {
                    const source = sourceMeta(run.sourceType)
                    const SourceIcon = source.icon
                    return (
                      <TableRow key={run.id}>
                        <TableCell>
                          <div className='af-identity'>
                            <span
                              className='af-icon-badge size-7.5 rounded-(--radius-control)'
                              style={{ '--badge-tone': source.tone } as CSSProperties}
                              aria-hidden='true'
                            >
                              <SourceIcon className='size-3.5' />
                            </span>
                            <div>
                              <Hint text={run.agentName ?? ''}>
                                <div className='af-name'>
                                  {run.agentName ?? `Agent #${run.agentId}`}
                                </div>
                              </Hint>
                              <div className='af-detail af-mono'>
                                #{run.id} · {source.label} · {run.modelDisplayName ?? run.modelCode ?? '—'}
                              </div>
                            </div>
                          </div>
                        </TableCell>
                        <TableCell>
                          <Hint text={run.triggerPreview ?? ''}>
                            <div className='af-truncate'>
                              {run.triggerPreview ?? '—'}
                            </div>
                          </Hint>
                          {run.errorMessage && (
                            <Hint text={run.errorMessage}>
                              <div className='af-field-error af-truncate'>
                                {run.errorMessage}
                              </div>
                            </Hint>
                          )}
                        </TableCell>
                        <TableCell className='af-muted af-mono'>
                          {run.stepsCount} 步 · {run.toolCallsCount} 工具<br />
                          {run.promptTokens} / {run.completionTokens}
                        </TableCell>
                        <TableCell className='af-muted'>
                          <div className='af-mono text-foreground'>{run.durationMs != null ? `${run.durationMs} ms` : '—'}</div>
                          <div className='text-xs tabular-nums'>{formatUtcTime(run.createdAt)}</div>
                        </TableCell>
                        <TableCell>{renderStatusBadge(run.status)}</TableCell>
                        <TableCell>
                          <Button type='button' variant='link' className='af-link-btn' onClick={() => updateParam('runId', String(run.id))}>
                            详情
                          </Button>
                        </TableCell>
                      </TableRow>
                    )
                  })
                )}
              </TableBody>
            </Table>
          )}
        </div>
      </SectionPage>

      {runId !== null && (
        <RunDetailDialog key={runId} runId={runId} onClose={() => {
          if (/^[1-9]\d*$/.test(fromInbox)) {
            navigate(returnTo, { replace: true })
            return
          }
          const next = new URLSearchParams(params)
          next.delete('runId')
          setParams(next, { replace: true })
        }} />
      )}
    </>
  )
}
