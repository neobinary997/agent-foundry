import { Fragment, lazy, memo, Suspense, useDeferredValue } from 'react'
import { Bot, ChevronRight, Wrench } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import { Spinner } from '@/components/ui/spinner'
import type { AgentMcpBindingView } from '../api/agents'
import { isKnowledgeTool, toolLabel, type ReplyStep, type ReplyTool } from '../utils/playground-messages'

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
    <Collapsible className='af-pg-call'>
      <CollapsibleTrigger>
        {status === 'running'
          ? <Spinner className='size-3.5' aria-hidden='true' />
          : <Wrench size={14} aria-hidden='true' />}
        <span className='af-pg-call-name'>{toolLabel(tool.displayName, bindings)}</span>
        {tool.durationMs != null && <span className='af-field-hint'>{tool.durationMs} ms</span>}
        <Badge variant='secondary' className={`af-badge af-badge-${color}`}>{label}</Badge>
        <ChevronRight className='af-pg-chevron' size={14} aria-hidden='true' />
      </CollapsibleTrigger>
      <CollapsibleContent>{isKnowledgeTool(tool.displayName) ? (
        <div className='af-field-hint'>已隐藏查询内容和分片正文。可在运行详情查看检索摘要。</div>
      ) : <>
        <div className='af-field-hint'>入参</div>
        <pre className='af-pg-code'>{tool.argumentsJson}</pre>
        {result != null && (
          <>
            <div className='af-field-hint'>{tool.result != null ? '返回结果' : '结果预览'}</div>
            <pre className='af-pg-code'>{result}</pre>
          </>
        )}
      </>}</CollapsibleContent>
    </Collapsible>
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
        <Collapsible className='af-pg-thought' key={String(showThinking)} defaultOpen={showThinking}>
          <CollapsibleTrigger>
            <ChevronRight className='af-pg-chevron' size={14} aria-hidden='true' />
            {showThinking ? '思考中…' : '思考过程'}
          </CollapsibleTrigger>
          <CollapsibleContent>
            {rendered.map((step, index) => step.reasoning && (
              <div key={index}>
                {rendered.length > 1 && <strong>第 {index + 1} 步</strong>}
                <div>{step.reasoning}</div>
              </div>
            ))}
          </CollapsibleContent>
        </Collapsible>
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
