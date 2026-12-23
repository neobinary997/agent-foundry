import { apiRequest, buildQuery } from './client'
import type { ChatMessageView } from './runs'

export type PlaygroundSessionView = {
  id: number
  sessionKey: string
  agentId: number
  title: string | null
  lastActiveAt: string
  createdAt: string
}

export type PlaygroundCancelResponse = {
  cancelled: boolean
}

export function listPlaygroundSessions(
  agentId?: number,
  limit = 20,
  signal?: AbortSignal,
): Promise<PlaygroundSessionView[]> {
  const qs = buildQuery({ agentId, limit })
  return apiRequest<PlaygroundSessionView[]>(`/api/playground/sessions${qs}`, { signal })
}

export function createPlaygroundSession(
  agentId: number,
  title?: string,
): Promise<PlaygroundSessionView> {
  return apiRequest<PlaygroundSessionView>('/api/playground/sessions', {
    method: 'POST',
    body: { agentId, title: title ?? null },
  })
}

export function listPlaygroundMessages(
  sessionKey: string,
  signal?: AbortSignal,
): Promise<ChatMessageView[]> {
  return apiRequest<ChatMessageView[]>(
    `/api/playground/sessions/${encodeURIComponent(sessionKey)}/messages`,
    { signal },
  )
}

export function clearPlaygroundMessages(sessionKey: string): Promise<void> {
  return apiRequest<void>(
    `/api/playground/sessions/${encodeURIComponent(sessionKey)}/messages`,
    { method: 'DELETE' },
  )
}

export function deletePlaygroundSession(sessionKey: string): Promise<void> {
  return apiRequest<void>(
    `/api/playground/sessions/${encodeURIComponent(sessionKey)}`,
    { method: 'DELETE' },
  )
}

export function cancelPlaygroundRun(runId: number): Promise<PlaygroundCancelResponse> {
  return apiRequest<PlaygroundCancelResponse>(`/api/playground/runs/${runId}/cancel`, {
    method: 'POST',
  })
}
