import { Fragment, lazy, memo, Suspense, useDeferredValue } from 'react'
import { Bot, ChevronRight, Loader2, Wrench } from 'lucide-react'
import type { AgentMcpBindingView } from '../api/agents'
import { toolLabel, type ReplyStep, type ReplyTool } from '../utils/playground-messages'

const Markdown = lazy(() => import('./playground-markdown'))

const toolStatuses = {
  running: ['调用中', 'warning'],
  success: ['完成', 'success'],
  error: ['失败', 'danger'],
  incomplete: ['未完成', 'warning'],
}

function ToolCall({ tool, bindings, streaming }: {
  tool: ReplyTool
  bindings: AgentMcpBindingView[]
  streaming: boolean
}) {
  const status = tool.status === 'running' && !streaming ? 'incomplete' : tool.status
  const [label, color] = toolStatuses[status]
  const result = tool.result ?? tool.preview
  return (
    <details className='af-pg-call'>
      <summary>
        {status === 'running'
          ? <Loader2 size={14} className='su-spin' aria-hidden='true' />
          : <Wrench size={14} aria-hidden='true' />}
        <span className='af-pg-call-name'>{toolLabel(tool.displayName, bindings)}</span>
        {tool.durationMs != null && <span className='af-field-hint'>{tool.durationMs} ms</span>}
        <span className={`af-badge af-badge-${color}`}>{label}</span>
        <ChevronRight className='af-pg-chevron' size={14} aria-hidden='true' />
      </summary>
      <div className='af-field-hint'>入参</div>
      <pre className='af-pg-code'>{tool.argumentsJson}</pre>
      {result != null && (
        <>
          <div className='af-field-hint'>{tool.result != null ? '返回结果' : '结果预览'}</div>
          <pre className='af-pg-code'>{result}</pre>
        </>
      )}
    </details>
  )
}

export function UserMessage({ text }: { text: string }) {
  return <div className='af-pg-bubble af-pg-bubble-user' aria-label='你'>
    <div className='af-pg-content'>{text}</div>
  </div>
}

export const PlaygroundReply = memo(function PlaygroundReply({
  agentName, bindings, runId, steps, streaming = false, error,
}: {
  agentName: string
  bindings: AgentMcpBindingView[]
  runId: number | null
  steps: ReplyStep[]
  streaming?: boolean
  error?: string | null
}) {
  const rendered = useDeferredValue(steps)
  const thinking = rendered.some((step) => step.reasoning)
  const last = rendered.at(-1)
  const showThinking = streaming && !last?.text && !last?.tools.length
  return (
    <article className='af-pg-bubble af-pg-bubble-assistant'>
      <header className='af-pg-role-head'>
        <span className='af-pg-bot'><Bot size={16} aria-hidden='true' /></span>
        <strong>{agentName}</strong>
        {runId != null && <span className='af-mono'>Run #{runId}</span>}
      </header>
      {thinking && (
        <details className='af-pg-thought' open={showThinking}>
          <summary>
            <ChevronRight className='af-pg-chevron' size={14} aria-hidden='true' />
            {showThinking ? '思考中…' : '思考过程'}
          </summary>
          {rendered.map((step, index) => step.reasoning && (
            <div key={index}>
              {rendered.length > 1 && <strong>第 {index + 1} 步</strong>}
              <div>{step.reasoning}</div>
            </div>
          ))}
        </details>
      )}
      {rendered.map((step, index) => (
        <Fragment key={index}>
          {step.text && (
            <Suspense fallback={<div className='af-pg-content'>{step.text}</div>}>
              <Markdown text={step.text} />
            </Suspense>
          )}
          {step.tools.length > 0 && (
            <div className='af-pg-calls'>
              {step.tools.map((tool, i) => (
                <ToolCall key={`${tool.toolCallId}-${i}`} tool={tool} bindings={bindings} streaming={streaming} />
              ))}
            </div>
          )}
        </Fragment>
      ))}
      {streaming && !last?.reasoning && !last?.text && !last?.tools.length && (
        <span className='af-muted' role='status'>正在等待模型响应…</span>
      )}
      {error && error !== last?.text && <div className='af-field-error' role='status'>{error}</div>}
    </article>
  )
})
