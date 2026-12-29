import { attachRunTelemetry, groupMessages, type ReplyStep, type ReplyStepMetrics, type ReplyTool } from './playground-messages.ts'
import type { AgentRunDetailView } from '../api/runs'

export type StreamMetrics = {
  runId: number
  steps: number
  promptTokens: number
  completionTokens: number
  cachedPromptTokens?: number
}

export type PlaygroundStreamState = {
  streaming: boolean
  runId: number | null
  sessionKey?: string
  sessionId?: number
  started?: boolean
  queueMs?: number
  retrieving?: boolean
  confirming?: boolean
  checking?: boolean
  step: number
  steps: ReplyStep[]
  metrics: StreamMetrics | null
  contextCompacted: boolean
  error: string | null
}

export const INITIAL_STREAM_STATE: PlaygroundStreamState = {
  streaming: false,
  runId: null,
  step: 0,
  steps: [],
  metrics: null,
  contextCompacted: false,
  error: null,
}

export function confirmedOutcome({ run, messages }: AgentRunDetailView) {
  if (!['COMPLETED', 'FAILED', 'TIMEOUT', 'MAX_STEPS_EXCEEDED'].includes(run.status)) return null
  const completed = run.status === 'COMPLETED'
  // A disconnected stream may have delivered only a prefix. Use the persisted reply as the
  // reconciliation source and keep any step metrics received before the disconnect.
  const saved = completed ? groupMessages(messages).find(turn => turn.runId === run.id) : undefined
  return (prev: PlaygroundStreamState): PlaygroundStreamState => ({
    ...prev,
    streaming: false,
    checking: false,
    confirming: false,
    steps: saved ? attachRunTelemetry([saved], { [run.id]: prev.steps })[0].steps : completed ? [] : prev.steps,
    error: completed ? null : run.errorMessage || '运行已结束，请查看运行详情',
    metrics: completed ? {
      runId: run.id,
      steps: run.stepsCount,
      promptTokens: run.promptTokens,
      completionTokens: run.completionTokens,
    } : null,
  })
}

function updateLastStep(
  steps: ReplyStep[],
  update: (step: ReplyStep) => ReplyStep,
): ReplyStep[] {
  const last = steps.at(-1) ?? { text: '', reasoning: '', tools: [] }
  return [...steps.slice(0, -1), update(last)]
}

export function applyPlaygroundStreamEvent(
  prev: PlaygroundStreamState,
  eventName: string,
  parsed: Record<string, unknown>,
): PlaygroundStreamState {
  switch (eventName) {
    case 'session_info':
    case 'run_started': {
      const runId = Number(parsed.runId)
      if (!Number.isSafeInteger(runId) || runId <= 0) return prev
      return {
        ...prev,
        runId,
        sessionKey: typeof parsed.sessionKey === 'string' ? parsed.sessionKey : prev.sessionKey,
        sessionId: Number(parsed.sessionId) || prev.sessionId,
        started: eventName === 'run_started' || prev.started,
        queueMs: typeof parsed.queueMs === 'number' ? parsed.queueMs : prev.queueMs,
      }
    }
    case 'retrieval_started':
      return { ...prev, retrieving: true }
    case 'step_started': {
      const step = Number(parsed.step ?? 0)
      return {
        ...prev,
        step,
        retrieving: false,
        steps: [...prev.steps, { step: step > 0 ? step : prev.steps.length + 1, text: '', reasoning: '', tools: [] }],
      }
    }
    case 'step_finished': {
      const stepNum = Number(parsed.step ?? prev.step)
      const metrics: ReplyStepMetrics = {
        finishReason: typeof parsed.finishReason === 'string' ? parsed.finishReason : null,
        promptTokens: Number(parsed.promptTokens ?? 0),
        completionTokens: Number(parsed.completionTokens ?? 0),
        cachedPromptTokens: Number(parsed.cachedPromptTokens ?? 0),
        durationMs: Number(parsed.durationMs ?? 0),
        toolCallsCount: Number(parsed.toolCallsCount ?? 0),
        contextCompacted: Boolean(parsed.contextCompacted),
      }
      const matchIndex = prev.steps.findIndex((item) => item.step === stepNum)
      const steps =
        matchIndex >= 0
          ? prev.steps.map((item, idx) => (idx === matchIndex ? { ...item, metrics } : item))
          : updateLastStep(prev.steps, (current) => ({ ...current, metrics }))
      return {
        ...prev,
        steps,
        contextCompacted: prev.contextCompacted || metrics.contextCompacted,
      }
    }
    case 'reasoning_delta': {
      const delta = String(parsed.delta ?? '')
      if (!delta) return prev
      return {
        ...prev,
        steps: updateLastStep(prev.steps, (current) => ({
          ...current,
          reasoning: current.reasoning + delta,
        })),
      }
    }
    case 'text_delta': {
      const delta = String(parsed.delta ?? '')
      if (!delta) return prev
      return {
        ...prev,
        steps: updateLastStep(prev.steps, (current) => ({
          ...current,
          text: current.text + delta,
        })),
      }
    }
    case 'tool_call_started': {
      const item: ReplyTool = {
        toolCallId: String(parsed.toolCallId ?? ''),
        displayName: String(parsed.displayName ?? 'tool'),
        argumentsJson: String(parsed.argumentsJson ?? '{}'),
        status: 'running',
      }
      return {
        ...prev,
        steps: updateLastStep(prev.steps, (current) => ({
          ...current,
          tools: [...current.tools, item],
        })),
      }
    }
    case 'tool_call_finished': {
      const toolCallId = String(parsed.toolCallId ?? '')
      const isError = Boolean(parsed.isError)
      const durationMs = Number(parsed.durationMs ?? 0)
      const preview = String(parsed.preview ?? '')
      return {
        ...prev,
        steps: updateLastStep(prev.steps, (current) => ({
          ...current,
          tools: current.tools.map((tool) =>
            tool.toolCallId === toolCallId && tool.status === 'running'
              ? { ...tool, status: isError ? 'error' : 'success', durationMs, preview }
              : tool,
          ),
        })),
      }
    }
    case 'run_completed': {
      const metrics: StreamMetrics = {
        runId: Number(parsed.runId ?? prev.runId ?? 0),
        steps: Number(parsed.steps ?? 0),
        promptTokens: Number(parsed.promptTokens ?? 0),
        completionTokens: Number(parsed.completionTokens ?? 0),
        cachedPromptTokens: Number(parsed.cachedPromptTokens ?? 0),
      }
      const finalText = typeof parsed.finalText === 'string' ? parsed.finalText : undefined
      const steps = finalText
        ? updateLastStep(prev.steps, (current) => ({ ...current, text: finalText }))
        : prev.steps
      return {
        ...prev,
        streaming: false,
        steps,
        metrics,
      }
    }
    case 'run_failed': {
      const userMessage = String(parsed.userMessage ?? '执行失败')
      return {
        ...prev,
        runId: Number(parsed.runId) || prev.runId,
        streaming: false,
        error: userMessage,
      }
    }
    default:
      return prev
  }
}

type StreamEvent = { name: string; data: Record<string, unknown> }

// The first delta is visible immediately. Forward control events only after preceding deltas.
export function createStreamBatch(emit: (event: StreamEvent) => void) {
  let pending: StreamEvent | undefined
  let frame: number | undefined
  let timer: ReturnType<typeof setTimeout> | undefined
  let first = true
  function flush() {
    if (frame != null) cancelAnimationFrame(frame)
    clearTimeout(timer)
    frame = undefined
    timer = undefined
    const event = pending
    pending = undefined
    if (event) emit(event)
  }
  function push(event: StreamEvent) {
    const delta = event.name === 'text_delta' || event.name === 'reasoning_delta'
    if (!delta || first) {
      flush()
      emit(event)
      first = !delta
      return
    }
    if (pending?.name === event.name) {
      pending.data.delta = String(pending.data.delta ?? '') + String(event.data.delta ?? '')
      return
    }
    flush()
    pending = { name: event.name, data: { ...event.data } }
    frame = requestAnimationFrame(flush)
    timer = setTimeout(flush, 80)
  }
  return { push, flush }
}
