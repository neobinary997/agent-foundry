import { useCallback, useEffect, useState } from 'react'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router'
import { ChevronLeft, ChevronRight, Inbox, RefreshCw } from 'lucide-react'
import { SectionPage } from '../components/saas-ui/section-page'
import { ListFilter } from '../components/saas-ui/list-controls'
import { RunDetailDrawer } from '../components/run-detail-drawer'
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
  switch (status) {
    case 'COMPLETED':
      return <span className='af-badge af-badge-success'><span className='af-dot' aria-hidden='true' />已完成</span>
    case 'RUNNING':
    case 'QUEUED':
      return <span className='af-badge af-badge-warning'><span className='af-dot' aria-hidden='true' />{status === 'RUNNING' ? '运行中' : '排队中'}</span>
    case 'MAX_STEPS_EXCEEDED':
      return <span className='af-badge af-badge-warning'><span className='af-dot' aria-hidden='true' />达到步数上限</span>
    case 'TIMEOUT':
      return <span className='af-badge af-badge-danger'><span className='af-dot' aria-hidden='true' />超时</span>
    default:
      return <span className='af-badge af-badge-danger'><span className='af-dot' aria-hidden='true' />失败</span>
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
        innerScroll
        footer={
          <div className='su-pagination'>
            <span>共 {result.total} 条</span>
            <button
              type='button'
              className='su-icon-button'
              aria-label='上一页'
              disabled={page <= 1}
              onClick={() => updateParam('page', String(page - 1))}
            >
              <ChevronLeft size={16} aria-hidden='true' />
            </button>
            <span className='su-page-index'>{page} / {totalPages}</span>
            <button
              type='button'
              className='su-icon-button'
              aria-label='下一页'
              disabled={page >= totalPages}
              onClick={() => updateParam('page', String(page + 1))}
            >
              <ChevronRight size={16} aria-hidden='true' />
            </button>
          </div>
        }
      >
        {/^[1-9]\d*$/.test(fromInbox) && <Link className='af-link-btn' to={returnTo}>返回渠道收件箱</Link>}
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
            <button
              type='button'
              className='su-clear'
              onClick={() => setParams(new URLSearchParams(), { replace: true })}
            >
              <span>清除筛选</span>
            </button>
          )}
          <div className='su-view-options'>
            <button
              type='button'
              className='su-icon-button'
              aria-label='刷新'
              disabled={loading}
              onClick={() => setRevision((v) => v + 1)}
            >
              <RefreshCw size={15} className={loading ? 'su-spin' : undefined} aria-hidden='true' />
            </button>
          </div>
        </div>

        {error && (
          <div className='af-alert-box' role='alert'>
            <span>{error}</span>
            <button type='button' onClick={() => setRevision((v) => v + 1)}>重试</button>
          </div>
        )}

        <div className='su-scroll su-results' aria-busy={loading}>
          {loading && result.items.length === 0 ? (
            <div className='af-skeleton-list' role='status'>
              {[1, 2, 3].map((k) => <div key={k} className='af-skeleton-row' aria-hidden='true' />)}
            </div>
          ) : (
            <table className='su-table' data-empty={result.items.length === 0}>
              <caption className='su-sr'>Agent 运行记录列表</caption>
              <colgroup>
                <col style={{ width: '6rem' }} />
                <col style={{ width: '16%' }} />
                <col />
                <col style={{ width: '14%' }} />
                <col style={{ width: '14%' }} />
                <col style={{ width: '8rem' }} />
                <col style={{ width: '5.5rem' }} />
              </colgroup>
              <thead>
                <tr>
                  <th scope='col'>Run ID</th>
                  <th scope='col'>Agent / 模型</th>
                  <th scope='col'>触发输入</th>
                  <th scope='col'>步数 / 工具 / Tokens</th>
                  <th scope='col'>耗时 / 时间</th>
                  <th scope='col'>状态</th>
                  <th scope='col'>操作</th>
                </tr>
              </thead>
              <tbody>
                {result.items.length === 0 ? (
                  <tr>
                    <td colSpan={7}>
                      <div className='af-empty'>
                        <Inbox size={24} aria-hidden='true' />
                        <strong>暂无运行记录</strong>
                        <span>在 Playground 发起对话后，每次任务执行的步数、工具调用与 Token 消耗将在此记录。</span>
                      </div>
                    </td>
                  </tr>
                ) : (
                  result.items.map((run) => (
                    <tr key={run.id}>
                      <td className='af-mono'>#{run.id}</td>
                      <td>
                        <div className='af-truncate' title={run.agentName ?? ''}>
                          {run.agentName ?? `Agent #${run.agentId}`}
                        </div>
                        <div className='af-mono af-muted af-truncate'>
                          {run.modelDisplayName ?? run.modelCode ?? '—'}
                        </div>
                      </td>
                      <td>
                        <div className='af-truncate' title={run.triggerPreview ?? ''}>
                          {run.triggerPreview ?? '—'}
                        </div>
                        {run.errorMessage && (
                          <div className='af-field-error af-truncate' title={run.errorMessage}>
                            {run.errorMessage}
                          </div>
                        )}
                      </td>
                      <td className='af-muted af-mono'>
                        {run.stepsCount} 步 · {run.toolCallsCount} 工具<br />
                        {run.promptTokens} / {run.completionTokens}
                      </td>
                      <td className='af-muted'>
                        <div className='af-mono'>{run.durationMs != null ? `${run.durationMs} ms` : '—'}</div>
                        <div style={{ fontSize: '0.75rem' }}>{formatUtcTime(run.createdAt)}</div>
                      </td>
                      <td>{renderStatusBadge(run.status)}</td>
                      <td>
                        <button type='button' className='af-link-btn' onClick={() => updateParam('runId', String(run.id))}>
                          详情
                        </button>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          )}
        </div>
      </SectionPage>

      {runId !== null && (
        <RunDetailDrawer key={runId} runId={runId} onClose={() => {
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
