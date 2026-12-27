import { apiRequest, buildQuery } from './client'
import type { ModelType } from './models'

export type LlmProtocol = 'OPENAI' | 'ANTHROPIC'

export type ProviderView = {
  id: number
  name: string
  protocol: LlmProtocol
  baseUrl: string
  apiKeyMasked: string
  hasApiKey: boolean
  hasExtraHeaders: boolean
  timeoutSeconds: number
  enabled: boolean
  remark: string | null
  modelCount: number
  createdAt: string
  updatedAt: string
}

export type CreateProviderPayload = {
  name: string
  protocol: LlmProtocol
  baseUrl: string
  apiKey: string
  extraHeaders?: Record<string, string> | null
  timeoutSeconds?: number
  enabled?: boolean
  remark?: string | null
}

export type UpdateProviderPayload = {
  name: string
  protocol: LlmProtocol
  baseUrl: string
  apiKey?: string
  extraHeaders?: Record<string, string> | null
  clearExtraHeaders?: boolean
  timeoutSeconds?: number
  enabled?: boolean
  remark?: string | null
}

export type TestProviderPayload = {
  modelType?: ModelType
  modelId?: number | null
  modelCode?: string | null
}

export type ProviderTestResult = {
  modelType: ModelType
  embeddingDimension: number | null
  success: boolean
  modelCode: string
  ttftMs: number | null
  latencyMs: number
  replyPreview: string | null
  promptTokens: number | null
  completionTokens: number | null
  errorMessage: string | null
}

export type ProviderListFilter = {
  keyword?: string
  protocol?: string
  enabled?: string
}

export function listProviders(
  filter: ProviderListFilter,
  signal?: AbortSignal,
): Promise<ProviderView[]> {
  const qs = buildQuery({
    keyword: filter.keyword,
    protocol: filter.protocol,
    enabled: filter.enabled === 'true' ? true : filter.enabled === 'false' ? false : undefined,
  })
  return apiRequest<ProviderView[]>(`/api/admin/providers${qs}`, { signal })
}

export function createProvider(payload: CreateProviderPayload): Promise<ProviderView> {
  return apiRequest<ProviderView>('/api/admin/providers', {
    method: 'POST',
    body: payload,
  })
}

export function updateProvider(
  id: number,
  payload: UpdateProviderPayload,
): Promise<ProviderView> {
  return apiRequest<ProviderView>(`/api/admin/providers/${id}`, {
    method: 'PUT',
    body: payload,
  })
}

export function toggleProviderEnabled(
  id: number,
  enabled: boolean,
): Promise<ProviderView> {
  return apiRequest<ProviderView>(`/api/admin/providers/${id}/enabled`, {
    method: 'PATCH',
    body: { enabled },
  })
}

export function deleteProvider(id: number): Promise<void> {
  return apiRequest<void>(`/api/admin/providers/${id}`, {
    method: 'DELETE',
  })
}

export function testProviderConnectivity(
  id: number,
  payload: TestProviderPayload,
  signal?: AbortSignal,
  operationId?: string,
): Promise<ProviderTestResult> {
  return apiRequest<ProviderTestResult>(`/api/admin/providers/${id}/test`, {
    method: 'POST',
    body: payload,
    signal,
    headers: operationId ? { 'X-Operation-Id': operationId } : undefined,
  })
}
