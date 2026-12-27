import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router'
import {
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

type OverviewSnapshot = {
  providers: ProviderView[]
  models: ModelView[]
  knowledgeBases: KnowledgeBase[]
  mcpServers: McpServerView[]
  agents: AgentView[]
  channels: ChannelView[]
  runs: AgentRunView[]
  runsTotal: number
  partialErrors: number
}

function runTone(status: string): { cls: string; label: string } {
  switch (status) {
    case 'COMPLETED':
      return { cls: 'af-badge-success', label: '已完成' }
    case 'RUNNING':
      return { cls: 'af-badge-warning', label: '运行中' }
    case 'QUEUED':
      return { cls: 'af-badge-warning', label: '排队中' }
    case 'MAX_STEPS_EXCEEDED':
      return { cls: 'af-badge-warning', label: '达步数上限' }
    case 'TIMEOUT':
      return { cls: 'af-badge-danger', label: '超时' }
    default:
      return { cls: 'af-badge-danger', label: '失败' }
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

export function OverviewPage() {
  const { user } = useAuth()
  const navigate = useNavigate()
  const [snapshot, setSnapshot] = useState<OverviewSnapshot | null>(null)
  const [loading, setLoading] = useState(true)
  const [revision, setRevision] = useState(0)
  const [selectedRunId, setSelectedRunId] = useState<number | null>(null)

  const reload = useCallback(() => setRevision((v) => v + 1), [])

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    setLoading(true)
    Promise.allSettled([
      listProviders({}, signal),
      listModels({}, signal),
      listKnowledgeBases(signal),
      listMcpServers({}, signal),
      listAgents({}, signal),
      listChannels('', '', signal),
      listRuns({ page: 1, pageSize: 6 }, signal),
    ]).then((results) => {
      if (signal.aborted) return
      let partialErrors = 0
      const pick = <T,>(res: PromiseSettledResult<T>, fallback: T): T => {
        if (res.status === 'fulfilled') return res.value
        partialErrors++
        return fallback
      }
      const runsPage = pick(results[6], { items: [], total: 0, page: 1, pageSize: 6 })
      setSnapshot({
        providers: pick(results[0], []),
        models: pick(results[1], []),
        knowledgeBases: pick(results[2], []),
        mcpServers: pick(results[3], []),
        agents: pick(results[4], []),
        channels: pick(results[5], []),
        runs: runsPage.items,
        runsTotal: runsPage.total,
        partialErrors,
      })
      setLoading(false)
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
    const chatModels = activeModels.filter((m) => m.modelType === 'CHAT').length
    const embedModels = activeModels.filter((m) => m.modelType === 'EMBEDDING').length
    const readyAgents = snapshot.agents.filter((a) => a.enabled && a.modelAvailable)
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
      pendingInbox,
      mcpCount: snapshot.mcpServers.length,
      totalTools,
      alerts,
    }
  }, [snapshot])

  const operator = user?.displayName || user?.username || '工程师'

  return (
    <>
      <SectionPage
        title={`欢迎回来，${operator}`}
        subtitle='实时掌控模型资产、Agent 编排、知识库索引与运行观测。'
        actions={
          <>
            <Button variant='outline' size='sm' onClick={reload} disabled={loading}>
              <RefreshCw className={'size-3.5' + (loading ? ' su-spin' : '')} aria-hidden='true' />
              刷新
            </Button>
            <Button size='sm' onClick={() => navigate('/playground')}>
              <MessageSquareCode className='size-3.5' aria-hidden='true' />
              进入 Playground
            </Button>
          </>
        }
      >
        <div className='saas-ui-enter flex flex-col gap-5 pb-6'>
          {metrics && metrics.alerts.length > 0 && (
            <div className='flex flex-col gap-2'>
              {metrics.alerts.map((item) => (
                <div
                  key={item.text}
                  className='flex flex-wrap items-center justify-between gap-2 rounded-xl border border-(--warning)/30 bg-(--warning)/8 px-3.5 py-2.5 text-[0.8125rem]'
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

          {/* Bento KPI Grid */}
          <div className='grid grid-cols-1 gap-3 @2xl:grid-cols-2 @5xl:grid-cols-4'>
            {loading && !metrics ? (
              [1, 2, 3, 4].map((key) => <Skeleton key={key} className='h-28 rounded-xl' />)
            ) : metrics ? (
              <>
                <Link to='/providers' className='group block no-underline'>
                  <Card className='h-full gap-2.5 p-4 transition-[border-color,box-shadow] group-hover:border-(--border-strong) group-hover:shadow-(--shadow-sm)'>
                    <div className='flex items-center justify-between text-xs text-muted-foreground'>
                      <span className='inline-flex items-center gap-1.5 font-medium'>
                        <Cpu className='size-3.5' aria-hidden='true' />
                        可用模型
                      </span>
                      <ArrowUpRight className='size-3.5 opacity-0 transition-opacity group-hover:opacity-100' aria-hidden='true' />
                    </div>
                    <div className='flex items-baseline gap-2 tabular-nums'>
                      <span className='text-2xl font-semibold tracking-tight text-foreground'>{metrics.activeModels}</span>
                      <span className='text-xs text-muted-foreground'>/ {metrics.totalModels} 个模型 · {metrics.providersCount} 家厂商</span>
                    </div>
                    <div className='text-xs text-muted-foreground'>
                      对话 {metrics.chatModels} · 向量化 {metrics.embedModels}
                    </div>
                  </Card>
                </Link>

                <Link to='/agents' className='group block no-underline'>
                  <Card className='h-full gap-2.5 p-4 transition-[border-color,box-shadow] group-hover:border-(--border-strong) group-hover:shadow-(--shadow-sm)'>
                    <div className='flex items-center justify-between text-xs text-muted-foreground'>
                      <span className='inline-flex items-center gap-1.5 font-medium'>
                        <Bot className='size-3.5' aria-hidden='true' />
                        就绪 Agent
                      </span>
                      <ArrowUpRight className='size-3.5 opacity-0 transition-opacity group-hover:opacity-100' aria-hidden='true' />
                    </div>
                    <div className='flex items-baseline gap-2 tabular-nums'>
                      <span className='text-2xl font-semibold tracking-tight text-foreground'>{metrics.readyAgents.length}</span>
                      <span className='text-xs text-muted-foreground'>/ {metrics.totalAgents} 个配置</span>
                    </div>
                    <div className='text-xs text-muted-foreground'>
                      {metrics.mcpCount} 个 MCP 服务 · {metrics.totalTools} 个缓存工具
                    </div>
                  </Card>
                </Link>

                <Link to='/knowledge-bases' className='group block no-underline'>
                  <Card className='h-full gap-2.5 p-4 transition-[border-color,box-shadow] group-hover:border-(--border-strong) group-hover:shadow-(--shadow-sm)'>
                    <div className='flex items-center justify-between text-xs text-muted-foreground'>
                      <span className='inline-flex items-center gap-1.5 font-medium'>
                        <BookOpen className='size-3.5' aria-hidden='true' />
                        知识库资产
                      </span>
                      <ArrowUpRight className='size-3.5 opacity-0 transition-opacity group-hover:opacity-100' aria-hidden='true' />
                    </div>
                    <div className='flex items-baseline gap-2 tabular-nums'>
                      <span className='text-2xl font-semibold tracking-tight text-foreground'>{metrics.kbCount}</span>
                      <span className='text-xs text-muted-foreground'>个知识库</span>
                    </div>
                    <div className='text-xs text-muted-foreground tabular-nums'>
                      累计 {metrics.totalDocs.toLocaleString()} 份索引文档
                    </div>
                  </Card>
                </Link>

                <Link to='/channels' className='group block no-underline'>
                  <Card className='h-full gap-2.5 p-4 transition-[border-color,box-shadow] group-hover:border-(--border-strong) group-hover:shadow-(--shadow-sm)'>
                    <div className='flex items-center justify-between text-xs text-muted-foreground'>
                      <span className='inline-flex items-center gap-1.5 font-medium'>
                        <MessagesSquare className='size-3.5' aria-hidden='true' />
                        IM 渠道连接
                      </span>
                      {metrics.connectedChannels > 0 && (
                        <span className='inline-flex items-center gap-1 text-[0.7rem] text-(--success)'>
                          <span className='af-dot af-dot-pulse' aria-hidden='true' />在线
                        </span>
                      )}
                    </div>
                    <div className='flex items-baseline gap-2 tabular-nums'>
                      <span className='text-2xl font-semibold tracking-tight text-foreground'>{metrics.connectedChannels}</span>
                      <span className='text-xs text-muted-foreground'>/ {metrics.totalChannels} 已连接</span>
                    </div>
                    <div className='text-xs text-muted-foreground tabular-nums'>
                      待处理积压 {metrics.pendingInbox} 条 · 总运行 {snapshot?.runsTotal ?? 0} 次
                    </div>
                  </Card>
                </Link>
              </>
            ) : null}
          </div>

          {/* Main 2-column Workspace Grid */}
          <div className='grid grid-cols-1 items-start gap-4 @4xl:grid-cols-[minmax(0,7fr)_minmax(0,5fr)]'>
            {/* Recent Runs */}
            <Card className='gap-0 p-0'>
              <div className='flex items-center justify-between border-b border-border px-4 py-3'>
                <div className='flex items-center gap-2'>
                  <History className='size-4 text-muted-foreground' aria-hidden='true' />
                  <h2 className='text-sm font-semibold tracking-tight'>最近运行记录</h2>
                  {snapshot && <Badge variant='secondary' className='af-badge'>{snapshot.runsTotal}</Badge>}
                </div>
                <Link to='/runs' className='af-link-btn inline-flex items-center gap-0.5 text-xs'>
                  查看全部
                  <ArrowUpRight className='size-3.5' aria-hidden='true' />
                </Link>
              </div>
              {loading && !snapshot ? (
                <div className='grid gap-2 p-4'>
                  {[1, 2, 3, 4].map((k) => <Skeleton key={k} className='h-11 rounded-lg' />)}
                </div>
              ) : !snapshot?.runs.length ? (
                <div className='flex flex-col items-center gap-2 px-4 py-12 text-center text-muted-foreground'>
                  <History className='size-6 opacity-50' aria-hidden='true' />
                  <p className='text-sm font-medium text-foreground'>暂无运行记录</p>
                  <p className='text-xs'>在 Playground 发起一次对话，即可在此实时追踪执行步数与 Token 消耗。</p>
                </div>
              ) : (
                <ul className='divide-y divide-border'>
                  {snapshot.runs.map((run) => {
                    const meta = runTone(run.status)
                    return (
                      <li key={run.id}>
                        <button
                          type='button'
                          onClick={() => setSelectedRunId(run.id)}
                          className='flex w-full items-center gap-3 px-4 py-3 text-left transition-colors hover:bg-(--table-row-hover)'
                        >
                          <div className='min-w-0 flex-1'>
                            <div className='flex items-center gap-2'>
                              <span className='af-mono text-xs text-muted-foreground'>#{run.id}</span>
                              <span className='truncate text-[0.84375rem] font-medium text-foreground'>
                                {run.agentName ?? `Agent #${run.agentId}`}
                              </span>
                              <Badge variant='secondary' className={`af-badge ${meta.cls}`}>
                                <span className='af-dot' aria-hidden='true' />
                                {meta.label}
                              </Badge>
                            </div>
                            <p className='mt-0.5 truncate text-xs text-muted-foreground'>
                              {run.triggerPreview || run.errorMessage || '无输入摘要'}
                            </p>
                          </div>
                          <div className='shrink-0 text-right tabular-nums'>
                            <div className='af-mono text-xs text-foreground'>
                              {run.durationMs != null ? `${run.durationMs} ms` : '—'}
                            </div>
                            <div className='text-[0.7rem] text-muted-foreground'>
                              {run.stepsCount} 步 · {formatRelativeTime(run.createdAt)}
                            </div>
                          </div>
                        </button>
                      </li>
                    )
                  })}
                </ul>
              )}
            </Card>

            {/* Quick Launch Agents & Shortcuts */}
            <div className='flex flex-col gap-4'>
              <Card className='gap-0 p-0'>
                <div className='flex items-center justify-between border-b border-border px-4 py-3'>
                  <div className='flex items-center gap-2'>
                    <Sparkles className='size-4 text-(--brand)' aria-hidden='true' />
                    <h2 className='text-sm font-semibold tracking-tight'>快速调试 Agent</h2>
                  </div>
                  <Link to='/agents' className='af-link-btn inline-flex items-center gap-0.5 text-xs'>
                    管理
                    <ArrowUpRight className='size-3.5' aria-hidden='true' />
                  </Link>
                </div>
                {loading && !metrics ? (
                  <div className='grid gap-2 p-4'>
                    {[1, 2, 3].map((k) => <Skeleton key={k} className='h-12 rounded-lg' />)}
                  </div>
                ) : !metrics?.readyAgents.length ? (
                  <div className='flex flex-col items-center gap-2 px-4 py-10 text-center text-muted-foreground'>
                    <Bot className='size-6 opacity-50' aria-hidden='true' />
                    <p className='text-sm font-medium text-foreground'>暂无就绪 Agent</p>
                    <p className='text-xs'>配置对话模型并创建 Agent 后，可一键进入 Playground 调试。</p>
                    <Button variant='outline' size='sm' className='mt-1' onClick={() => navigate('/agents')}>
                      前往配置 Agent
                    </Button>
                  </div>
                ) : (
                  <ul className='divide-y divide-border'>
                    {metrics.readyAgents.slice(0, 5).map((agent) => (
                      <li key={agent.id}>
                        <button
                          type='button'
                          onClick={() => navigate(`/playground?agentId=${agent.id}`)}
                          className='group flex w-full items-center gap-3 px-4 py-3 text-left transition-colors hover:bg-(--table-row-hover)'
                        >
                          <div className='af-initial'>
                            <Bot className='size-4' aria-hidden='true' />
                          </div>
                          <div className='min-w-0 flex-1'>
                            <div className='truncate text-[0.84375rem] font-medium text-foreground'>{agent.name}</div>
                            <div className='af-mono truncate text-[0.72rem] text-muted-foreground'>
                              {agent.modelDisplayName ?? agent.modelCode}
                              {agent.knowledgeBaseIds.length > 0 && ` · ${agent.knowledgeBaseIds.length} 知识库`}
                              {(agent.mcpBindings?.length ?? 0) > 0 && ` · ${agent.mcpBindings.length} MCP`}
                            </div>
                          </div>
                          <span className='inline-flex items-center gap-1 rounded-md border border-border bg-(--surface-subtle) px-2 py-1 text-xs font-medium text-muted-foreground transition-colors group-hover:border-(--brand-border) group-hover:bg-(--brand-soft) group-hover:text-(--link)'>
                            调试
                            <ArrowUpRight className='size-3' aria-hidden='true' />
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </Card>

              <Card className='gap-2.5 p-4'>
                <h2 className='text-xs font-semibold tracking-wide text-muted-foreground uppercase'>常用入口</h2>
                <div className='grid grid-cols-2 gap-2'>
                  {[
                    { to: '/providers', label: '模型与厂商', icon: Cpu },
                    { to: '/knowledge-bases', label: '知识库与检索', icon: BookOpen },
                    { to: '/mcp-servers', label: 'MCP 工具服务', icon: Wrench },
                    { to: '/channels', label: '飞书渠道接入', icon: MessagesSquare },
                  ].map(({ to, label, icon: Icon }) => (
                    <Link
                      key={to}
                      to={to}
                      className='flex items-center gap-2 rounded-lg border border-border bg-(--surface-subtle) px-3 py-2 text-xs font-medium text-foreground no-underline transition-colors hover:border-(--border-strong) hover:bg-accent'
                    >
                      <Icon className='size-3.5 text-muted-foreground' aria-hidden='true' />
                      <span className='truncate'>{label}</span>
                    </Link>
                  ))}
                </div>
              </Card>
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
