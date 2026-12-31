import type { AgentMcpBindingView } from '../api/agents'
import type { ChatMessageView } from '../api/runs'

export type ReplyTool = {
  toolCallId: string
  displayName: string
  argumentsJson: string
  status: 'running' | 'success' | 'error' | 'incomplete'
  durationMs?: number
  preview?: string
  result?: string
}

export type ReplyStepMetrics = {
  finishReason?: string | null
  promptTokens: number
  completionTokens: number
  cachedPromptTokens?: number
  durationMs: number
  toolCallsCount: number
  contextCompacted: boolean
}

export function formatCacheHitRate(promptTokens: number, cachedPromptTokens?: number): string | null {
  if (!cachedPromptTokens || cachedPromptTokens <= 0 || promptTokens <= 0) return null
  const pct = Math.min(100, Math.round((cachedPromptTokens / promptTokens) * 100))
  return `${pct}%`
}

export type ReplyStep = {
  step?: number
  reasoning: string
  text: string
  tools: ReplyTool[]
  metrics?: ReplyStepMetrics
}

export function isLengthTruncatedReason(reason?: string | null) {
  if (!reason) return false
  const normalized = reason.toLowerCase()
  return normalized === 'length' || normalized === 'max_tokens'
}

export type ConversationTurn = {
  id: number
  runId: number | null
  prompt?: string
  steps: ReplyStep[]
  error?: string | null
}

export function isKnowledgeTool(name: string | null) {
  return name === 'knowledge_search' || name === '知识库检索'
}

export function skillLabel(name: string | null) {
  if (name === 'load_skill' || name === '加载技能') return '加载技能'
  if (name === 'read_skill_resource' || name === '读取技能资源') return '读取技能资源'
  return null
}

export function toolLabel(name: string, bindings: AgentMcpBindingView[]) {
  if (isKnowledgeTool(name)) return '知识库检索'
  const skill = skillLabel(name)
  if (skill) return skill
  const match = /^mcp_(\d+)__(.+)$/.exec(name)
  if (!match) return name
  const server = bindings.find((binding) => String(binding.mcpServerId) === match[1])
  return `${server?.mcpServerName || `MCP #${match[1]}`} / ${match[2]}`
}

export function attachRunTelemetry(
  turns: ConversationTurn[],
  telemetryByRun: Record<number, ReplyStep[]>,
): ConversationTurn[] {
  return turns.map((turn) => {
    if (turn.runId == null) return turn
    const liveSteps = telemetryByRun[turn.runId]
    if (!liveSteps || liveSteps.length === 0) return turn
    return {
      ...turn,
      steps: turn.steps.map((step, index) => {
        const live = liveSteps[index]
        if (!live) return step
        const durationByCallId = new Map<string, number>()
        for (const tool of live.tools) {
          if (tool.durationMs != null && !durationByCallId.has(tool.toolCallId)) {
            durationByCallId.set(tool.toolCallId, tool.durationMs)
          }
        }
        return {
          ...step,
          step: live.step ?? step.step ?? index + 1,
          metrics: step.metrics ?? live.metrics,
          tools: step.tools.map((tool) =>
            tool.durationMs == null && durationByCallId.has(tool.toolCallId)
              ? { ...tool, durationMs: durationByCallId.get(tool.toolCallId) }
              : tool,
          ),
        }
      }),
    }
  })
}

export function groupMessages(messages: ChatMessageView[]): ConversationTurn[] {
  const turns: ConversationTurn[] = []
  for (const message of messages) {
    let turn = turns.at(-1)
    if (message.role === 'TOOL') {
      // Call IDs may repeat in later runs or even in a later step.
      if (!turn || turn.runId !== message.runId) continue
      const tool = turn.steps.at(-1)?.tools.find((item) =>
        item.toolCallId === message.toolCallId && item.status === 'incomplete',
      )
      if (tool) {
        tool.status = message.isToolError ? 'error' : 'success'
        tool.result = message.content ?? ''
      }
      continue
    }
    if (!turn || message.role === 'USER' || turn.runId !== message.runId) {
      turn = { id: message.id, runId: message.runId, steps: [] }
      turns.push(turn)
    }
    if (message.role === 'USER') {
      turn.prompt = message.content ?? ''
    } else {
      turn.steps.push({
        reasoning: message.reasoningContent ?? '',
        text: message.content ?? '',
        tools: message.toolCalls.map((call) => ({
          toolCallId: call.id,
          displayName: call.name,
          argumentsJson: call.argumentsJson,
          status: 'incomplete',
        })),
      })
    }
  }
  return turns
}

export type HistoryPage = {
  items: ChatMessageView[]
  hasMore: boolean
  reset: boolean
}

export type History = {
  rows: ChatMessageView[]
  turns: ConversationTurn[]
  hasOlder: boolean
  pending: ConversationTurn[]
}

export const EMPTY_HISTORY: History = { rows: [], turns: [], hasOlder: false, pending: [] }

// A cursor can fall inside an assistant/tool group. Rebuild only that tail and the new rows.
export function mergeHistory(previous: History, page: HistoryPage, direction: 'older' | 'newer' | 'initial'): History {
  const fresh = page.reset || direction === 'initial'
  const pendingAtReset = page.reset
    ? previous.pending.filter(live => page.items.some(row => row.runId === live.runId))
    : previous.pending
  const base = fresh ? { ...EMPTY_HISTORY, pending: pendingAtReset } : previous
  const older = direction === 'older' && !fresh
  const incoming = page.items.filter(row => older
    ? row.id < (base.rows[0]?.id ?? Infinity)
    : row.id > (base.rows.at(-1)?.id ?? 0))
  const rows = older ? [...incoming, ...base.rows] : [...base.rows, ...incoming]
  const hasOlder = fresh || older ? page.hasMore : base.hasOlder
  if (!incoming.length) return { ...base, hasOlder }
  if (older) return { ...base, rows, hasOlder, turns: [...groupMessages(incoming), ...base.turns] }

  const tail = base.turns.at(-1)
  const continues = tail && incoming[0].role !== 'USER' && incoming[0].runId === tail.runId
  const start = continues ? base.rows.findIndex(row => row.id === tail.id) : base.rows.length
  const updated = groupMessages(rows.slice(start))
  const pending = [...base.pending]
  const turns = updated.map(turn => {
    const index = pending.findIndex(live => live.runId === turn.runId)
    const live = pending[index]
    if (!live) return turn
    const saved = turn.steps.at(-1)
    const last = live.steps.at(-1)
    // Keep a completed reply if a delayed response contains only its user message or a partial step.
    if (!live.error && last?.text && (saved?.text !== last.text || turn.steps.length < live.steps.length)) {
      return turn
    }
    pending.splice(index, 1)
    const [enriched] = attachRunTelemetry([turn], { [live.runId!]: live.steps })
    return { ...enriched, error: live.error }
  })
  return {
    rows,
    hasOlder,
    turns: [...(continues ? base.turns.slice(0, -1) : base.turns), ...turns],
    pending,
  }
}

export function appendLiveTurn(history: History, turn: ConversationTurn & { runId: number }): History {
  return { ...history, pending: [...history.pending, turn] }
}

export function visibleTurns(history: History): ConversationTurn[] {
  if (!history.pending.length) return history.turns
  const turns = [...history.turns]
  for (const live of history.pending) {
    const index = turns.findIndex(saved => saved.runId === live.runId)
    if (index === -1) turns.push(live)
    else turns[index] = { ...live, id: turns[index].id }
  }
  return turns
}
