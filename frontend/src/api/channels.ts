import { apiRequest, buildQuery } from './client'

export type PendingAction = 'REPLAY' | 'IGNORE'
export type ChannelView = {
  id: number
  name: string
  type: 'FEISHU'
  agentId: number | null
  agentName: string | null
  agentEnabled: boolean | null
  configSummary: string | null
  enabled: boolean
  runtimeStatus: 'STOPPED' | 'CONNECTING' | 'CONNECTED' | 'ERROR'
  lastError: string | null
  pendingCount: number
  createdAt: string
  updatedAt: string
}
export type ChannelSummary = Pick<ChannelView, 'id' | 'name' | 'enabled' | 'runtimeStatus' | 'pendingCount'>
export function listChannelSummaries(signal: AbortSignal) {
  return apiRequest<ChannelSummary[]>(base + '?summary=true', { signal })
}

export type SaveChannel = {
  name: string
  type: 'FEISHU'
  agentId: number | null
  appId?: string
  appSecret?: string
  enabled: boolean
  pendingAction: PendingAction
}
export type InboxStatus = 'PENDING_AGENT' | 'QUEUED' | 'PROCESSING' | 'COMPLETED' | 'FAILED' | 'EXPIRED' | 'IGNORED'
export type InboxView = {
  id: number
  channelId: number
  externalMessageId: string
  sessionKey: string
  executionSessionKey: string | null
  chatType: string
  externalChatId: string
  senderId: string
  senderName: string | null
  content: string
  status: InboxStatus
  boundAgentId: number | null
  runId: number | null
  statusReason: string | null
  receivedAt: string
  processedAt: string | null
}
export type InboxPage = { items: InboxView[]; total: number; page: number; pageSize: number }
const base = '/api/admin/channels'
export function listChannels(keyword: string, enabled: string, signal: AbortSignal) {
  return apiRequest<ChannelView[]>(base + buildQuery({ keyword, enabled }), { signal })
}
export function saveChannel(id: number | null, body: SaveChannel) {
  return apiRequest<ChannelView>(id === null ? base : base + '/' + id, { method: id === null ? 'POST' : 'PUT', body })
}
export function setChannelEnabled(id: number, enabled: boolean, pendingAction?: PendingAction) {
  return apiRequest<ChannelView>(base + '/' + id + '/enabled', { method: 'PATCH', body: { enabled, pendingAction } })
}
export function deleteChannel(id: number) {
  return apiRequest<void>(base + '/' + id, { method: 'DELETE' })
}
export function restartChannel(id: number) {
  return apiRequest<ChannelView>(base + '/' + id + '/restart', { method: 'POST' })
}
export function listInbox(id: number, status: string, page: number, pageSize: number, signal: AbortSignal) {
  return apiRequest<InboxPage>(base + '/' + id + '/inbox' + buildQuery({ status, page, pageSize }), { signal })
}
export function processInbox(id: number, action: PendingAction) {
  return apiRequest<number>(base + '/' + id + '/inbox/' + (action === 'REPLAY' ? 'replay' : 'ignore'), { method: 'POST' })
}
