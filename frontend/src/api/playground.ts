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

export type MessagePage = {
  items: ChatMessageView[]
  hasMore: boolean
  reset: boolean
}

export type MessageCursor = { beforeId?: number; afterId?: number }

export function listPlaygroundMessages(
  sessionKey: string,
  cursor: MessageCursor,
  signal?: AbortSignal,
): Promise<MessagePage> {
  const qs = buildQuery({ limit: 20, ...cursor })
  return apiRequest<MessagePage>(
    `/api/playground/sessions/${encodeURIComponent(sessionKey)}/messages${qs}`,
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
