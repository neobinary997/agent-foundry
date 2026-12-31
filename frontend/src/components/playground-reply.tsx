import { Fragment, lazy, memo, Suspense, useDeferredValue, useState } from 'react'
import { Bot, Check, ChevronRight, Copy, Sparkles, Wrench } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import { Spinner } from '@/components/ui/spinner'
import type { AgentMcpBindingView } from '../api/agents'
import {
  formatCacheHitRate,
  isKnowledgeTool,
  skillLabel,
  isLengthTruncatedReason,
  toolLabel,
  type ReplyStep,
  type ReplyTool,
} from '../utils/playground-messages'

const Markdown = lazy(() => import('./playground-markdown'))

const toolStatuses = {
  running: ['调用中', 'warning'],
  success: ['完成', 'success'],
  error: ['失败', 'danger'],
  incomplete: ['未完成', 'warning'],
}

function ToolCall({
  tool,
  bindings,
  streaming,
}: {
  tool: ReplyTool
  bindings: AgentMcpBindingView[]
  streaming: boolean
}) {
  const status = tool.status === 'running' && !streaming ? 'incomplete' : tool.status
  const [label, color] = toolStatuses[status]
  const result = tool.result ?? tool.preview
  const skill = skillLabel(tool.displayName)
  return (
    <Collapsible className='af-pg-call'>
      <CollapsibleTrigger>
        {status === 'running' ? (
          <Spinner className='size-3.5 text-(--warning)' aria-hidden='true' />
        ) : (
          <Wrench size={14} className='text-muted-foreground' aria-hidden='true' />
        )}
        <span className='af-pg-call-name'>{skill && status === 'success' && result ? result : toolLabel(tool.displayName, bindings)}</span>
        {tool.durationMs != null && <span className='af-mono af-field-hint'>{tool.durationMs} ms</span>}
        <Badge variant='secondary' className={`af-badge af-badge-${color}`}>
          {label}
        </Badge>
        <ChevronRight className='af-pg-chevron text-muted-foreground' size={14} aria-hidden='true' />
      </CollapsibleTrigger>
      <CollapsibleContent>
        {skill ? (
          <div className='af-field-hint'>{status === 'error' ? result : '仅保留加载摘要，技能指令与资源正文不会进入工具记录。'}</div>
        ) : isKnowledgeTool(tool.displayName) ? (
          <div className='af-field-hint'>已隐藏查询内容和分片正文。可在运行详情查看检索摘要。</div>
        ) : (
          <div className='grid gap-2'>
            <div>
              <div className='af-field-hint'>入参</div>
              <pre className='af-pg-code'>{tool.argumentsJson}</pre>
            </div>
            {result != null && (
              <div>
                <div className='af-field-hint'>{tool.result != null ? '返回结果' : '结果预览'}</div>
                <pre className='af-pg-code'>{result}</pre>
              </div>
            )}
          </div>
        )}
      </CollapsibleContent>
    </Collapsible>
  )
}

export function UserMessage({ text }: { text: string }) {
  return (
    <div className='af-pg-bubble af-pg-bubble-user' aria-label='你'>
      <div className='af-pg-content'>{text}</div>
    </div>
  )
}

export const PlaygroundReply = memo(function PlaygroundReply({
  agentName,
  bindings,
  runId,
  steps,
  streaming = false,
  error,
  onInspectRun,
}: {
  agentName: string
  bindings: AgentMcpBindingView[]
  runId: number | null
  steps: ReplyStep[]
  streaming?: boolean
  error?: string | null
  onInspectRun?: (runId: number) => void
}) {
  const rendered = useDeferredValue(steps)
  const thinking = rendered.some((step) => step.reasoning)
  const contextCompacted = rendered.some((step) => step.metrics?.contextCompacted)
  const last = rendered.at(-1)
  const truncatedByLength = isLengthTruncatedReason(last?.metrics?.finishReason)
  const isThinkingNow = streaming && Boolean(last?.reasoning) && !last?.text && !last?.tools.length
  const autoOpenThought = streaming && rendered.every((step) => !step.text && !step.tools.length)
  const [thoughtOpenOverride, setThoughtOpenOverride] = useState<boolean | null>(null)
  const thoughtOpen = thoughtOpenOverride ?? autoOpenThought
  const [copied, setCopied] = useState(false)

  const copyableText = rendered
    .map((s) => s.text)
    .filter(Boolean)
    .join('\n\n')

  function handleCopyReply() {
    if (!copyableText) return
    navigator.clipboard
      ?.writeText(copyableText)
      .then(() => {
        setCopied(true)
        window.setTimeout(() => setCopied(false), 1800)
      })
      .catch(() => {})
  }

  return (
    <article className='group af-pg-bubble af-pg-bubble-assistant'>
      <header className='af-pg-role-head'>
        <span className='af-pg-bot'>
          <Bot size={14} aria-hidden='true' />
        </span>
        <strong>{agentName}</strong>
        {runId != null &&
          (onInspectRun ? (
            <button
              type='button'
              onClick={() => onInspectRun(runId)}
              className='af-mono rounded px-1.5 py-0.5 text-[0.72rem] text-muted-foreground transition-colors hover:bg-accent hover:text-foreground'
              title='查看本次运行轨迹'
            >
              Run #{runId}
            </button>
          ) : (
            <span className='af-mono'>Run #{runId}</span>
          ))}
        {contextCompacted && (
          <Badge
            variant='secondary'
            className='af-badge af-badge-warning'
            title='本次运行接近模型上下文窗口上限，已自动折叠较早工具输出或裁剪历史轮次'
          >
            已压缩上下文
          </Badge>
        )}
        {truncatedByLength && (
          <Badge
            variant='secondary'
            className='af-badge af-badge-warning'
            title='本次回答触达模型单次最大输出长度限制，内容可能不完整'
          >
            已达输出上限
          </Badge>
        )}
        {!streaming && copyableText && (
          <Button
            variant='ghost'
            size='icon-xs'
            type='button'
            aria-label='复制回答'
            onClick={handleCopyReply}
            className='ml-auto text-muted-foreground opacity-0 transition-opacity group-hover:opacity-100 focus-visible:opacity-100'
          >
            {copied ? <Check className='size-3.5 text-(--success)' aria-hidden='true' /> : <Copy className='size-3.5' aria-hidden='true' />}
          </Button>
        )}
      </header>
      {thinking && (
        <Collapsible className='af-pg-thought' open={thoughtOpen} onOpenChange={setThoughtOpenOverride}>
          <CollapsibleTrigger>
            <ChevronRight className='af-pg-chevron' size={14} aria-hidden='true' />
            <Sparkles size={13} className={isThinkingNow ? 'text-(--brand)' : ''} aria-hidden='true' />
            <span>{isThinkingNow ? '思考中…' : '查看思考过程'}</span>
          </CollapsibleTrigger>
          <CollapsibleContent>
            {rendered.map(
              (step, index) =>
                step.reasoning && (
                  <div key={index}>
                    {rendered.length > 1 && <strong className='text-xs text-foreground'>第 {index + 1} 步</strong>}
                    <div>{step.reasoning}</div>
                  </div>
                ),
            )}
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
          {step.metrics && (
            <div className='af-mono flex flex-wrap items-center gap-2 text-[0.7rem] text-muted-foreground'>
              <span>第 {step.step ?? index + 1} 步</span>
              <span>{step.metrics.durationMs} ms</span>
              {(step.metrics.promptTokens > 0 || step.metrics.completionTokens > 0) && (
                <span>
                  Tokens {step.metrics.promptTokens}/{step.metrics.completionTokens}
                </span>
              )}
              {(() => {
                const hitRate = formatCacheHitRate(step.metrics.promptTokens, step.metrics.cachedPromptTokens)
                return hitRate ? (
                  <span
                    className='text-(--success)'
                    title={`Prompt Cache 命中 ${step.metrics.cachedPromptTokens} / ${step.metrics.promptTokens} tokens`}
                  >
                    缓存命中 {hitRate}
                  </span>
                ) : null
              })()}
              {step.metrics.contextCompacted && <span className='text-(--warning)'>上下文已折叠</span>}
            </div>
          )}
        </Fragment>
      ))}
      {streaming && !last?.reasoning && !last?.text && !last?.tools.length && (
        <div className='flex items-center gap-2 text-xs text-muted-foreground' role='status'>
          <Spinner className='size-3.5' aria-hidden='true' />
          <span>正在等待模型响应…</span>
        </div>
      )}
      {error && error !== last?.text && (
        <div className='af-field-error' role='status'>
          {error}
        </div>
      )}
    </article>
  )
})
