import { apiRequest, buildQuery } from './client'
import type { LlmProtocol } from './providers'

export type ModelView = {
  id: number
  providerId: number
  providerName: string | null
  providerProtocol: LlmProtocol | null
  providerEnabled: boolean
  modelCode: string
  displayName: string
  contextWindow: number
  maxOutputTokens: number | null
  supportTools: boolean
  supportReasoning: boolean
  enabled: boolean
  createdAt: string
  updatedAt: string
}

export type SaveModelPayload = {
  providerId: number
  modelCode: string
  displayName: string
  contextWindow: number
  maxOutputTokens: number | null
  supportTools: boolean
  supportReasoning: boolean
  enabled: boolean
}

export type ModelListFilter = {
  providerId?: string
  keyword?: string
  enabled?: string
}

export function listModels(
  filter: ModelListFilter,
  signal?: AbortSignal,
): Promise<ModelView[]> {
  const qs = buildQuery({
    providerId: filter.providerId,
    keyword: filter.keyword,
    enabled: filter.enabled === 'true' ? true : filter.enabled === 'false' ? false : undefined,
  })
  return apiRequest<ModelView[]>(`/api/admin/models${qs}`, { signal })
}

export function createModel(payload: SaveModelPayload): Promise<ModelView> {
  return apiRequest<ModelView>('/api/admin/models', {
    method: 'POST',
    body: payload,
  })
}

export function updateModel(id: number, payload: SaveModelPayload): Promise<ModelView> {
  return apiRequest<ModelView>(`/api/admin/models/${id}`, {
    method: 'PUT',
    body: payload,
  })
}

export function toggleModelEnabled(id: number, enabled: boolean): Promise<ModelView> {
  return apiRequest<ModelView>(`/api/admin/models/${id}/enabled`, {
    method: 'PATCH',
    body: { enabled },
  })
}

export function deleteModel(id: number): Promise<void> {
  return apiRequest<void>(`/api/admin/models/${id}`, {
    method: 'DELETE',
  })
}
