import { apiRequest, buildQuery } from './client'

export type McpTransportType = 'STREAMABLE_HTTP' | 'SSE'

export type McpToolDescriptor = {
  name: string
  description: string | null
  inputSchema: Record<string, unknown>
  readOnlyHint?: boolean | null
}

export type McpServerView = {
  id: number
  name: string
  description: string | null
  transportType: McpTransportType
  endpointUrl: string
  hasAuthHeaders: boolean
  authHeaderKeys: string[]
  timeoutSeconds: number
  syncStatus: 'PENDING' | 'OK' | 'FAILED' | string
  lastSyncedAt: string | null
  lastError: string | null
  toolsCount: number
  cachedTools: McpToolDescriptor[]
  enabled: boolean
  createdAt: string
  updatedAt: string
}

export type SaveMcpServerPayload = {
  name: string
  description: string | null
  transportType: McpTransportType
  endpointUrl: string
  authHeaders?: Record<string, string> | null
  clearAuthHeaders?: boolean
  headerChanges?: Record<string, string | null>
  timeoutSeconds: number
  enabled: boolean
}

export type McpSyncResult = {
  success: boolean
  toolsCount: number
  tools: McpToolDescriptor[]
  durationMs: number
  syncedAt: string
  errorMessage: string | null
}

export type McpListFilter = {
  keyword?: string
  transportType?: string
  enabled?: string
}

export function listMcpServers(
  filter: McpListFilter,
  signal?: AbortSignal,
): Promise<McpServerView[]> {
  const qs = buildQuery({
    keyword: filter.keyword,
    transportType: filter.transportType,
    enabled: filter.enabled === 'true' ? true : filter.enabled === 'false' ? false : undefined,
  })
  return apiRequest<McpServerView[]>(`/api/admin/mcp-servers${qs}`, { signal })
}

export function createMcpServer(payload: SaveMcpServerPayload): Promise<McpServerView> {
  return apiRequest<McpServerView>('/api/admin/mcp-servers', {
    method: 'POST',
    body: payload,
  })
}

export function updateMcpServer(id: number, payload: SaveMcpServerPayload): Promise<McpServerView> {
  return apiRequest<McpServerView>(`/api/admin/mcp-servers/${id}`, {
    method: 'PUT',
    body: payload,
  })
}

export function toggleMcpServerEnabled(id: number, enabled: boolean): Promise<McpServerView> {
  return apiRequest<McpServerView>(`/api/admin/mcp-servers/${id}/enabled`, {
    method: 'PATCH',
    body: { enabled },
  })
}

export function syncMcpServerTools(id: number, signal?: AbortSignal, operationId?: string): Promise<McpSyncResult> {
  return apiRequest<McpSyncResult>(`/api/admin/mcp-servers/${id}/sync`, {
    method: 'POST',
    signal,
    headers: operationId ? { 'X-Operation-Id': operationId } : undefined,
  })
}

export function deleteMcpServer(id: number): Promise<void> {
  return apiRequest<void>(`/api/admin/mcp-servers/${id}`, {
    method: 'DELETE',
  })
}
