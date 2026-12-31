import { useEffect, useState } from 'react'
import { Bot, RefreshCw, Sparkles, User, Wrench } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import { DialogFrame, FieldGroup } from './saas-ui/form-dialog'
import { knowledgeModeLabels } from '../api/agents'
import { getRunDetail, type AgentRunDetailView, type KnowledgeTrace } from '../api/runs'
import { isKnowledgeTool, skillLabel } from '../utils/playground-messages'

function runStatusMeta(status: string) {
  switch (status) {
    case 'COMPLETED':
      return { cls: 'af-badge af-badge-success', text: '已完成' }
    case 'RUNNING':
    case 'QUEUED':
      return { cls: 'af-badge af-badge-warning', text: status === 'RUNNING' ? '运行中' : '排队中' }
    case 'MAX_STEPS_EXCEEDED':
      return { cls: 'af-badge af-badge-warning', text: '达到步数上限' }
    case 'TIMEOUT':
      return { cls: 'af-badge af-badge-danger', text: '执行超时' }
    default:
      return { cls: 'af-badge af-badge-danger', text: '执行失败' }
  }
}

const retrievalStatus = {
  EMPTY: '未命中相关资料',
  FAILED: '检索失败',
  LIMIT: '达到检索限制',
  NOT_CALLED: '未调用检索工具',
}

export function KnowledgeTraceDetails({ trace }: { trace: KnowledgeTrace }) {
  // Old records carry one automatic search directly on the trace.
  const calls = trace.calls?.length ? trace.calls : [trace]
  return (
    <FieldGroup
      title={
        <span className='inline-flex items-center gap-2'>
          <span>知识库检索</span>
          <Badge variant='secondary' className='af-badge'>
            {knowledgeModeLabels[trace.mode ?? 'AUTO']}
          </Badge>
        </span>
      }
    >
      {calls.map((call, index) => (
        <Card className='af-binding-card' key={index}>
          <div className='af-binding-head flex-wrap'>
            <strong className='text-[0.8125rem] font-semibold'>
              {trace.mode === 'TOOL' && call.status !== 'NOT_CALLED' && `第 ${index + 1} 次 · `}
              {call.status === 'HIT'
                ? `命中 ${call.hits.length} 个分片`
                : call.status === 'EMPTY' && index > 0
                  ? '未命中新资料'
                  : retrievalStatus[call.status]}
            </strong>
            {call.status !== 'NOT_CALLED' && <span className='af-mono af-muted'>{call.durationMs} ms</span>}
          </div>
          {call.hits.length > 0 && (
            <div className='grid gap-1.5 border-t border-border pt-2'>
              {call.hits.map((hit, i) => {
                const pct = Math.max(4, Math.min(100, Math.round(Math.max(0, hit.score) * 100)))
                return (
                  <div className='af-binding-head flex-wrap text-xs' key={hit.chunkId}>
                    <span className='text-foreground'>
                      资料 {hit.id ?? i + 1} · 知识库 #{hit.knowledgeBaseId} · 文档 #{hit.documentId} · 分片 #{hit.chunkId}
                    </span>
                    <span className='inline-flex items-center gap-2'>
                      <span className='hidden h-1.5 w-14 overflow-hidden rounded-full bg-muted sm:inline-block' aria-hidden='true'>
                        <span className='block h-full rounded-full bg-(--brand)' style={{ width: `${pct}%` }} />
                      </span>
                      <span className='af-mono text-muted-foreground'>相似度 {hit.score.toFixed(4)}</span>
                    </span>
                  </div>
                )
              })}
            </div>
          )}
        </Card>
      ))}
    </FieldGroup>
  )
}

export function RunDetailDialog({ runId, onClose }: { runId: number; onClose: () => void }) {
  const [detail, setDetail] = useState<AgentRunDetailView | null>(null)
  const [loading, setLoading] = useState(true)
  const [revision, setRevision] = useState(0)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    setLoading(true)
    setError(null)
    getRunDetail(runId, controller.signal).then(
      (data) => {
        if (!controller.signal.aborted) {
          setDetail(data)
          setLoading(false)
        }
      },
      (err: unknown) => {
        if (!controller.signal.aborted) {
          setError(err instanceof Error ? err.message : '加载运行详情失败')
          setLoading(false)
        }
      },
    )
    return () => controller.abort()
  }, [runId, revision])

  const current = detail?.run
  const knowledge = detail?.knowledge
  const status = current ? runStatusMeta(current.status) : null

  return (
    <DialogFrame
      size='large'
      open
      title={`运行详情 · #${runId}`}
      description={
        <span>
          {current ? (
            <>
              {current.agentName ?? `Agent #${current.agentId}`} ·{' '}
              <span className='af-mono'>{current.sessionKey ?? `#${current.sessionId}`}</span>
            </>
          ) : (
            '运行记录详情'
          )}
        </span>
      }
      saving={false}
      saveDisabled
      labels={{ cancel: '关闭', save: '', saving: '' }}
      error={error}
      onClose={onClose}
      onSave={onClose}
    >
      <div className='mb-4 flex items-center justify-between gap-2'>
        <div className='flex flex-wrap items-center gap-1.5'>
          {status && (
            <Badge variant='secondary' className={status.cls}>
              <span className='af-dot' aria-hidden='true' />
              {status.text}
            </Badge>
          )}
          {current?.modelDisplayName && (
            <Badge variant='secondary' className='af-badge'>
              {current.modelDisplayName}
            </Badge>
          )}
          {current?.sourceType && (
            <Badge variant='secondary' className='af-badge'>
              {current.sourceType}
            </Badge>
          )}
        </div>
        <Button variant='outline' size='sm' type='button' disabled={loading} onClick={() => setRevision((v) => v + 1)}>
          <RefreshCw className={'size-3.5' + (loading ? ' su-spin' : '')} aria-hidden='true' />
          刷新运行详情
        </Button>
      </div>

      {current && status && (
        <FieldGroup title='执行概览'>
          <Card className='af-test-result'>
            <div className='af-test-metrics'>
              <Card className='af-test-metric'>
                <span>循环步数</span>
                <strong>{current.stepsCount}</strong>
              </Card>
              <Card className='af-test-metric'>
                <span>工具调用</span>
                <strong>{current.toolCallsCount}</strong>
              </Card>
              <Card className='af-test-metric'>
                <span>总耗时</span>
                <strong>{current.durationMs != null ? `${current.durationMs} ms` : '—'}</strong>
              </Card>
              <Card className='af-test-metric'>
                <span>Tokens (入/出)</span>
                <strong>
                  {current.promptTokens} / {current.completionTokens}
                </strong>
              </Card>
            </div>
            {current.errorMessage && <div className='af-field-error'>错误信息：{current.errorMessage}</div>}
          </Card>
        </FieldGroup>
      )}

      {knowledge && <KnowledgeTraceDetails trace={knowledge} />}

      <FieldGroup
        title={
          <span className='inline-flex items-center gap-2'>
            <span>消息与工具轨迹</span>
            <Badge variant='secondary' className='af-badge'>
              {detail?.messages.length ?? 0} 条
            </Badge>
          </span>
        }
      >
        {loading ? (
          <div className='af-muted'>正在加载执行轨迹…</div>
        ) : error ? null : !detail || detail.messages.length === 0 ? (
          <div className='af-muted'>暂无关联消息记录。</div>
        ) : (
          <div className='af-timeline'>
            {detail.messages.map((msg) => (
              <div key={msg.id} className='af-timeline-item'>
                <span className='af-timeline-node' data-role={msg.role} aria-hidden='true'>
                  {msg.role === 'USER' ? (
                    <User className='size-2.5' />
                  ) : msg.role === 'ASSISTANT' ? (
                    <Bot className='size-2.5' />
                  ) : (
                    <Wrench className='size-2.5' />
                  )}
                </span>
                <Card className='af-binding-card'>
                  <div className='af-pg-role-head'>
                    <strong className='text-xs font-semibold text-foreground'>
                      {msg.role === 'USER'
                        ? '用户输入'
                        : msg.role === 'ASSISTANT'
                          ? '模型输出'
                          : `工具返回 · ${isKnowledgeTool(msg.toolName) ? '知识库检索' : skillLabel(msg.toolName) ?? msg.toolName ?? ''}`}
                    </strong>
                    <span className='af-mono'>#{msg.id}</span>
                  </div>
                  {msg.reasoningContent && (
                    <Collapsible className='af-pg-reasoning'>
                      <CollapsibleTrigger>
                        <span className='inline-flex items-center gap-1.5'>
                          <Sparkles className='size-3.5 text-(--brand)' aria-hidden='true' />
                          思考过程
                        </span>
                      </CollapsibleTrigger>
                      <CollapsibleContent>
                        <pre className='af-pg-code'>{msg.reasoningContent}</pre>
                      </CollapsibleContent>
                    </Collapsible>
                  )}
                  {msg.toolCalls && msg.toolCalls.length > 0 && (
                    <div className='grid gap-1.5'>
                      {msg.toolCalls.map((tc) =>
                        skillLabel(tc.name) ? (
                          <div key={tc.id} className='af-muted text-xs'>{skillLabel(tc.name)} · 参数已隐藏</div>
                        ) : isKnowledgeTool(tc.name) ? (
                          <div key={tc.id} className='af-muted text-xs'>
                            调用知识库检索 · 查询内容已隐藏
                          </div>
                        ) : (
                          <Collapsible key={tc.id} className='af-pg-tool-card'>
                            <CollapsibleTrigger>
                              <span className='af-mono text-foreground'>调用工具: {tc.name}</span>
                              <span className='text-[0.7rem] text-muted-foreground'>查看入参</span>
                            </CollapsibleTrigger>
                            <CollapsibleContent>
                              <pre className='af-pg-code'>{tc.argumentsJson}</pre>
                            </CollapsibleContent>
                          </Collapsible>
                        ),
                      )}
                    </div>
                  )}
                  {msg.content && (
                    <div className='af-pg-content'>
                      {msg.role === 'TOOL' && isKnowledgeTool(msg.toolName) ? '检索摘要见上方「知识库检索」' : msg.content}
                    </div>
                  )}
                  {msg.role === 'TOOL' && msg.isToolError && (
                    <Badge variant='secondary' className='af-badge af-badge-danger'>
                      工具报错
                    </Badge>
                  )}
                </Card>
              </div>
            ))}
          </div>
        )}
      </FieldGroup>
    </DialogFrame>
  )
}
