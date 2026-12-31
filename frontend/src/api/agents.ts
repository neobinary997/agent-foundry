import { apiRequest, buildQuery } from './client'
import type { LlmProtocol } from './providers'
import type { PageResult } from './runs'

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
  skillIds: number[]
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
  skillIds: number[]
  knowledgeMode: KnowledgeMode
  name: string
  description: string | null
  runtimeType: string
  runtimeConfigJson: string | null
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

export type AgentOption = Pick<AgentView, 'id' | 'name' | 'enabled' | 'modelAvailable' | 'description' | 'modelCode' | 'modelDisplayName' | 'maxSteps' | 'historyWindowSize'> & {
  knowledgeCount: number
  mcpCount: number
}

export function listAgentOptions(signal: AbortSignal) {
  return apiRequest<AgentOption[]>('/api/admin/agents?summary=true', { signal })
}

export type AgentListFilter = {
  keyword?: string
  enabled?: string
}

export function getAgentBindings(id: number, signal: AbortSignal) {
  return apiRequest<AgentMcpBindingView[]>(`/api/admin/agents/${id}?bindingsOnly=true`, { signal })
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

export function getAgentBindingCount(id: number, signal: AbortSignal) {
  return apiRequest<number>(`/api/admin/agents/${id}/binding-count`, { signal })
}

export function deleteAgent(id: number): Promise<void> {
  return apiRequest<void>(`/api/admin/agents/${id}`, {
    method: 'DELETE',
  })
}

export function listAgentPage(
  filter: AgentListFilter & { page: number; pageSize: number },
  signal?: AbortSignal,
): Promise<PageResult<AgentView>> {
  const qs = buildQuery({
    keyword: filter.keyword,
    enabled: filter.enabled === 'true' ? true : filter.enabled === 'false' ? false : undefined,
    page: filter.page,
    pageSize: filter.pageSize,
  })
  return apiRequest<PageResult<AgentView>>(`/api/admin/agents${qs}`, { signal })
}
