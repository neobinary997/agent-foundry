import { apiRequest, buildQuery } from './client'
import type { PageResult } from './runs'

export type LoginLogResult = 'SUCCESS' | 'FAILURE' | 'LOCKED'

export type LoginLog = {
  id: number
  userId: number | null
  username: string
  sourceIp: string
  eventType: 'LOGIN' | 'LOGOUT'
  result: LoginLogResult
  reasonCode: string | null
  createdAt: string
}

export type LoginLogFilter = {
  userId?: string
  username?: string
  result?: LoginLogResult | ''
  from?: string
  to?: string
  page?: number
  pageSize?: number
}

export function listLoginLogs(filter: LoginLogFilter, signal?: AbortSignal): Promise<PageResult<LoginLog>> {
  const query = buildQuery({
    userId: filter.userId,
    username: filter.username,
    result: filter.result,
    from: filter.from,
    to: filter.to,
    page: filter.page ?? 1,
    pageSize: filter.pageSize ?? 20,
  })
  return apiRequest<PageResult<LoginLog>>('/api/admin/login-logs' + query, { signal })
}

export type LoginLogFilterDraft = { userId: string; username: string; result: LoginLogResult | ''; from: string; to: string }

export function parseLoginLogFilters(draft: LoginLogFilterDraft): LoginLogFilter {
  const userId = draft.userId.trim()
  const username = draft.username.trim()
  if (userId && !/^[1-9]\d*$/.test(userId)) throw new Error('用户 ID 须为正整数')
  if (username && !/^[A-Za-z0-9._-]{1,64}$/.test(username)) throw new Error('账号格式无效')
  const from = draft.from ? new Date(draft.from) : null
  const to = draft.to ? new Date(draft.to) : null
  if ((from && Number.isNaN(from.getTime())) || (to && Number.isNaN(to.getTime()))) {
    throw new Error('时间格式无效')
  }
  if (from && to && from >= to) throw new Error('开始时间须早于结束时间')
  return { userId, username, result: draft.result, from: from?.toISOString(), to: to?.toISOString() }
}
