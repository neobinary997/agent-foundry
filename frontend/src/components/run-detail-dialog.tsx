import { useEffect, useState } from 'react'
import { DialogFrame, FieldGroup } from './saas-ui/form-dialog'
import { getRunDetail, type AgentRunDetailView } from '../api/runs'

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

export function RunDetailDialog({
  runId,
  onClose,
}: {
  runId: number
  onClose: () => void
}) {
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
  const status = current ? runStatusMeta(current.status) : null

  return (
    <DialogFrame size='large'
      open
      title={`运行详情 · #${runId}`}
      description={
        <span>
          {current ? <>{current.agentName ?? `Agent #${current.agentId}`} · <span className='af-mono'>{current.sessionKey ?? `#${current.sessionId}`}</span></> : '运行记录详情'}
        </span>
      }
      saving={false}
      saveDisabled
      labels={{ cancel: '关闭', save: '', saving: '' }}
      error={error}
      onClose={onClose}
      onSave={onClose}
    >
      <button type='button' disabled={loading} onClick={() => setRevision((v) => v + 1)}>刷新运行详情</button>
      {current && status && <FieldGroup title='执行概览'>
        <div className='af-test-result'>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', flexWrap: 'wrap' }}>
            <span className={status.cls}>
              <span className='af-dot' aria-hidden='true' />{status.text}
            </span>
            {current.modelDisplayName && (
              <span className='af-badge'>{current.modelDisplayName}</span>
            )}
            {current.sourceType && (
              <span className='af-badge'>{current.sourceType}</span>
            )}
          </div>
          <div className='af-test-metrics'>
            <div className='af-test-metric'><span>循环步数</span><strong>{current.stepsCount}</strong></div>
            <div className='af-test-metric'><span>工具调用</span><strong>{current.toolCallsCount}</strong></div>
            <div className='af-test-metric'><span>耗时</span><strong>{current.durationMs != null ? `${current.durationMs} ms` : '—'}</strong></div>
            <div className='af-test-metric'><span>Tokens (入/出)</span><strong>{current.promptTokens} / {current.completionTokens}</strong></div>
          </div>
          {current.errorMessage && (
            <div className='af-field-error'>错误信息：{current.errorMessage}</div>
          )}
        </div>
      </FieldGroup>}

      <FieldGroup title={<>消息与工具轨迹 <span className='af-badge'>{detail?.messages.length ?? 0} 条</span></>}>
        {loading ? (
          <div className='af-muted'>正在加载执行轨迹...</div>
        ) : error ? null : !detail || detail.messages.length === 0 ? (
          <div className='af-muted'>暂无关联消息记录。</div>
        ) : (
          <div style={{ display: 'grid', gap: '0.625rem' }}>
            {detail.messages.map((msg) => (
              <div key={msg.id} className='af-binding-card'>
                <div className='af-pg-role-head'>
                  <strong>
                    {msg.role === 'USER' ? '用户输入' : msg.role === 'ASSISTANT' ? '模型输出' : `工具返回 · ${msg.toolName ?? ''}`}
                  </strong>
                  <span className='af-mono'>#{msg.id}</span>
                </div>
                {msg.reasoningContent && (
                  <details className='af-pg-reasoning'>
                    <summary>思考过程</summary>
                    <pre className='af-pg-code'>{msg.reasoningContent}</pre>
                  </details>
                )}
                {msg.toolCalls && msg.toolCalls.length > 0 && (
                  <div style={{ display: 'grid', gap: '0.375rem' }}>
                    {msg.toolCalls.map((tc) => (
                      <details key={tc.id} className='af-pg-tool-card'>
                        <summary>
                          <span className='af-mono'>调用工具: {tc.name}</span>
                        </summary>
                        <pre className='af-pg-code'>{tc.argumentsJson}</pre>
                      </details>
                    ))}
                  </div>
                )}
                {msg.content && (
                  <div className='af-pg-content'>{msg.content}</div>
                )}
                {msg.role === 'TOOL' && msg.isToolError && (
                  <span className='af-badge af-badge-danger'>工具报错</span>
                )}
              </div>
            ))}
          </div>
        )}
      </FieldGroup>
    </DialogFrame>
  )
}
