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
  durationMs: number
  toolCallsCount: number
  contextCompacted: boolean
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
}

export function isKnowledgeTool(name: string | null) {
  return name === 'knowledge_search' || name === '知识库检索'
}

export function toolLabel(name: string, bindings: AgentMcpBindingView[]) {
  if (isKnowledgeTool(name)) return '知识库检索'
  const match = /^mcp_(\d+)__(.+)$/.exec(name)
  if (!match) return name
  const server = bindings.find((binding) => String(binding.mcpServerId) === match[1])
  return `${server?.mcpServerName || `MCP #${match[1]}`} / ${match[2]}`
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
