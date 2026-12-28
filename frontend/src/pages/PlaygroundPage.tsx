import { Fragment, useCallback, useEffect, useMemo, useRef, useState, type CSSProperties, type KeyboardEvent } from 'react'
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
import { attachRunTelemetry, formatCacheHitRate, groupMessages, type ReplyStep } from '../utils/playground-messages'
import { Select } from '../components/saas-ui/select'
import { useCollection } from '../hooks/use-collection'
import { usePlaygroundStream } from '../hooks/use-playground-stream'
import { listAgents } from '../api/agents'
import {
  clearPlaygroundMessages,
  createPlaygroundSession,
  deletePlaygroundSession,
  listPlaygroundMessages,
  listPlaygroundSessions,
  type PlaygroundSessionView,
} from '../api/playground'
import type { ChatMessageView } from '../api/runs'

const loadAgents = (signal: AbortSignal) => listAgents({}, signal)

export function PlaygroundPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const agents = useCollection(loadAgents)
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

  const [sessions, setSessions] = useState<PlaygroundSessionView[]>([])
  const [sessionsLoading, setSessionsLoading] = useState(false)
  const [activeSessionKey, setActiveSessionKey] = useState<string>('')
  const [messages, setMessages] = useState<ChatMessageView[]>([])
  const [runTelemetry, setRunTelemetry] = useState<Record<number, ReplyStep[]>>({})
  const [messagesLoading, setMessagesLoading] = useState(false)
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
  const busy = stream.state.streaming || creating
  const sessionRequest = useRef<AbortController | null>(null)

  const reloadSessions = useCallback(async (agentId: number, keepSessionKey?: string) => {
    sessionRequest.current?.abort()
    const controller = new AbortController()
    sessionRequest.current = controller
    setSessionsLoading(true)
    try {
      const list = await listPlaygroundSessions(agentId, 20, controller.signal)
      if (controller.signal.aborted) return
      setSessions(list)
      if (keepSessionKey) {
        setActiveSessionKey(keepSessionKey)
      } else if (list.length > 0) {
        setActiveSessionKey((prev) => (list.some((s) => s.sessionKey === prev) ? prev : list[0].sessionKey))
      } else {
        setActiveSessionKey('')
      }
    } catch (err) {
      if (!controller.signal.aborted) setPageError(err instanceof Error ? err.message : '加载调试会话失败')
    } finally {
      if (!controller.signal.aborted) setSessionsLoading(false)
    }
  }, [])

  useEffect(() => {
    stream.reset()
    setPendingUserText(null)
    setSessions([])
    setMessages([])
    setRunTelemetry({})
    setActiveSessionKey('')
    if (selectedAgentId != null) void reloadSessions(selectedAgentId)
    return () => sessionRequest.current?.abort()
  }, [selectedAgentId, reloadSessions, stream.reset])

  const { streaming, runId, error, steps, metrics } = stream.state
  useEffect(() => {
    if (runId == null || !steps.some((step) => step.metrics != null || step.tools.some((t) => t.durationMs != null))) {
      return
    }
    setRunTelemetry((prev) => ({ ...prev, [runId]: steps }))
  }, [runId, steps])

  useEffect(() => {
    if (!activeSessionKey || streaming) {
      setMessagesLoading(false)
      return
    }
    const controller = new AbortController()
    const { signal } = controller
    setMessagesLoading(true)
    listPlaygroundMessages(activeSessionKey, signal)
      .then((list) => {
        if (signal.aborted) return
        setMessages(list)
        if (!error) setPendingUserText(null)
      })
      .catch((err: unknown) => {
        if (!signal.aborted) setPageError(err instanceof Error ? err.message : '加载消息历史失败')
      })
      .finally(() => {
        if (!signal.aborted) setMessagesLoading(false)
      })
    return () => controller.abort()
  }, [activeSessionKey, streaming, error, metrics])

  useEffect(() => {
    if (error && runId == null && pendingUserText) {
      setInput((draft) => draft || pendingUserText)
    }
  }, [error, runId, pendingUserText])

  useEffect(() => {
    if (selectedAgentId == null || !activeSessionKey.startsWith(`PLAYGROUND:${selectedAgentId}:`)) return
    if (!streaming && (metrics || error)) void reloadSessions(selectedAgentId)
  }, [selectedAgentId, activeSessionKey, streaming, metrics, error, reloadSessions])

  function scrollToLatest() {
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

  const turns = useMemo(
    () => attachRunTelemetry(groupMessages(messages), runTelemetry),
    [messages, runTelemetry],
  )
  const replyProps = {
    agentName: selectedAgent?.name ?? 'Agent',
    bindings: selectedAgent?.mcpBindings ?? [],
    onInspectRun: (id: number) => setInspectRunId(id),
  }

  async function handleNewSession() {
    if (selectedAgentId == null || busy) return
    setPageError(null)
    setCreating(true)
    try {
      const created = await createPlaygroundSession(selectedAgentId)
      stream.reset()
      setPendingUserText(null)
      setMessages([])
      setRunTelemetry({})
      await reloadSessions(selectedAgentId, created.sessionKey)
    } catch (err) {
      setPageError(err instanceof Error ? err.message : '新建会话失败')
    } finally {
      setCreating(false)
    }
  }

  async function handleClearMessages() {
    if (!activeSessionKey || stream.state.streaming) return
    setPageError(null)
    try {
      await clearPlaygroundMessages(activeSessionKey)
      stream.reset()
      setPendingUserText(null)
      setMessages([])
      setRunTelemetry({})
    } catch (err) {
      setPageError(err instanceof Error ? err.message : '清空上下文失败')
    }
  }

  async function handleDeleteSession(sessionKey: string) {
    if (selectedAgentId == null || stream.state.streaming) return
    setPageError(null)
    try {
      await deletePlaygroundSession(sessionKey)
      if (sessionKey === activeSessionKey) {
        stream.reset()
        setPendingUserText(null)
        setMessages([])
        setRunTelemetry({})
        setActiveSessionKey('')
      }
      await reloadSessions(selectedAgentId)
    } catch (err) {
      setPageError(err instanceof Error ? err.message : '删除会话失败')
    }
  }

  async function handleSend() {
    const text = input.trim()
    if (!text || selectedAgentId == null || !canSend) return
    setPageError(null)

    let targetKey = activeSessionKey
    if (!targetKey) {
      setCreating(true)
      try {
        const created = await createPlaygroundSession(selectedAgentId)
        targetKey = created.sessionKey
        setSessions((prev) => [created, ...prev])
        setActiveSessionKey(targetKey)
      } catch (err) {
        setPageError(err instanceof Error ? err.message : '创建会话失败')
        return
      } finally {
        setCreating(false)
      }
    }

    scrollToLatest()
    setInput('')
    setPendingUserText(text)
    await stream.sendMessage({
      agentId: selectedAgentId,
      sessionKey: targetKey,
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
    !!selectedAgent && selectedAgent.enabled && selectedAgent.modelAvailable && !busy && !messagesLoading && !sessionsLoading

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
                    disabled={busy || agents.rows.length === 0}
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
                    {selectedAgent.knowledgeBaseIds.length > 0 && (
                      <Badge variant='secondary' className='af-badge'>
                        <BookOpen className='size-3' aria-hidden='true' />
                        {selectedAgent.knowledgeBaseIds.length} 知识库
                      </Badge>
                    )}
                    {(selectedAgent.mcpBindings?.length ?? 0) > 0 && (
                      <Badge variant='secondary' className='af-badge'>
                        <Wrench className='size-3' aria-hidden='true' />
                        {selectedAgent.mcpBindings.length} MCP
                      </Badge>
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
                          disabled={busy}
                          onClick={() => {
                            if (session.sessionKey === activeSessionKey) return
                            stream.reset()
                            setMessages([])
                            setRunTelemetry({})
                            setPendingUserText(null)
                            setActiveSessionKey(session.sessionKey)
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
                    第 {Math.max(1, stream.state.step)} 步执行中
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
                  if (el.scrollHeight - el.clientHeight - el.scrollTop < 48) followRef.current = true
                  else if (movedUp) followRef.current = false
                  setShowLatest(!followRef.current)
                }}
              >
                <div className='af-pg-thread-content' ref={contentRef}>
                  {turns.length === 0 && !pendingUserText && (
                    messagesLoading || sessionsLoading ? (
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
                            {selectedAgent?.description || '发送一条消息开始调试，实时观测思考过程、知识库检索与 MCP 工具调用。'}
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
                              历史窗口 {selectedAgent.historyWindowSize} 条
                            </Badge>
                          </div>
                        )}
                      </div>
                    )
                  )}
                  {turns.map((turn) => {
                    if (pendingUserText && runId != null && turn.runId === runId) return null
                    return (
                      <Fragment key={turn.id}>
                        {turn.prompt != null && <UserMessage text={turn.prompt} />}
                        {turn.steps.length > 0 && <PlaygroundReply {...replyProps} runId={turn.runId} steps={turn.steps} />}
                      </Fragment>
                    )
                  })}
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
                        : '输入消息给 Agent…'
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
                    {stream.state.streaming ? (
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
