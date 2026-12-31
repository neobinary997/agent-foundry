import { memo, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type KeyboardEvent } from 'react'
import { Link, useSearchParams } from 'react-router'
import {
  ArrowDown,
  ArrowUp,
  BookOpen,
  Bot,
  Cpu,
  Eraser,
  MessageSquare,
  MessageSquarePlus,
  PanelLeft,
  Square,
  Trash2,
  Wrench,
} from 'lucide-react'
import { Alert } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Empty, EmptyDescription, EmptyTitle } from '@/components/ui/empty'
import { Label } from '@/components/ui/label'
import { Spinner } from '@/components/ui/spinner'
import { Textarea } from '@/components/ui/textarea'
import { Hint } from '@/components/saas-ui/hint'
import { PlaygroundReply, UserMessage } from '../components/playground-reply'
import { RunDetailDialog } from '../components/run-detail-dialog'
import { formatCacheHitRate, type ConversationTurn } from '../utils/playground-messages'
import { Select } from '../components/saas-ui/select'
import { useCollection, useListResult } from '../hooks/use-collection'
import { usePlaygroundHistory } from '../hooks/use-playground-history'
import { usePlaygroundStream } from '../hooks/use-playground-stream'
import { getAgentBindings, listAgentOptions } from '../api/agents'
import {
  clearPlaygroundMessages,
  createPlaygroundSession,
  deletePlaygroundSession,
  listPlaygroundSessions,
  type PlaygroundSessionView,
} from '../api/playground'
import type { AgentMcpBindingView } from '../api/agents'

const MAX_VISIBLE_TURNS = 60
const EMPTY_BINDINGS: AgentMcpBindingView[] = []

const HistoryTurn = memo(function HistoryTurn({ turn, agentName, bindings, onInspectRun }: {
  turn: ConversationTurn
  agentName: string
  bindings: AgentMcpBindingView[]
  onInspectRun: (id: number) => void
}) {
  return (
    <div data-turn-id={turn.id} className='flex flex-col gap-6'>
      {turn.prompt != null && <UserMessage text={turn.prompt} />}
      {(turn.steps.length > 0 || turn.error) && (
        <PlaygroundReply {...{ agentName, bindings, onInspectRun }} runId={turn.runId} steps={turn.steps} error={turn.error} />
      )}
    </div>
  )
})

export function PlaygroundPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const agents = useCollection(listAgentOptions)
  const preferredAgent = useMemo(
    () => agents.rows.find((a) => a.enabled && a.modelAvailable) ?? agents.rows[0],
    [agents.rows],
  )

  const paramAgentId = searchParams.get('agentId') ?? ''
  const selectedAgentId = useMemo(() => {
    if (paramAgentId && agents.rows.some((a) => String(a.id) === paramAgentId)) {
      return Number(paramAgentId)
    }
    return preferredAgent?.id ?? null
  }, [paramAgentId, agents.rows, preferredAgent])

  const selectedAgent = agents.rows.find((a) => a.id === selectedAgentId) ?? null

  const boundAgentId = selectedAgent?.mcpCount ? selectedAgent.id : null
  const bindings = useListResult(useCallback((signal: AbortSignal) =>
    boundAgentId == null ? Promise.resolve(EMPTY_BINDINGS) : getAgentBindings(boundAgentId, signal),
  [boundAgentId]))

  const [sessions, setSessions] = useState<PlaygroundSessionView[]>([])
  const [sessionsLoading, setSessionsLoading] = useState(false)
  const [activeSessionKey, setActiveSessionKey] = useState<string>('')
  const history = usePlaygroundHistory()
  const { turns, loading: historyLoading } = history
  const [windowEnd, setWindowEnd] = useState<number | null>(null)
  const [failedDraft, setFailedDraft] = useState<string | null>(null)
  const anchor = useRef<{ id: string; top: number } | null>(null)
  const [pendingUserText, setPendingUserText] = useState<string | null>(null)
  const [input, setInput] = useState('')
  const [pageError, setPageError] = useState<string | null>(null)
  const [sidebarHidden, setSidebarHidden] = useState(false)
  const [inspectRunId, setInspectRunId] = useState<number | null>(null)

  const stream = usePlaygroundStream()
  const scrollRef = useRef<HTMLDivElement | null>(null)
  const contentRef = useRef<HTMLDivElement | null>(null)
  const followRef = useRef(true)
  const lastScrollTop = useRef(0)
  const [showLatest, setShowLatest] = useState(false)
  const [creating, setCreating] = useState(false)
  const busy = stream.state.streaming || stream.state.confirming || creating
  const canSwitch = !creating && !stream.state.streaming && !stream.state.checking
  const sessionRequest = useRef<AbortController | null>(null)

  const { streaming, runId, error, steps, confirming, sessionKey, sessionId } = stream.state
  const { reset: resetStream } = stream
  const { open: openHistory, complete: completeHistory, load: loadHistory } = history
  const selectSession = useCallback((key: string) => {
    sessionRequest.current?.abort()
    setSessionsLoading(false)
    resetStream()
    openHistory(key)
    setActiveSessionKey(key)
    setPendingUserText(null)
    setFailedDraft(null)
    setInspectRunId(null)
    setWindowEnd(null)
    setPageError(null)
    anchor.current = null
  }, [openHistory, resetStream])

  const reloadSessions = useCallback(async (agentId: number, selectFirst = false) => {
    sessionRequest.current?.abort()
    const controller = new AbortController()
    sessionRequest.current = controller
    if (selectFirst) setSessionsLoading(true)
    try {
      const list = await listPlaygroundSessions(agentId, 20, controller.signal)
      if (controller.signal.aborted) return
      setSessions(list)
      if (selectFirst) selectSession(list[0]?.sessionKey ?? '')
    } catch (err) {
      if (!controller.signal.aborted) setPageError(err instanceof Error ? err.message : '加载调试会话失败')
    } finally {
      if (!controller.signal.aborted) setSessionsLoading(false)
    }
  }, [selectSession])

  useEffect(() => {
    setSessions([])
    selectSession('')
    if (selectedAgentId != null) void reloadSessions(selectedAgentId, true)
    return () => sessionRequest.current?.abort()
  }, [selectedAgentId, reloadSessions, selectSession])

  useEffect(() => {
    if (!activeSessionKey || busy || historyLoading) return
    function refreshVisible() {
      if (!document.hidden) void loadHistory(activeSessionKey, 'newer')
    }
    document.addEventListener('visibilitychange', refreshVisible)
    return () => document.removeEventListener('visibilitychange', refreshVisible)
  }, [activeSessionKey, busy, historyLoading, loadHistory])

  useLayoutEffect(() => {
    if (!pendingUserText || selectedAgentId == null) return
    if (sessionKey && !activeSessionKey) {
      setActiveSessionKey(sessionKey)
      const created = {
        sessionKey, id: sessionId ?? 0, agentId: selectedAgentId, title: pendingUserText.slice(0, 40),
        lastActiveAt: new Date().toISOString(), createdAt: new Date().toISOString(),
      }
      setSessions(list => list.some(item => item.sessionKey === sessionKey) ? list : [created, ...list].slice(0, 20))
    }
    if (streaming || confirming) return
    if (runId != null && sessionKey) {
      completeHistory(sessionKey, { id: -runId, runId, prompt: pendingUserText, steps, error })
      void reloadSessions(selectedAgentId)
    } else {
      setPageError(error || '无法确认本次发送，请检查运行记录')
      if (input) setFailedDraft(pendingUserText)
      else setInput(pendingUserText)
    }
    setPendingUserText(null)
  }, [pendingUserText, selectedAgentId, activeSessionKey, sessionKey, sessionId, streaming, confirming,
    runId, steps, error, input, completeHistory, reloadSessions])

  function scrollToLatest() {
    setWindowEnd(null)
    anchor.current = null
    followRef.current = true
    setShowLatest(false)
    const el = scrollRef.current
    if (el) {
      el.scrollTop = el.scrollHeight
      lastScrollTop.current = el.scrollTop
    }
  }

  useEffect(() => {
    scrollToLatest()
    const content = contentRef.current
    if (!content) return
    const observer = new ResizeObserver(() => {
      if (followRef.current) scrollToLatest()
    })
    observer.observe(content)
    if (scrollRef.current) observer.observe(scrollRef.current)
    return () => observer.disconnect()
  }, [activeSessionKey])

  const end = Math.min(windowEnd ?? turns.length, turns.length)
  const start = Math.max(0, end - MAX_VISIBLE_TURNS)
  const visible = useMemo(() => turns.slice(start, end), [turns, start, end])
  const replyProps = {
    agentName: selectedAgent?.name ?? 'Agent',
    bindings: bindings.data ?? EMPTY_BINDINGS,
    onInspectRun: setInspectRunId,
  }

  function loadOlder() {
    const el = scrollRef.current
    if (!el || historyLoading) return
    const firstVisible = Array.from(el.querySelectorAll<HTMLElement>('[data-turn-id]'))
      .find(node => node.getBoundingClientRect().bottom > el.getBoundingClientRect().top)
    if (firstVisible) {
      anchor.current = { id: firstVisible.dataset.turnId!, top: firstVisible.getBoundingClientRect().top }
    }
    followRef.current = false
    setShowLatest(true)
    if (start > 0) setWindowEnd(end - Math.min(20, start))
    else {
      if (end >= MAX_VISIBLE_TURNS) setWindowEnd(end)
      void history.load(activeSessionKey, 'older')
    }
  }

  useLayoutEffect(() => {
    const el = scrollRef.current
    if (!el || historyLoading === 'older') return
    if (followRef.current && windowEnd == null) {
      el.scrollTop = el.scrollHeight
      lastScrollTop.current = el.scrollTop
    }
    if (!anchor.current) return
    const { id, top } = anchor.current
    const node = el.querySelector<HTMLElement>('[data-turn-id="' + id + '"]')
    if (node) {
      el.scrollTop += node.getBoundingClientRect().top - top
      lastScrollTop.current = el.scrollTop
    }
    anchor.current = null
  }, [visible, historyLoading, windowEnd])

  async function handleNewSession() {
    if (selectedAgentId == null || busy) return
    setPageError(null)
    setCreating(true)
    sessionRequest.current?.abort()
    setSessionsLoading(false)
    try {
      const created = await createPlaygroundSession(selectedAgentId)
      selectSession(created.sessionKey)
      setSessions(list => [created, ...list].slice(0, 20))
    } catch (err) {
      setPageError(err instanceof Error ? err.message : '新建会话失败')
    } finally {
      setCreating(false)
    }
  }

  async function handleClearMessages() {
    if (!activeSessionKey || busy) return
    setPageError(null)
    setCreating(true)
    try {
      await clearPlaygroundMessages(activeSessionKey)
      resetStream()
      history.reset()
      setWindowEnd(null)
      setFailedDraft(null)
    } catch (err) {
      setPageError(err instanceof Error ? err.message : '清空上下文失败')
    } finally {
      setCreating(false)
    }
  }

  async function handleDeleteSession(sessionKey: string) {
    if (selectedAgentId == null || busy) return
    setPageError(null)
    setCreating(true)
    try {
      await deletePlaygroundSession(sessionKey)
      if (sessionKey === activeSessionKey) selectSession('')
      await reloadSessions(selectedAgentId, sessionKey === activeSessionKey)
    } catch (err) {
      setPageError(err instanceof Error ? err.message : '删除会话失败')
    } finally {
      setCreating(false)
    }
  }

  async function handleSend() {
    const text = input.trim()
    if (!text || selectedAgentId == null || !canSend) return
    setPageError(null)

    sessionRequest.current?.abort()
    history.suspend()
    scrollToLatest()
    setInput('')
    setPendingUserText(text)
    await stream.sendMessage({
      agentId: selectedAgentId,
      sessionKey: activeSessionKey || undefined,
      message: text,
    })
  }

  function handleKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault()
      void handleSend()
    }
  }

  const canSend =
    !!selectedAgent && selectedAgent.enabled && selectedAgent.modelAvailable && !busy && historyLoading !== 'initial' && !sessionsLoading

  if (!agents.loading && agents.rows.length === 0) {
    return (
      <div className='af-playground-root items-center justify-center p-6'>
        <Empty className='af-empty'>
          <Bot size={28} aria-hidden='true' />
          <EmptyTitle>暂无可调试的 Agent</EmptyTitle>
          <EmptyDescription>
            请先前往{' '}
            <Link className='af-link-btn' to='/agents'>
              Agent 管理
            </Link>{' '}
            创建并绑定模型。
          </EmptyDescription>
        </Empty>
      </div>
    )
  }

  return (
    <>
      <section className='af-playground-root' aria-label='Web Playground'>
        {(pageError || agents.error) && (
          <div className='border-b border-border px-4 py-2'>
            <Alert variant='destructive' className='af-alert-box'>
              <span>{pageError || agents.error}</span>
              <Button variant='outline' size='sm' type='button' onClick={() => setPageError(null)}>
                关闭
              </Button>
            </Alert>
          </div>
        )}

        <div className='af-playground-grid' data-sidebar-hidden={sidebarHidden}>
          {!sidebarHidden && (
            <aside className='af-pg-sidebar' aria-label='调试会话列表'>
              <div className='af-pg-sidebar-head'>
                <Label>
                  <span>调试 Agent</span>
                  <Select
                    disabled={!canSwitch || agents.rows.length === 0}
                    value={selectedAgentId != null ? String(selectedAgentId) : ''}
                    placeholder={agents.loading ? '正在加载 Agent…' : '请选择 Agent'}
                    onValueChange={(agentId) => {
                      const next = new URLSearchParams(searchParams)
                      if (agentId) next.set('agentId', agentId)
                      else next.delete('agentId')
                      setSearchParams(next, { replace: true })
                    }}
                    options={agents.rows.map((agent) => ({
                      value: String(agent.id),
                      label: agent.name + (!agent.enabled ? ' [已停用]' : !agent.modelAvailable ? ' [模型不可用]' : ''),
                    }))}
                  />
                </Label>
                {selectedAgent && (
                  <div className='af-pg-agent-info'>
                    <Badge variant='secondary' className='af-badge max-w-full'>
                      <Cpu className='size-3' aria-hidden='true' />
                      <span className='truncate'>{selectedAgent.modelDisplayName ?? selectedAgent.modelCode ?? '未绑定'}</span>
                    </Badge>
                    {selectedAgent.knowledgeCount > 0 && (
                      <Badge variant='secondary' className='af-badge'>
                        <BookOpen className='size-3' aria-hidden='true' />
                        {selectedAgent.knowledgeCount} 知识库
                      </Badge>
                    )}
                    {selectedAgent.mcpCount > 0 && (
                      <Badge variant='secondary' className='af-badge'>
                        <Wrench className='size-3' aria-hidden='true' />
                        {selectedAgent.mcpCount} MCP
                      </Badge>
                    )}
                    {bindings.error && (
                      <Button variant='link' size='sm' onClick={bindings.reload}>重试加载工具名称</Button>
                    )}
                  </div>
                )}
                <Button
                  variant='outline'
                  size='sm'
                  type='button'
                  className='w-full justify-center'
                  disabled={selectedAgentId == null || busy}
                  onClick={() => void handleNewSession()}
                >
                  <MessageSquarePlus size={14} aria-hidden='true' />
                  新建会话
                </Button>
              </div>

              <div className='af-pg-sessions-head'>
                <span>最近会话</span>
                <span>{sessions.length}</span>
              </div>

              <div className='af-pg-sessions'>
                {sessionsLoading && sessions.length === 0 ? (
                  <div className='af-muted px-2 py-3 text-xs'>加载会话中…</div>
                ) : sessions.length === 0 ? (
                  <div className='af-muted px-2 py-3 text-xs leading-relaxed'>
                    当前 Agent 尚无调试会话，发送消息将自动创建。
                  </div>
                ) : (
                  sessions.map((session) => (
                    <div
                      key={session.sessionKey}
                      className={`af-pg-session-item ${session.sessionKey === activeSessionKey ? 'is-active' : ''}`}
                    >
                      <Hint text={session.title ?? session.sessionKey}>
                        <Button
                          variant='ghost'
                          type='button'
                          className='af-pg-session-title'
                          aria-current={session.sessionKey === activeSessionKey ? 'true' : undefined}
                          disabled={!canSwitch}
                          onClick={() => {
                            if (session.sessionKey === activeSessionKey) return
                            selectSession(session.sessionKey)
                          }}
                        >
                          <MessageSquare className='size-3.5 shrink-0 opacity-60' aria-hidden='true' />
                          <span className='truncate'>{session.title || '新调试会话'}</span>
                        </Button>
                      </Hint>
                      <Button
                        variant='ghost'
                        size='icon-xs'
                        type='button'
                        className='af-pg-session-delete'
                        aria-label='删除会话'
                        disabled={busy}
                        onClick={() => void handleDeleteSession(session.sessionKey)}
                      >
                        <Trash2 size={13} aria-hidden='true' />
                      </Button>
                    </div>
                  ))
                )}
              </div>
            </aside>
          )}

          <div className='af-pg-main'>
            <div className='af-pg-topbar'>
              <div className='af-pg-title'>
                <Hint text={sidebarHidden ? '展开会话栏' : '收起会话栏'}>
                  <Button
                    variant='ghost'
                    size='icon-sm'
                    type='button'
                    aria-label={sidebarHidden ? '展开会话栏' : '收起会话栏'}
                    onClick={() => setSidebarHidden((v) => !v)}
                    className='text-muted-foreground hover:text-foreground'
                  >
                    <PanelLeft className='size-4' aria-hidden='true' />
                  </Button>
                </Hint>
                <span
                  className='af-icon-badge'
                  data-size='sm'
                  style={{ '--badge-tone': 'var(--tone-emerald)' } as CSSProperties}
                  aria-hidden='true'
                >
                  <Bot className='size-3.5' />
                </span>
                <strong>{selectedAgent?.name ?? 'Playground'}</strong>
                {activeSessionKey && (
                  <Hint text={activeSessionKey}>
                    <span className='af-mono af-muted hidden max-w-52 truncate sm:inline'>{activeSessionKey}</span>
                  </Hint>
                )}
              </div>

              <div className='flex items-center gap-2'>
                {stream.state.streaming && (
                  <Badge variant='secondary' className='af-badge af-badge-warning'>
                    <Spinner className='size-3' aria-hidden='true' />
                    {runId == null ? '正在连接' : !stream.state.started ? '正在排队' :
                      stream.state.retrieving ? '正在检索知识库' : stream.state.step === 0 ? '正在准备上下文' :
                      steps.at(-1)?.tools.some(tool => tool.status === 'running') ? '正在调用工具' :
                      '第 ' + stream.state.step + ' 步执行中'}
                    {(stream.state.queueMs ?? 0) >= 100 && ` · 排队 ${stream.state.queueMs} ms`}
                  </Badge>
                )}
                {stream.state.contextCompacted && (
                  <Badge
                    variant='secondary'
                    className='af-badge af-badge-warning'
                    title='本次运行已触发上下文窗口预算裁剪（仅影响模型请求视图，不改写历史记录）'
                  >
                    已压缩上下文
                  </Badge>
                )}
                {stream.state.metrics && !stream.state.streaming && (
                  <button
                    type='button'
                    onClick={() => setInspectRunId(stream.state.metrics!.runId)}
                    className='af-mono rounded-(--radius-badge) border border-border bg-(--surface-subtle) px-2 py-0.5 text-[0.72rem] text-muted-foreground transition-colors hover:border-(--border-strong) hover:text-foreground'
                    title='点击查看完整执行轨迹'
                  >
                    Run #{stream.state.metrics.runId} · {stream.state.metrics.steps} 步 · Tokens{' '}
                    {stream.state.metrics.promptTokens}/{stream.state.metrics.completionTokens}
                    {(() => {
                      const hitRate = formatCacheHitRate(
                        stream.state.metrics.promptTokens,
                        stream.state.metrics.cachedPromptTokens,
                      )
                      return hitRate ? ` · 缓存 ${hitRate}` : ''
                    })()}
                  </button>
                )}
                <Hint text='清空当前会话上下文'>
                  <Button
                    variant='ghost'
                    size='sm'
                    type='button'
                    className='h-7 gap-1 px-2 text-xs text-muted-foreground hover:text-foreground'
                    disabled={!activeSessionKey || busy}
                    onClick={() => void handleClearMessages()}
                  >
                    <Eraser size={13} aria-hidden='true' />
                    <span className='hidden sm:inline'>清空</span>
                  </Button>
                </Hint>
              </div>
            </div>

            <div className='af-pg-thread'>
              <div
                ref={scrollRef}
                className='af-pg-messages'
                onScroll={(event) => {
                  const el = event.currentTarget
                  const movedUp = el.scrollTop < lastScrollTop.current - 1
                  lastScrollTop.current = el.scrollTop
                  if (windowEnd == null && el.scrollHeight - el.clientHeight - el.scrollTop < 48) followRef.current = true
                  else if (movedUp) followRef.current = false
                  setShowLatest(!followRef.current)
                }}
              >
                <div className='af-pg-thread-content' ref={contentRef}>
                  {failedDraft && (
                    <div role='alert' className='flex items-center gap-2 text-sm'>
                      上次发送失败，已保留原消息
                      <Button type='button' size='sm' variant='outline' onClick={() => {
                        setInput(draft => failedDraft + (draft ? '\n' + draft : ''))
                        setFailedDraft(null)
                      }}>恢复原消息</Button>
                    </div>
                  )}
                  {history.error && (
                    <div role='alert' className='flex items-center gap-2 text-sm'>
                      {history.error}
                      <Button type='button' size='sm' variant='outline' disabled={busy} onClick={() => {
                        if (history.retryDirection === 'older') loadOlder()
                        else void history.load(activeSessionKey, history.retryDirection)
                      }}>重试加载</Button>
                    </div>
                  )}
                  {(start > 0 || history.hasOlder) && (
                    <Button type='button' variant='outline' className='self-center' size='sm'
                      disabled={historyLoading != null} onClick={loadOlder}>
                      {historyLoading === 'older' ? '加载中…' : '加载更早的消息'}
                    </Button>
                  )}
                  {turns.length === 0 && !pendingUserText && !history.error && (
                    historyLoading === 'initial' || sessionsLoading ? (
                      <div className='m-auto flex items-center gap-2 text-xs text-muted-foreground'>
                        <Spinner className='size-4' aria-hidden='true' />
                        <span>正在加载对话历史…</span>
                      </div>
                    ) : (
                      <div className='m-auto flex max-w-md flex-col items-center gap-3 py-10 text-center'>
                        <span
                          className='af-icon-badge size-11 rounded-(--radius-card)'
                          style={{ '--badge-tone': 'var(--tone-emerald)' } as CSSProperties}
                        >
                          <Bot className='size-5' aria-hidden='true' />
                        </span>
                        <div className='space-y-1'>
                          <h2 className='text-base font-semibold tracking-tight text-foreground'>
                            {selectedAgent?.name ?? '开始在线调试'}
                          </h2>
                          <p className='text-xs leading-relaxed text-muted-foreground'>
                            {selectedAgent?.description || '发送一条消息开始调试，实时观测思考过程、技能加载、知识库检索与 MCP 工具调用。'}
                          </p>
                        </div>
                        {selectedAgent && (
                          <div className='flex flex-wrap items-center justify-center gap-1.5 pt-1'>
                            <Badge variant='secondary' className='af-badge'>
                              {selectedAgent.modelDisplayName ?? selectedAgent.modelCode}
                            </Badge>
                            <Badge variant='secondary' className='af-badge'>
                              最多 {selectedAgent.maxSteps} 步
                            </Badge>
                            <Badge variant='secondary' className='af-badge'>
                              历史窗口 {selectedAgent.historyWindowSize} 轮
                            </Badge>
                          </div>
                        )}
                      </div>
                    )
                  )}
                  {visible.map(turn => (
                    <HistoryTurn key={turn.runId ?? turn.id} turn={turn} {...replyProps} />
                  ))}
                  {pendingUserText && (
                    <>
                      <UserMessage text={pendingUserText} />
                      <PlaygroundReply {...replyProps} runId={runId} steps={steps} streaming={streaming} error={error} />
                    </>
                  )}
                </div>
              </div>
              {showLatest && (
                <Button variant='outline' size='sm' type='button' className='af-pg-latest' onClick={scrollToLatest}>
                  <ArrowDown size={14} aria-hidden='true' />
                  回到最新
                </Button>
              )}
            </div>

            <div className='af-pg-composer-wrap'>
              <div className='af-pg-composer-box'>
                <Textarea
                  rows={2}
                  placeholder={
                    !selectedAgent
                      ? '请先选择 Agent'
                      : !selectedAgent.enabled || !selectedAgent.modelAvailable
                        ? '当前 Agent 或其绑定模型已停用，无法发起对话'
                        : '输入消息给 Agent，或用 /技能名 手动调用已绑定的技能…'
                  }
                  disabled={!selectedAgent?.enabled || !selectedAgent.modelAvailable || creating}
                  value={input}
                  onChange={(event) => setInput(event.target.value)}
                  onKeyDown={handleKeyDown}
                />
                <div className='af-pg-composer-bar'>
                  <span className='hidden items-center gap-1.5 text-[0.72rem] text-muted-foreground sm:inline-flex'>
                    <kbd className='af-kbd'>Enter</kbd> 发送 · <kbd className='af-kbd'>Shift</kbd>+<kbd className='af-kbd'>Enter</kbd> 换行
                  </span>
                  <div className='ml-auto flex items-center gap-2'>
                    {confirming ? (
                      <Button type='button' size='sm' variant='outline' disabled={stream.state.checking}
                        onClick={() => void stream.confirm()}>
                        {stream.state.checking ? '确认运行状态中…' : '重新查询运行状态'}
                      </Button>
                    ) : stream.state.streaming ? (
                      <Button variant='destructive' size='sm' type='button' onClick={stream.stop}>
                        <Square size={13} aria-hidden='true' />
                        停止生成
                      </Button>
                    ) : (
                      <Button size='sm' type='button' disabled={!canSend || !input.trim()} onClick={() => void handleSend()}>
                        <ArrowUp size={14} aria-hidden='true' />
                        发送
                      </Button>
                    )}
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      {inspectRunId !== null && (
        <RunDetailDialog key={inspectRunId} runId={inspectRunId} onClose={() => setInspectRunId(null)} />
      )}
    </>
  )
}
