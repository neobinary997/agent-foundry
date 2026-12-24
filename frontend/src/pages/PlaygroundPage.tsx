import { Fragment, useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react'
import { Link, useSearchParams } from 'react-router'
import {
  ArrowDown,
  Bot,
  Eraser,
  MessageSquarePlus,
  Send,
  Square,
  Trash2,
} from 'lucide-react'
import { Alert } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Empty, EmptyTitle, EmptyDescription } from '@/components/ui/empty'
import { Label } from '@/components/ui/label'
import { Spinner } from '@/components/ui/spinner'
import { Textarea } from '@/components/ui/textarea'
import { Hint } from '@/components/saas-ui/hint'
import { PlaygroundReply, UserMessage } from '../components/playground-reply'
import { groupMessages } from '../utils/playground-messages'
import { Select } from '../components/saas-ui/select'
import { SectionPage } from '../components/saas-ui/section-page'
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
  const [messagesLoading, setMessagesLoading] = useState(false)
  const [pendingUserText, setPendingUserText] = useState<string | null>(null)
  const [input, setInput] = useState('')
  const [pageError, setPageError] = useState<string | null>(null)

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
        setActiveSessionKey((prev) =>
          list.some((s) => s.sessionKey === prev) ? prev : list[0].sessionKey,
        )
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
    setActiveSessionKey('')
    if (selectedAgentId != null) void reloadSessions(selectedAgentId)
    return () => sessionRequest.current?.abort()
  }, [selectedAgentId, reloadSessions, stream.reset])

  const { streaming, runId, error, steps, metrics } = stream.state
  useEffect(() => {
    if (!activeSessionKey || streaming) {
      setMessagesLoading(false)
      return
    }
    const controller = new AbortController()
    const { signal } = controller
    setMessagesLoading(true)
    listPlaygroundMessages(activeSessionKey, signal).then((list) => {
      if (signal.aborted) return
      setMessages(list)
      if (!error) setPendingUserText(null)
    }).catch((err: unknown) => {
      if (!signal.aborted) setPageError(err instanceof Error ? err.message : '加载消息历史失败')
    }).finally(() => {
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

  const turns = useMemo(() => groupMessages(messages), [messages])
  const replyProps = {
    agentName: selectedAgent?.name ?? 'Agent',
    bindings: selectedAgent?.mcpBindings ?? [],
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

  const canSend = !!selectedAgent && selectedAgent.enabled && selectedAgent.modelAvailable && !busy && !messagesLoading && !sessionsLoading

  return (
    <SectionPage
      title='Web Playground'
      innerScroll
      actions={
        <>
          <Button variant='outline'
            type='button'
            disabled={selectedAgentId == null || busy}
            onClick={() => void handleNewSession()}
          >
            <MessageSquarePlus size={15} aria-hidden='true' />新建会话
          </Button>
          <Button variant='outline'
            type='button'
            disabled={!activeSessionKey || busy}
            onClick={() => void handleClearMessages()}
          >
            <Eraser size={15} aria-hidden='true' />清空上下文
          </Button>
        </>
      }
    >
      {(pageError || agents.error) && (
        <Alert variant='destructive' className='af-alert-box'>
          <span>{pageError || agents.error}</span>
          <Button variant='outline' type='button' onClick={() => setPageError(null)}>关闭</Button>
        </Alert>
      )}

      {!agents.loading && agents.rows.length === 0 ? (
        <Empty className='af-empty'>
          <Bot size={28} aria-hidden='true' />
          <EmptyTitle>暂无可调试的 Agent</EmptyTitle>
          <EmptyDescription>请先前往 <Link className='af-link-btn' to='/agents'>Agent 管理</Link> 创建并绑定模型。</EmptyDescription>
        </Empty>
      ) : (
        <div className='af-playground-grid'>
          <aside className='af-pg-sidebar' aria-label='调试会话列表'>
            <div className='af-pg-sidebar-head'>
              <Label>
                <span>选择调试 Agent</span>
                <Select
                  disabled={busy || agents.rows.length === 0}
                  value={selectedAgentId != null ? String(selectedAgentId) : ''}
                  placeholder={agents.loading ? '正在加载 Agent...' : '请选择 Agent'}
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
                <div className='af-muted af-pg-agent-info'>
                  <div>
                    模型：{selectedAgent.modelDisplayName ?? selectedAgent.modelCode ?? '未绑定'}
                  </div>
                  <div>
                    MCP：{(selectedAgent.mcpBindings?.length ?? 0) > 0
                      ? selectedAgent.mcpBindings.map((b) => b.mcpServerName ?? `#${b.mcpServerId}`).join(', ')
                      : '未绑定（纯对话）'}
                  </div>
                </div>
              )}
            </div>

            <div className='af-pg-sessions'>
              {sessionsLoading && sessions.length === 0 ? (
                <div className='af-muted' style={{ padding: '0.5rem' }}>加载会话中...</div>
              ) : sessions.length === 0 ? (
                <div className='af-muted' style={{ padding: '0.5rem' }}>
                  当前 Agent 尚无调试会话，直接发送消息或点击「新建会话」开始。
                </div>
              ) : (
                sessions.map((session) => (
                  <div
                    key={session.sessionKey}
                    className={`af-pg-session-item ${session.sessionKey === activeSessionKey ? 'is-active' : ''}`}
                  >
                    <Hint text={session.title ?? session.sessionKey}>
                      <Button variant='ghost'
                        type='button'
                        className='af-pg-session-title'
                        aria-current={session.sessionKey === activeSessionKey ? 'true' : undefined}
                        disabled={busy}
                        onClick={() => {
                          if (session.sessionKey === activeSessionKey) return
                          stream.reset()
                          setMessages([])
                          setPendingUserText(null)
                          setActiveSessionKey(session.sessionKey)
                        }}
                      >
                        {session.title || '新调试会话'}
                      </Button>
                    </Hint>
                    <Button variant='ghost' size='icon'
                      type='button'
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

          <div className='af-pg-main'>
            <div className='af-pg-topbar'>
              <div className='af-pg-title'>
                <strong>{selectedAgent?.name ?? 'Playground'}</strong>
                {activeSessionKey && <Hint text={activeSessionKey}><span className='af-mono af-muted'>{activeSessionKey}</span></Hint>}
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                {stream.state.streaming && (
                  <Badge variant='secondary' className='af-badge af-badge-warning'>
                    <Spinner className='size-3.5' aria-hidden='true' />
                    第 {Math.max(1, stream.state.step)} 步执行中
                  </Badge>
                )}
                {stream.state.metrics && !stream.state.streaming && (
                  <span className='af-muted af-mono'>
                    Run #{stream.state.metrics.runId} · {stream.state.metrics.steps} 步 · Tokens {stream.state.metrics.promptTokens}/{stream.state.metrics.completionTokens}
                  </span>
                )}
              </div>
            </div>

            <div className='af-pg-thread'>
              <div
                ref={scrollRef}
                className='af-pg-messages'
                onScroll={(event) => {
                  const el = event.currentTarget
                  // A scroll event from the previous auto-scroll can arrive after the next chunk.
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
                      <div className='af-muted'>正在加载对话历史...</div>
                    ) : (
                      <Empty className='af-empty' style={{ margin: 'auto' }}>
                        <Bot size={26} aria-hidden='true' />
                        <EmptyTitle>开始在线调试</EmptyTitle>
                        <EmptyDescription>发送消息，查看模型回答和工具调用详情。</EmptyDescription>
                      </Empty>
                    )
                  )}
                  {turns.map((turn) => {
                    if (pendingUserText && runId != null && turn.runId === runId) return null
                    return (
                      <Fragment key={turn.id}>
                        {turn.prompt != null && <UserMessage text={turn.prompt} />}
                        {turn.steps.length > 0 && (
                          <PlaygroundReply {...replyProps} runId={turn.runId} steps={turn.steps} />
                        )}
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
                <Button variant='outline' type='button' className='af-pg-latest' onClick={scrollToLatest}>
                  <ArrowDown size={14} aria-hidden='true' />回到最新
                </Button>
              )}
            </div>

            <div className='af-pg-composer'>
              <Textarea
                rows={2}
                placeholder={
                  !selectedAgent
                    ? '请先选择 Agent'
                    : !selectedAgent.enabled || !selectedAgent.modelAvailable
                      ? '当前 Agent 或其绑定模型已停用，无法发起对话'
                      : '输入消息，按 Enter 发送，Shift + Enter 换行...'
                }
                disabled={!selectedAgent?.enabled || !selectedAgent.modelAvailable || creating}
                value={input}
                onChange={(event) => setInput(event.target.value)}
                onKeyDown={handleKeyDown}
              />
              {stream.state.streaming ? (
                <Button variant='destructive' type='button' onClick={stream.stop}>
                  <Square size={14} aria-hidden='true' />停止
                </Button>
              ) : (
                <Button
                  type='button'
                  disabled={!canSend || !input.trim()}
                  onClick={() => void handleSend()}
                >
                  <Send size={14} aria-hidden='true' />发送
                </Button>
              )}
            </div>
          </div>
        </div>
      )}
    </SectionPage>
  )
}
