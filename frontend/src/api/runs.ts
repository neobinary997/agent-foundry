import { apiRequest, buildQuery } from './client'
import type { KnowledgeMode } from './agents'

export type ToolCallView = {
  id: string
  name: string
  argumentsJson: string
}

export type ChatMessageView = {
  id: number
  sessionId: number
  runId: number | null
  role: 'USER' | 'ASSISTANT' | 'TOOL' | string
  senderName: string | null
  content: string | null
  reasoningContent: string | null
  toolCalls: ToolCallView[]
  toolCallId: string | null
  toolName: string | null
  isToolError: boolean
  createdAt: string
}

export type AgentRunStatus =
  | 'QUEUED'
  | 'RUNNING'
  | 'COMPLETED'
  | 'MAX_STEPS_EXCEEDED'
  | 'TIMEOUT'
  | 'FAILED'

export type AgentRunView = {
  id: number
  sessionId: number
  sessionKey: string | null
  sourceType: string | null
  agentId: number
  agentName: string | null
  modelId: number | null
  modelCode: string | null
  modelDisplayName: string | null
  channelId: number | null
  triggerMsgId: number | null
  triggerPreview: string | null
  status: AgentRunStatus | string
  stepsCount: number
  toolCallsCount: number
  promptTokens: number
  completionTokens: number
  errorMessage: string | null
  startedAt: string | null
  finishedAt: string | null
  durationMs: number | null
  createdAt: string
}

type KnowledgeCall = {
  status: 'HIT' | 'EMPTY' | 'FAILED' | 'LIMIT'
  durationMs: number
  hits: { id?: number | null; knowledgeBaseId: number; documentId: number; chunkId: number; score: number }[]
}

export type KnowledgeTrace = {
  mode?: KnowledgeMode | null
  calls?: KnowledgeCall[] | null
  status: KnowledgeCall['status'] | 'NOT_CALLED'
  durationMs: number
  hits: KnowledgeCall['hits']
}

export type AgentRunDetailView = {
  run: AgentRunView
  knowledge?: KnowledgeTrace | null
  messages: ChatMessageView[]
}

export type PageResult<T> = {
  items: T[]
  total: number
  page: number
  pageSize: number
}

export type RunListFilter = {
  agentId?: string
  channelId?: string
  status?: string
  sourceType?: string
  page?: number
  pageSize?: number
}

export function listRuns(
  filter: RunListFilter,
  signal?: AbortSignal,
): Promise<PageResult<AgentRunView>> {
  const qs = buildQuery({
    agentId: filter.agentId,
    channelId: filter.channelId,
    status: filter.status,
    sourceType: filter.sourceType,
    page: filter.page ?? 1,
    pageSize: filter.pageSize ?? 20,
  })
  return apiRequest<PageResult<AgentRunView>>(`/api/admin/runs${qs}`, { signal })
}

export function getRunDetail(id: number, signal?: AbortSignal): Promise<AgentRunDetailView> {
  return apiRequest<AgentRunDetailView>(`/api/admin/runs/${id}`, { signal })
}
