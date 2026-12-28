import { useCallback, useEffect, useMemo, useState, type CSSProperties } from 'react'
import { Link, useNavigate } from 'react-router'
import {
  Activity,
  AlertTriangle,
  ArrowUpRight,
  BookOpen,
  Bot,
  Cpu,
  History,
  MessageSquareCode,
  MessagesSquare,
  RefreshCw,
  Sparkles,
  Wrench,
} from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Skeleton } from '@/components/ui/skeleton'
import { SectionPage } from '../components/saas-ui/section-page'
import { RunDetailDialog } from '../components/run-detail-dialog'
import { useAuth } from '../hooks/use-auth'
import { listAgents, type AgentView } from '../api/agents'
import { listChannels, type ChannelView } from '../api/channels'
import { listKnowledgeBases, type KnowledgeBase } from '../api/knowledge'
import { listMcpServers, type McpServerView } from '../api/mcp'
import { listModels, type ModelView } from '../api/models'
import { listProviders, type ProviderView } from '../api/providers'
import { listRuns, type AgentRunView } from '../api/runs'

type LoadFailure = {
  label: string
  reason: string
}

type OverviewSnapshot = {
  providers: ProviderView[]
  models: ModelView[]
  knowledgeBases: KnowledgeBase[]
  mcpServers: McpServerView[]
  agents: AgentView[]
  channels: ChannelView[]
  runs: AgentRunView[]
  runsTotal: number
  failures: LoadFailure[]
}

const OVERVIEW_REQUEST_TIMEOUT_MS = 10_000

function withRequestTimeout<T>(
  run: (signal: AbortSignal) => Promise<T>,
  parentSignal: AbortSignal,
  timeoutMs = OVERVIEW_REQUEST_TIMEOUT_MS,
): Promise<T> {
  const child = new AbortController()
  let timedOut = false
  const onParentAbort = () => child.abort()
  if (parentSignal.aborted) {
    child.abort()
  } else {
    parentSignal.addEventListener('abort', onParentAbort, { once: true })
  }
  const timer = window.setTimeout(() => {
    timedOut = true
    child.abort()
  }, timeoutMs)

  return run(child.signal)
    .catch((error) => {
      if (timedOut) {
        throw new Error('请求超时')
      }
      throw error
    })
    .finally(() => {
      window.clearTimeout(timer)
      parentSignal.removeEventListener('abort', onParentAbort)
    })
}

type RunFilterTab = 'all' | 'completed' | 'issue'

type DotColumn = {
  filled: number
  color?: string
  soft?: boolean
}

function DotMatrix({ columns, rows = 4 }: { columns: DotColumn[]; rows?: number }) {
  return (
    <div className='af-dot-matrix' aria-hidden='true'>
      {columns.map((col, colIndex) => (
        <div key={colIndex} className='af-dot-col'>
          {Array.from({ length: rows }).map((_, rowIndex) => {
            const active = rowIndex < col.filled
            return (
              <span
                key={rowIndex}
                className='af-dot-cell'
                data-level={active ? (col.soft ? 'soft' : 'active') : undefined}
                style={active && col.color ? ({ '--dot-color': col.color } as CSSProperties) : undefined}
              />
            )
          })}
        </div>
      ))}
    </div>
  )
}

function runTone(status: string): { cls: string; label: string; isIssue: boolean } {
  switch (status) {
    case 'COMPLETED':
      return { cls: 'af-badge-success', label: '已完成', isIssue: false }
    case 'RUNNING':
      return { cls: 'af-badge-warning', label: '运行中', isIssue: false }
    case 'QUEUED':
      return { cls: 'af-badge-warning', label: '排队中', isIssue: false }
    case 'MAX_STEPS_EXCEEDED':
      return { cls: 'af-badge-warning', label: '达步数上限', isIssue: true }
    case 'TIMEOUT':
      return { cls: 'af-badge-danger', label: '超时', isIssue: true }
    default:
      return { cls: 'af-badge-danger', label: '失败', isIssue: true }
  }
}

function sourceMeta(sourceType: string | null) {
  switch (sourceType) {
    case 'PLAYGROUND':
      return { label: 'PLAYGROUND', icon: MessageSquareCode }
    case 'FEISHU':
    case 'CHANNEL':
      return { label: '飞书渠道', icon: MessagesSquare }
    default:
      return { label: sourceType ? sourceType.toUpperCase() : '会话运行', icon: Activity }
  }
}

function formatRelativeTime(iso: string | null) {
  if (!iso) return '—'
  const date = new Date(iso.endsWith('Z') ? iso : `${iso}Z`)
  if (Number.isNaN(date.getTime())) return iso
  const diffSec = Math.max(0, Math.floor((Date.now() - date.getTime()) / 1000))
  if (diffSec < 60) return '刚刚'
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)} 分钟前`
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)} 小时前`
  return date.toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false })
}

function isTransitionalChannel(channel: ChannelView) {
  return (
    channel.runtimeStatus === 'CONNECTING' ||
    (channel.enabled && channel.runtimeStatus === 'STOPPED') ||
    (!channel.enabled && channel.runtimeStatus !== 'STOPPED')
  )
}

function buildProportionalDots(
  totalCols: number,
  segments: { count: number; color: string; height: number; soft?: boolean }[],
): DotColumn[] {
  const sum = segments.reduce((acc, seg) => acc + seg.count, 0)
  if (sum <= 0) {
    return Array.from({ length: totalCols }, () => ({ filled: 1, soft: true, color: 'var(--muted-foreground)' }))
  }
  const cols: DotColumn[] = []
  segments.forEach((seg, idx) => {
    const share =
      idx === segments.length - 1
        ? Math.max(0, totalCols - cols.length)
        : Math.round((seg.count / sum) * totalCols)
    for (let i = 0; i < share && cols.length < totalCols; i++) {
      const wave = seg.height > 1 ? Math.max(1, seg.height - ((i + idx) % 2 === 1 ? 1 : 0)) : seg.height
      cols.push({ filled: wave, color: seg.color, soft: seg.soft })
    }
  })
  while (cols.length < totalCols) {
    cols.push({ filled: 1, soft: true, color: 'var(--muted-foreground)' })
  }
  return cols
}

export function OverviewPage() {
  const { user } = useAuth()
  const navigate = useNavigate()
  const [snapshot, setSnapshot] = useState<OverviewSnapshot | null>(null)
  const [loading, setLoading] = useState(true)
  const [revision, setRevision] = useState(0)
  const [selectedRunId, setSelectedRunId] = useState<number | null>(null)
  const [runFilter, setRunFilter] = useState<RunFilterTab>('all')

  const reload = useCallback(() => setRevision((v) => v + 1), [])

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    setLoading(true)
    Promise.allSettled([
      withRequestTimeout((s) => listProviders({}, s), signal),
      withRequestTimeout((s) => listModels({}, s), signal),
      withRequestTimeout((s) => listKnowledgeBases(s), signal),
      withRequestTimeout((s) => listMcpServers({}, s), signal),
      withRequestTimeout((s) => listAgents({}, s), signal),
      withRequestTimeout((s) => listChannels('', '', s), signal),
      withRequestTimeout((s) => listRuns({ page: 1, pageSize: 12 }, s), signal),
    ])
      .then((results) => {
        if (signal.aborted) return
        const failures: LoadFailure[] = []
        const pickList = <T,>(res: PromiseSettledResult<T[]>, label: string): T[] => {
          if (res.status === 'fulfilled' && Array.isArray(res.value)) return res.value
          failures.push({
            label,
            reason:
              res.status === 'rejected'
                ? res.reason instanceof Error
                  ? res.reason.message
                  : '加载失败'
                : '响应格式异常',
          })
          return []
        }
        const runsRes = results[6]
        const runsPage =
          runsRes.status === 'fulfilled' && runsRes.value && Array.isArray(runsRes.value.items)
            ? runsRes.value
            : null
        if (!runsPage) {
          failures.push({
            label: '运行记录',
            reason:
              runsRes.status === 'rejected'
                ? runsRes.reason instanceof Error
                  ? runsRes.reason.message
                  : '加载失败'
                : '响应格式异常',
          })
        }
        setSnapshot({
          providers: pickList(results[0], '模型厂商'),
          models: pickList(results[1], '模型列表'),
          knowledgeBases: pickList(results[2], '知识库'),
          mcpServers: pickList(results[3], 'MCP 服务'),
          agents: pickList(results[4], 'Agent'),
          channels: pickList(results[5], '渠道'),
          runs: runsPage?.items ?? [],
          runsTotal: runsPage?.total ?? 0,
          failures,
        })
      })
      .finally(() => {
        if (!signal.aborted) setLoading(false)
      })
    return () => controller.abort()
  }, [revision])

  const hasTransitionalChannel = snapshot?.channels.some(isTransitionalChannel) ?? false

  // 自动轮询只请求渠道列表（该接口不续期登录空闲超时），避免后台刷新延长会话有效期。
  useEffect(() => {
    if (!hasTransitionalChannel || loading) return
    let active = true
    let controller: AbortController | null = null
    let timer = 0

    const schedule = () => {
      window.clearTimeout(timer)
      if (!active || document.visibilityState !== 'visible') return
      timer = window.setTimeout(pollChannels, 2000)
    }

    const pollChannels = () => {
      if (!active || document.visibilityState !== 'visible') return
      controller?.abort()
      const current = new AbortController()
      controller = current
      listChannels('', '', current.signal).then(
        (channels) => {
          if (!active || current.signal.aborted) return
          setSnapshot((prev) => (prev ? { ...prev, channels } : prev))
          if (channels.some(isTransitionalChannel)) {
            schedule()
          }
        },
        () => {
          if (!active || current.signal.aborted) return
          schedule()
        },
      )
    }

    const onVisibilityChange = () => {
      if (document.visibilityState === 'visible') {
        pollChannels()
      } else {
        window.clearTimeout(timer)
      }
    }

    schedule()
    document.addEventListener('visibilitychange', onVisibilityChange)
    return () => {
      active = false
      window.clearTimeout(timer)
      document.removeEventListener('visibilitychange', onVisibilityChange)
      controller?.abort()
    }
  }, [hasTransitionalChannel, loading])

  const metrics = useMemo(() => {
    if (!snapshot) return null
    const activeModels = snapshot.models.filter((m) => m.enabled && m.providerEnabled)
    const inactiveModels = Math.max(0, snapshot.models.length - activeModels.length)
    const chatModels = activeModels.filter((m) => m.modelType === 'CHAT').length
    const embedModels = activeModels.filter((m) => m.modelType === 'EMBEDDING').length
    const readyAgents = snapshot.agents.filter((a) => a.enabled && a.modelAvailable)
    const unreadyAgents = Math.max(0, snapshot.agents.length - readyAgents.length)
    const totalDocs = snapshot.knowledgeBases.reduce((sum, kb) => sum + kb.documentCount, 0)
    const connectedChannels = snapshot.channels.filter((c) => c.runtimeStatus === 'CONNECTED').length
    const errorChannels = snapshot.channels.filter((c) => c.runtimeStatus === 'ERROR')
    const pendingInbox = snapshot.channels.reduce((sum, c) => sum + c.pendingCount, 0)
    const totalTools = snapshot.mcpServers.reduce((sum, s) => sum + s.toolsCount, 0)
    const failedMcp = snapshot.mcpServers.filter((s) => s.enabled && s.syncStatus === 'FAILED')
    const failedKb = snapshot.knowledgeBases.filter((kb) => kb.status === 'FAILED')
    const unavailableAgents = snapshot.agents.filter((a) => a.enabled && !a.modelAvailable)

    const alerts: { text: string; to: string; action: string }[] = []
    if (errorChannels.length) {
      alerts.push({
        text: `${errorChannels.length} 个飞书渠道连接异常（${errorChannels.map((c) => c.name).join('、')}）`,
        to: '/channels',
        action: '排查渠道',
      })
    }
    if (unavailableAgents.length) {
      alerts.push({
        text: `${unavailableAgents.length} 个已启用 Agent 的绑定模型不可用`,
        to: '/agents',
        action: '检查 Agent',
      })
    }
    if (failedMcp.length) {
      alerts.push({
        text: `${failedMcp.length} 个 MCP 服务最近同步失败`,
        to: '/mcp-servers',
        action: '检查 MCP',
      })
    }
    if (failedKb.length) {
      alerts.push({
        text: `${failedKb.length} 个知识库索引重建失败`,
        to: '/knowledge-bases',
        action: '查看知识库',
      })
    }

    const modelDots = buildProportionalDots(24, [
      { count: chatModels, color: 'var(--tone-indigo)', height: 4 },
      { count: embedModels, color: 'var(--tone-blue)', height: 3 },
      { count: inactiveModels, color: 'var(--muted-foreground)', height: 1, soft: true },
    ])

    const agentDots = buildProportionalDots(24, [
      { count: readyAgents.length, color: 'var(--tone-emerald)', height: 4 },
      { count: unreadyAgents, color: 'var(--muted-foreground)', height: 1, soft: true },
    ])

    const maxDocs = Math.max(1, ...snapshot.knowledgeBases.map((kb) => kb.documentCount))
    const kbDots: DotColumn[] =
      snapshot.knowledgeBases.length > 0
        ? Array.from({ length: 24 }, (_, idx) => {
            const kb = snapshot.knowledgeBases[idx % snapshot.knowledgeBases.length]
            const isFailed = kb.status === 'FAILED'
            const ratio = kb.documentCount / maxDocs
            const filled = Math.max(1, Math.min(4, Math.ceil(ratio * 4)))
            return {
              filled,
              color: isFailed ? 'var(--destructive)' : 'var(--tone-blue)',
              soft: idx >= snapshot.knowledgeBases.length * 2,
            }
          })
        : Array.from({ length: 24 }, () => ({ filled: 1, soft: true, color: 'var(--muted-foreground)' }))

    const runPulseDots: DotColumn[] =
      snapshot.runs.length > 0
        ? Array.from({ length: 24 }, (_, idx) => {
            const run = snapshot.runs[idx]
            if (!run) return { filled: 1, soft: true, color: 'var(--muted-foreground)' }
            const tone = runTone(run.status)
            const height = Math.max(2, Math.min(4, Math.ceil(Math.min(run.stepsCount || 1, 8) / 2)))
            return {
              filled: height,
              color: tone.isIssue
                ? 'var(--destructive)'
                : run.status === 'COMPLETED'
                  ? 'var(--success)'
                  : 'var(--warning)',
            }
          })
        : Array.from({ length: 24 }, () => ({ filled: 1, soft: true, color: 'var(--muted-foreground)' }))

    return {
      activeModels: activeModels.length,
      totalModels: snapshot.models.length,
      providersCount: snapshot.providers.length,
      chatModels,
      embedModels,
      readyAgents,
      totalAgents: snapshot.agents.length,
      kbCount: snapshot.knowledgeBases.length,
      totalDocs,
      connectedChannels,
      totalChannels: snapshot.channels.length,
      errorChannelsCount: errorChannels.length,
      pendingInbox,
      mcpCount: snapshot.mcpServers.length,
      totalTools,
      alerts,
      modelDots,
      agentDots,
      kbDots,
      runPulseDots,
    }
  }, [snapshot])

  const issueRunsCount = useMemo(
    () => (snapshot ? snapshot.runs.filter((run) => runTone(run.status).isIssue).length : 0),
    [snapshot],
  )

  const filteredRuns = useMemo(() => {
    if (!snapshot) return []
    const base =
      runFilter === 'completed'
        ? snapshot.runs.filter((run) => run.status === 'COMPLETED')
        : runFilter === 'issue'
          ? snapshot.runs.filter((run) => runTone(run.status).isIssue)
          : snapshot.runs
    return base.slice(0, 6)
  }, [snapshot, runFilter])

  const operator = user?.displayName || user?.username || '工程师'

  return (
    <>
      <SectionPage
        title={`欢迎回来，${operator}`}
        subtitle='实时掌控模型资产、Agent 编排、知识库索引与运行观测。'
        actions={
          <>
            <Button variant='outline' size='sm' onClick={reload}>
              <RefreshCw className={'size-3.5' + (loading ? ' su-spin' : '')} aria-hidden='true' />
              {loading ? '重试' : '刷新'}
            </Button>
            <Button size='sm' onClick={() => navigate('/playground')}>
              <MessageSquareCode className='size-3.5' aria-hidden='true' />
              进入 Playground
            </Button>
          </>
        }
      >
        <div className='saas-ui-enter flex flex-col gap-5 pb-6'>
          {snapshot && snapshot.failures.length > 0 && (
            <div className='af-alert-box' role='alert'>
              <div className='flex items-center gap-2'>
                <AlertTriangle className='size-4 shrink-0' aria-hidden='true' />
                <span>
                  部分总览数据加载失败（
                  {snapshot.failures.map((item) => `${item.label}：${item.reason}`).join('；')}
                  ）
                </span>
              </div>
              <Button variant='outline' size='sm' className='h-7 shrink-0 text-xs' onClick={reload}>
                重新加载
              </Button>
            </div>
          )}
          {metrics && metrics.alerts.length > 0 && (
            <div className='flex flex-col gap-2'>
              {metrics.alerts.map((item) => (
                <div
                  key={item.text}
                  className='flex flex-wrap items-center justify-between gap-2 rounded-(--radius-control) border border-(--warning)/30 bg-(--warning)/8 px-3.5 py-2.5 text-[0.8125rem]'
                >
                  <div className='flex items-center gap-2 text-(--warning)'>
                    <AlertTriangle className='size-4 shrink-0' aria-hidden='true' />
                    <span className='font-medium text-foreground'>{item.text}</span>
                  </div>
                  <Link to={item.to} className='af-link-btn inline-flex items-center gap-1 text-xs'>
                    {item.action}
                    <ArrowUpRight className='size-3.5' aria-hidden='true' />
                  </Link>
                </div>
              ))}
            </div>
          )}

          {/* KPI Bento Grid */}
          <div className='grid grid-cols-1 gap-3.5 @2xl:grid-cols-2 @5xl:grid-cols-4'>
            {loading && !metrics ? (
              [1, 2, 3, 4].map((key) => <Skeleton key={key} className='h-36 rounded-(--radius-card)' />)
            ) : metrics ? (
              <>
                <Link to='/providers' className='group block no-underline'>
                  <Card className='h-full justify-between gap-3 rounded-(--radius-card) p-4 transition-[border-color,box-shadow] group-hover:border-(--border-strong) group-hover:shadow-(--shadow-sm)'>
                    <div className='flex items-center justify-between gap-2'>
                      <span className='inline-flex items-center gap-2 text-xs font-medium text-muted-foreground'>
                        <span
                          className='af-icon-badge'
                          data-size='sm'
                          style={{ '--badge-tone': 'var(--tone-indigo)' } as CSSProperties}
                        >
                          <Cpu className='size-3.5' aria-hidden='true' />
                        </span>
                        可用模型
                      </span>
                      <Badge
                        variant='secondary'
                        className={`af-badge ${metrics.activeModels > 0 ? 'af-badge-info' : ''}`}
                      >
                        {metrics.providersCount} 家厂商
                      </Badge>
                    </div>
                    <div className='flex items-baseline gap-1.5 tabular-nums'>
                      <span className='text-[1.75rem] leading-none font-semibold tracking-tight text-foreground'>
                        {metrics.activeModels}
                      </span>
                      <span className='text-xs text-muted-foreground'>/ {metrics.totalModels}</span>
                    </div>
                    <div className='flex flex-col gap-1.5'>
                      <DotMatrix columns={metrics.modelDots} />
                      <div className='flex items-center justify-between text-[0.72rem] text-muted-foreground tabular-nums'>
                        <span>对话 {metrics.chatModels} · 向量 {metrics.embedModels}</span>
                        <ArrowUpRight className='size-3.5 opacity-0 transition-opacity group-hover:opacity-100' aria-hidden='true' />
                      </div>
                    </div>
                  </Card>
                </Link>

                <Link to='/agents' className='group block no-underline'>
                  <Card className='h-full justify-between gap-3 rounded-(--radius-card) p-4 transition-[border-color,box-shadow] group-hover:border-(--border-strong) group-hover:shadow-(--shadow-sm)'>
                    <div className='flex items-center justify-between gap-2'>
                      <span className='inline-flex items-center gap-2 text-xs font-medium text-muted-foreground'>
                        <span
                          className='af-icon-badge'
                          data-size='sm'
                          style={{ '--badge-tone': 'var(--tone-emerald)' } as CSSProperties}
                        >
                          <Bot className='size-3.5' aria-hidden='true' />
                        </span>
                        就绪 Agent
                      </span>
                      <Badge
                        variant='secondary'
                        className={`af-badge ${
                          metrics.totalAgents > 0 && metrics.readyAgents.length === metrics.totalAgents
                            ? 'af-badge-success'
                            : metrics.readyAgents.length > 0
                              ? 'af-badge-warning'
                              : ''
                        }`}
                      >
                        {metrics.totalAgents > 0
                          ? `${Math.round((metrics.readyAgents.length / metrics.totalAgents) * 100)}% 就绪`
                          : '待配置'}
                      </Badge>
                    </div>
                    <div className='flex items-baseline gap-1.5 tabular-nums'>
                      <span className='text-[1.75rem] leading-none font-semibold tracking-tight text-foreground'>
                        {metrics.readyAgents.length}
                      </span>
                      <span className='text-xs text-muted-foreground'>/ {metrics.totalAgents}</span>
                    </div>
                    <div className='flex flex-col gap-1.5'>
                      <DotMatrix columns={metrics.agentDots} />
                      <div className='flex items-center justify-between text-[0.72rem] text-muted-foreground tabular-nums'>
                        <span>{metrics.mcpCount} MCP · {metrics.totalTools} 工具</span>
                        <ArrowUpRight className='size-3.5 opacity-0 transition-opacity group-hover:opacity-100' aria-hidden='true' />
                      </div>
                    </div>
                  </Card>
                </Link>

                <Link to='/knowledge-bases' className='group block no-underline'>
                  <Card className='h-full justify-between gap-3 rounded-(--radius-card) p-4 transition-[border-color,box-shadow] group-hover:border-(--border-strong) group-hover:shadow-(--shadow-sm)'>
                    <div className='flex items-center justify-between gap-2'>
                      <span className='inline-flex items-center gap-2 text-xs font-medium text-muted-foreground'>
                        <span
                          className='af-icon-badge'
                          data-size='sm'
                          style={{ '--badge-tone': 'var(--tone-blue)' } as CSSProperties}
                        >
                          <BookOpen className='size-3.5' aria-hidden='true' />
                        </span>
                        知识库资产
                      </span>
                      <Badge variant='secondary' className='af-badge tabular-nums'>
                        {metrics.totalDocs.toLocaleString()} 文档
                      </Badge>
                    </div>
                    <div className='flex items-baseline gap-1.5 tabular-nums'>
                      <span className='text-[1.75rem] leading-none font-semibold tracking-tight text-foreground'>
                        {metrics.kbCount}
                      </span>
                      <span className='text-xs text-muted-foreground'>个知识库</span>
                    </div>
                    <div className='flex flex-col gap-1.5'>
                      <DotMatrix columns={metrics.kbDots} />
                      <div className='flex items-center justify-between text-[0.72rem] text-muted-foreground'>
                        <span>向量索引分布</span>
                        <ArrowUpRight className='size-3.5 opacity-0 transition-opacity group-hover:opacity-100' aria-hidden='true' />
                      </div>
                    </div>
                  </Card>
                </Link>

                <Link to='/channels' className='group block no-underline'>
                  <Card className='h-full justify-between gap-3 rounded-(--radius-card) p-4 transition-[border-color,box-shadow] group-hover:border-(--border-strong) group-hover:shadow-(--shadow-sm)'>
                    <div className='flex items-center justify-between gap-2'>
                      <span className='inline-flex items-center gap-2 text-xs font-medium text-muted-foreground'>
                        <span
                          className='af-icon-badge'
                          data-size='sm'
                          style={{ '--badge-tone': 'var(--tone-amber)' } as CSSProperties}
                        >
                          <MessagesSquare className='size-3.5' aria-hidden='true' />
                        </span>
                        IM 渠道连接
                      </span>
                      <Badge
                        variant='secondary'
                        className={`af-badge ${
                          metrics.errorChannelsCount > 0
                            ? 'af-badge-danger'
                            : metrics.connectedChannels > 0
                              ? 'af-badge-success'
                              : ''
                        }`}
                      >
                        {metrics.errorChannelsCount > 0 ? (
                          '异常'
                        ) : metrics.connectedChannels > 0 ? (
                          <>
                            <span className='af-dot af-dot-pulse' aria-hidden='true' />
                            在线
                          </>
                        ) : (
                          '待接入'
                        )}
                      </Badge>
                    </div>
                    <div className='flex items-baseline gap-1.5 tabular-nums'>
                      <span className='text-[1.75rem] leading-none font-semibold tracking-tight text-foreground'>
                        {metrics.connectedChannels}
                      </span>
                      <span className='text-xs text-muted-foreground'>/ {metrics.totalChannels} 已连接</span>
                    </div>
                    <div className='flex flex-col gap-1.5'>
                      <DotMatrix columns={metrics.runPulseDots} />
                      <div className='flex items-center justify-between text-[0.72rem] text-muted-foreground tabular-nums'>
                        <span>积压 {metrics.pendingInbox} · 总运行 {snapshot?.runsTotal ?? 0}</span>
                        <ArrowUpRight className='size-3.5 opacity-0 transition-opacity group-hover:opacity-100' aria-hidden='true' />
                      </div>
                    </div>
                  </Card>
                </Link>
              </>
            ) : null}
          </div>

          {/* Main 2-column Workspace Grid */}
          <div className='grid grid-cols-1 items-start gap-5 @4xl:grid-cols-[minmax(0,7fr)_minmax(0,5fr)]'>
            {/* Recent Runs */}
            <div className='flex flex-col gap-2.5'>
              <div className='flex min-h-8 flex-wrap items-center justify-between gap-2'>
                <div className='flex flex-wrap items-center gap-2.5'>
                  <h2 className='text-sm font-semibold tracking-tight text-foreground'>最近运行记录</h2>
                  <span className='h-3.5 w-px bg-border' aria-hidden='true' />
                  <div className='af-pill-tabs' role='group' aria-label='按运行状态筛选'>
                    <button
                      type='button'
                      className='af-pill-tab'
                      aria-pressed={runFilter === 'all'}
                      onClick={() => setRunFilter('all')}
                    >
                      全部
                    </button>
                    <button
                      type='button'
                      className='af-pill-tab'
                      aria-pressed={runFilter === 'completed'}
                      onClick={() => setRunFilter('completed')}
                    >
                      已完成
                    </button>
                    <button
                      type='button'
                      className='af-pill-tab'
                      aria-pressed={runFilter === 'issue'}
                      onClick={() => setRunFilter('issue')}
                    >
                      异常
                      {issueRunsCount > 0 && (
                        <span className='af-mono text-[0.6875rem] text-(--destructive)'>{issueRunsCount}</span>
                      )}
                    </button>
                  </div>
                </div>
                <Link to='/runs' className='af-link-btn inline-flex items-center gap-0.5 text-xs'>
                  查看全部
                  <ArrowUpRight className='size-3.5' aria-hidden='true' />
                </Link>
              </div>

              <div className='af-well'>
                {loading && !snapshot ? (
                  <div className='grid gap-2'>
                    {[1, 2, 3, 4].map((k) => (
                      <Skeleton key={k} className='h-20 rounded-(--radius-control)' />
                    ))}
                  </div>
                ) : !filteredRuns.length ? (
                  <div className='flex flex-col items-center gap-2 rounded-(--radius-control) border border-dashed border-border bg-card px-4 py-11 text-center text-muted-foreground'>
                    <History className='size-5 opacity-50' aria-hidden='true' />
                    <p className='text-sm font-medium text-foreground'>
                      {runFilter === 'all' ? '暂无运行记录' : '当前筛选下无运行记录'}
                    </p>
                    <p className='text-xs'>
                      {runFilter === 'all'
                        ? '在 Playground 发起一次对话，即可在此实时追踪执行步数与耗时。'
                        : '切换至“全部”可查看最近所有会话运行。'}
                    </p>
                  </div>
                ) : (
                  <ul className='flex flex-col gap-2'>
                    {filteredRuns.map((run) => {
                      const meta = runTone(run.status)
                      const source = sourceMeta(run.sourceType)
                      const SourceIcon = source.icon
                      return (
                        <li key={run.id}>
                          <button
                            type='button'
                            onClick={() => setSelectedRunId(run.id)}
                            className='af-well-item flex flex-col gap-2 px-3.5 py-3 text-left'
                          >
                            <div className='flex items-center justify-between gap-2'>
                              <span className='inline-flex items-center gap-1.5 text-[0.6875rem] font-medium tracking-wide text-muted-foreground'>
                                <SourceIcon className='size-3 opacity-75' aria-hidden='true' />
                                {source.label}
                              </span>
                              <Badge variant='secondary' className={`af-badge ${meta.cls}`}>
                                <span className='af-dot' aria-hidden='true' />
                                {meta.label}
                              </Badge>
                            </div>
                            <div className='min-w-0'>
                              <div className='truncate text-[0.875rem] font-semibold tracking-tight text-foreground'>
                                {run.agentName ?? `Agent #${run.agentId}`}
                              </div>
                              <p className='mt-0.5 truncate text-xs text-muted-foreground'>
                                {run.triggerPreview || run.errorMessage || '无输入摘要'}
                              </p>
                            </div>
                            <div className='flex items-center justify-between gap-2 border-t border-border/70 pt-2 text-[0.72rem] text-muted-foreground tabular-nums'>
                              <span className='inline-flex items-center gap-2'>
                                <span className='af-mono text-[0.7rem]'>#{run.id}</span>
                                <span>·</span>
                                <span>{run.stepsCount} 步</span>
                              </span>
                              <span className='inline-flex items-center gap-2'>
                                <span className='af-mono text-[0.72rem] text-foreground'>
                                  {run.durationMs != null ? `${run.durationMs} ms` : '—'}
                                </span>
                                <span>·</span>
                                <span>{formatRelativeTime(run.createdAt)}</span>
                              </span>
                            </div>
                          </button>
                        </li>
                      )
                    })}
                  </ul>
                )}
              </div>
            </div>

            {/* Quick Launch Agents & Action Shortcuts */}
            <div className='flex flex-col gap-5'>
              <div className='flex flex-col gap-2.5'>
                <div className='flex min-h-8 items-center justify-between gap-2'>
                  <div className='flex items-center gap-2'>
                    <span
                      className='af-icon-badge'
                      data-size='sm'
                      style={{ '--badge-tone': 'var(--tone-emerald)' } as CSSProperties}
                    >
                      <Sparkles className='size-3.5' aria-hidden='true' />
                    </span>
                    <h2 className='text-sm font-semibold tracking-tight text-foreground'>快速调试 Agent</h2>
                  </div>
                  <Link to='/agents' className='af-link-btn inline-flex items-center gap-0.5 text-xs'>
                    管理
                    <ArrowUpRight className='size-3.5' aria-hidden='true' />
                  </Link>
                </div>

                <div className='af-well'>
                  {loading && !metrics ? (
                    <div className='grid gap-2'>
                      {[1, 2, 3].map((k) => (
                        <Skeleton key={k} className='h-14 rounded-(--radius-control)' />
                      ))}
                    </div>
                  ) : !metrics?.readyAgents.length ? (
                    <div className='flex flex-col items-center gap-2 rounded-(--radius-control) border border-dashed border-border bg-card px-4 py-9 text-center text-muted-foreground'>
                      <Bot className='size-5 opacity-50' aria-hidden='true' />
                      <p className='text-sm font-medium text-foreground'>暂无就绪 Agent</p>
                      <p className='text-xs'>配置对话模型并创建 Agent 后，可一键进入 Playground 调试。</p>
                      <Button variant='outline' size='sm' className='mt-1' onClick={() => navigate('/agents')}>
                        前往配置 Agent
                      </Button>
                    </div>
                  ) : (
                    <ul className='flex flex-col gap-2'>
                      {metrics.readyAgents.slice(0, 5).map((agent) => (
                        <li key={agent.id}>
                          <button
                            type='button'
                            onClick={() => navigate(`/playground?agentId=${agent.id}`)}
                            className='af-well-item group flex items-center gap-3 px-3.5 py-2.5 text-left'
                          >
                            <span
                              className='af-icon-badge'
                              style={{ '--badge-tone': 'var(--tone-emerald)' } as CSSProperties}
                            >
                              <Bot className='size-3.5' aria-hidden='true' />
                            </span>
                            <div className='min-w-0 flex-1'>
                              <div className='truncate text-[0.84375rem] font-medium text-foreground'>{agent.name}</div>
                              <div className='af-mono mt-0.5 truncate text-[0.71rem] text-muted-foreground'>
                                {agent.modelDisplayName ?? agent.modelCode}
                                {agent.knowledgeBaseIds.length > 0 && ` · ${agent.knowledgeBaseIds.length} 知识库`}
                                {(agent.mcpBindings?.length ?? 0) > 0 && ` · ${agent.mcpBindings.length} MCP`}
                              </div>
                            </div>
                            <span className='inline-flex items-center gap-1 rounded-(--radius-badge) border border-border bg-(--surface-subtle) px-2 py-1 text-xs font-medium text-muted-foreground transition-colors group-hover:border-(--brand-border) group-hover:bg-(--brand-soft) group-hover:text-(--link)'>
                              调试
                              <ArrowUpRight className='size-3' aria-hidden='true' />
                            </span>
                          </button>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </div>

              <div className='flex flex-col gap-3'>
                <h2 className='text-sm font-semibold tracking-tight text-foreground'>快捷操作</h2>
                <div className='af-well'>
                  <div className='grid grid-cols-1 gap-2 @lg:grid-cols-2'>
                    {[
                      {
                        to: '/providers',
                        label: '模型与连通性',
                        desc: '配置厂商密钥并测试端点',
                        icon: Cpu,
                        tone: 'var(--tone-indigo)',
                      },
                      {
                        to: '/knowledge-bases',
                        label: '知识库与检索',
                        desc: '上传文档并调试分片召回',
                        icon: BookOpen,
                        tone: 'var(--tone-blue)',
                      },
                      {
                        to: '/mcp-servers',
                        label: 'MCP 工具服务',
                        desc: '同步远程工具与权限范围',
                        icon: Wrench,
                        tone: 'var(--tone-amber)',
                      },
                      {
                        to: '/channels',
                        label: '飞书渠道接入',
                        desc: '查看长连接与收件箱积压',
                        icon: MessagesSquare,
                        tone: 'var(--tone-slate)',
                      },
                    ].map(({ to, label, desc, icon: Icon, tone }) => (
                      <Link
                        key={to}
                        to={to}
                        className='af-well-item group flex items-start gap-2.5 px-3 py-2.5 no-underline'
                      >
                        <span
                          className='af-icon-badge mt-0.5'
                          data-size='sm'
                          style={{ '--badge-tone': tone } as CSSProperties}
                        >
                          <Icon className='size-3.5' aria-hidden='true' />
                        </span>
                        <span className='min-w-0 flex-1'>
                          <span className='block truncate text-xs font-medium text-foreground'>{label}</span>
                          <span className='mt-0.5 block truncate text-[0.7rem] text-muted-foreground'>{desc}</span>
                        </span>
                      </Link>
                    ))}
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </SectionPage>

      {selectedRunId !== null && (
        <RunDetailDialog key={selectedRunId} runId={selectedRunId} onClose={() => setSelectedRunId(null)} />
      )}
    </>
  )
}
