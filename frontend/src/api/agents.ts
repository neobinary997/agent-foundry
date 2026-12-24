import { apiRequest, buildQuery } from './client'
import type { LlmProtocol } from './providers'

export type AgentMcpBindingItem = {
  mcpServerId: number
  allowedTools: string[] | null
}

export type AgentMcpBindingView = {
  mcpServerId: number
  mcpServerName: string | null
  transportType: string | null
  syncStatus: string | null
  mcpServerEnabled: boolean
  allowedTools: string[] | null
}

export const knowledgeModeLabels = { AUTO: '自动检索', TOOL: '工具检索' } as const
export type KnowledgeMode = keyof typeof knowledgeModeLabels

type KnowledgeSettings = {
  knowledgeBaseIds: number[]
  knowledgeTopK: number
  knowledgeMinScore: number
  knowledgeMaxChars: number
}

export type AgentView = KnowledgeSettings & {
  knowledgeMode?: KnowledgeMode
  id: number
  name: string
  description: string | null
  runtimeType: string
  runtimeConfigJson: string | null
  modelId: number | null
  modelCode: string | null
  modelDisplayName: string | null
  providerId: number | null
  providerName: string | null
  providerProtocol: LlmProtocol | null
  modelAvailable: boolean
  systemPrompt: string
  temperature: number | null
  maxTokens: number | null
  maxSteps: number
  runTimeoutSeconds: number
  toolResultMaxChars: number
  historyWindowSize: number
  enabled: boolean
  mcpBindings: AgentMcpBindingView[]
  createdAt: string
  updatedAt: string
}

export type SaveAgentPayload = KnowledgeSettings & {
  knowledgeMode: KnowledgeMode
  name: string
  description: string | null
  runtimeType: string
  modelId: number
  systemPrompt: string
  temperature: number | null
  maxTokens: number | null
  maxSteps: number
  runTimeoutSeconds: number
  toolResultMaxChars: number
  historyWindowSize: number
  enabled: boolean
  mcpBindings?: AgentMcpBindingItem[]
}

export type AgentListFilter = {
  keyword?: string
  enabled?: string
}

export function listAgents(
  filter: AgentListFilter,
  signal?: AbortSignal,
): Promise<AgentView[]> {
  const qs = buildQuery({
    keyword: filter.keyword,
    enabled: filter.enabled === 'true' ? true : filter.enabled === 'false' ? false : undefined,
  })
  return apiRequest<AgentView[]>(`/api/admin/agents${qs}`, { signal })
}

export function createAgent(payload: SaveAgentPayload): Promise<AgentView> {
  return apiRequest<AgentView>('/api/admin/agents', {
    method: 'POST',
    body: payload,
  })
}

export function updateAgent(id: number, payload: SaveAgentPayload): Promise<AgentView> {
  return apiRequest<AgentView>(`/api/admin/agents/${id}`, {
    method: 'PUT',
    body: payload,
  })
}

export function toggleAgentEnabled(id: number, enabled: boolean): Promise<AgentView> {
  return apiRequest<AgentView>(`/api/admin/agents/${id}/enabled`, {
    method: 'PATCH',
    body: { enabled },
  })
}

export function deleteAgent(id: number): Promise<void> {
  return apiRequest<void>(`/api/admin/agents/${id}`, {
    method: 'DELETE',
  })
}
