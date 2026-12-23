import { apiRequest, buildQuery } from './client'
import type { PageResult } from './runs'
import type { CurrentUser } from '../utils/auth'

export type UserRole = CurrentUser['role']
export type UserView = CurrentUser & {
  enabled: boolean
  lastLoginAt: string | null
}
export type UserProfile = { displayName: string; role: UserRole }
export type NewUser = UserProfile & { username: string; temporaryPassword: string }

export function listUsers(
  filter: { keyword?: string; role?: UserRole; enabled?: boolean; page: number; pageSize: number },
  signal?: AbortSignal,
): Promise<PageResult<UserView>> {
  return apiRequest<PageResult<UserView>>('/api/admin/users' + buildQuery(filter), { signal })
}

export function createUser(payload: NewUser): Promise<UserView> {
  return apiRequest<UserView>('/api/admin/users', { method: 'POST', body: payload })
}

export function updateUser(id: number, payload: UserProfile): Promise<UserView> {
  return apiRequest<UserView>(`/api/admin/users/${id}`, { method: 'PUT', body: payload })
}

export function setUserEnabled(id: number, enabled: boolean): Promise<UserView> {
  return apiRequest<UserView>(`/api/admin/users/${id}/enabled`, { method: 'PATCH', body: { enabled } })
}

export function resetUserPassword(id: number, temporaryPassword: string): Promise<void> {
  return apiRequest<void>(`/api/admin/users/${id}/reset-password`, { method: 'POST', body: { temporaryPassword } })
}
