import { ApiError, apiRequest, discardCsrf } from './client'
import {
  clearCurrentUser, getAuthGeneration, getAuthState, publishAuthChange, setAuthState, setCurrentUser, type CurrentUser,
} from '../utils/auth'

let restoring: { generation: number; request: Promise<void> } | null = null

export function restoreIdentity(): Promise<void> {
  if (restoring?.generation === getAuthGeneration()) return restoring.request
  if (getAuthState().status !== 'loading') setAuthState({ status: 'loading', user: null, error: null })
  const current = getAuthGeneration()
  const request = (async () => {
    try {
      const user = await apiRequest<CurrentUser>('/api/auth/me')
      if (current === getAuthGeneration()) setCurrentUser(user)
    } catch (error) {
      if (current !== getAuthGeneration()) return
      if (error instanceof ApiError && error.status === 401) {
        discardCsrf()
        clearCurrentUser()
      } else {
        setAuthState({ status: 'error', user: null, error: error instanceof Error ? error.message : '恢复登录失败' })
      }
    }
  })()
  restoring = { generation: current, request }
  void request.finally(() => { if (restoring?.request === request) restoring = null })
  return request
}

export async function login(username: string, password: string): Promise<CurrentUser> {
  const generation = getAuthGeneration()
  const user = await apiRequest<CurrentUser>('/api/auth/login', { method: 'POST', body: { username, password } })
  if (generation !== getAuthGeneration()) throw new ApiError('SESSION_CHANGED', '登录状态已变化，请重新操作', 0)
  discardCsrf()
  publishAuthChange()
  setCurrentUser(user)
  return user
}

export async function logout(): Promise<void> {
  const generation = getAuthGeneration()
  await apiRequest<void>('/api/auth/logout', { method: 'POST' })
  if (generation === getAuthGeneration()) {
    discardCsrf()
    publishAuthChange()
    clearCurrentUser()
  }
}

export async function changePassword(currentPassword: string, newPassword: string): Promise<void> {
  const generation = getAuthGeneration()
  await apiRequest<void>('/api/auth/change-password', { method: 'POST', body: { currentPassword, newPassword } })
  if (generation === getAuthGeneration()) {
    discardCsrf()
    publishAuthChange()
    clearCurrentUser()
  }
}
