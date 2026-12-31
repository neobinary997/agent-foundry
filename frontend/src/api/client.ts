import {
  clearCurrentUser, getAuthGeneration, getAuthState, publishAuthChange, setCurrentUser, setAuthState, syncAuthMarker, type CurrentUser,
} from '../utils/auth'

export type ApiResponse<T> = {
  code: string
  message: string
  data: T
  requestId: string
}

export class ApiError extends Error {
  readonly code: string
  readonly status: number
  readonly requestId: string

  constructor(code: string, message: string, status: number, requestId = '') {
    super(message)
    this.name = 'ApiError'
    this.code = code
    this.status = status
    this.requestId = requestId
  }
}

type RequestOptions = {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
  body?: unknown
  signal?: AbortSignal
  headers?: Record<string, string>
}

let csrf: string | null = null
let csrfRequest: Promise<string> | null = null
let csrfVersion = 0
let identityCheck: { generation: number; request: Promise<void> } | null = null

export function discardCsrf() {
  csrf = null
  csrfRequest = null
  csrfVersion++
}

async function fetchResponse(path: string, options: RequestInit): Promise<Response> {
  try {
    return await fetch(path, { ...options, credentials: 'same-origin', cache: 'no-store' })
  } catch (error) {
    if (isAbortError(error)) throw error
    throw new ApiError('NETWORK_ERROR', '无法连接到后端服务，请确认后端已启动', 0)
  }
}

async function readApiResponse<T>(response: Response): Promise<T> {
  let payload: ApiResponse<T> | null = null
  try {
    payload = await response.json() as ApiResponse<T>
  } catch (error) {
    if (isAbortError(error)) throw error
    // 非 JSON 响应按 HTTP 状态提示。
  }
  if (!response.ok || !payload || payload.code !== 'OK') {
    throw new ApiError(
      payload?.code ?? (response.ok ? 'UNKNOWN_ERROR' : 'HTTP_ERROR'),
      payload?.message ?? (response.ok ? '服务返回格式异常' : `请求失败 (HTTP ${response.status})`),
      response.status,
      payload?.requestId ?? '',
    )
  }
  return payload.data
}

async function getCsrf(): Promise<string> {
  if (csrf) return csrf
  if (csrfRequest) return csrfRequest
  const version = csrfVersion
  const generation = getAuthGeneration()
  const expectedUser = getAuthState().user?.id
  const request = (async () => {
    const response = await fetchResponse('/api/auth/csrf', { headers: { Accept: 'application/json' } })
    const data = await readApiResponse<{ headerName: string; token: string }>(response)
    if (data?.headerName !== 'X-CSRF-TOKEN' || typeof data.token !== 'string' || !data.token) {
      throw new ApiError('UNKNOWN_ERROR', '认证服务返回格式异常', response.status)
    }
    // 存储事件可能延迟，获取令牌后再次核对当前身份。
    if (expectedUser !== undefined) {
      await recheckIdentity(generation)
      if (generation !== getAuthGeneration() || syncAuthMarker() || getAuthState().user?.id !== expectedUser) {
        throw new ApiError('SESSION_CHANGED', '登录状态已变化，请重新操作', 0)
      }
    }
    if (version !== csrfVersion) throw new ApiError('SESSION_CHANGED', '登录状态已变化，请重新操作', 0)
    csrf = data.token
    return data.token
  })()
  csrfRequest = request
  try {
    return await request
  } finally {
    if (csrfRequest === request) csrfRequest = null
  }
}

async function recheckIdentity(generation: number): Promise<void> {
  if (identityCheck?.generation === generation) return identityCheck.request
  const request = (async () => {
    try {
      const response = await fetchResponse('/api/auth/me', { headers: { Accept: 'application/json' } })
      const user = await readApiResponse<CurrentUser>(response)
      if (generation === getAuthGeneration()) {
        if (getAuthState().user?.id !== user.id) {
          discardCsrf()
          if (getAuthState().user) publishAuthChange()
        }
        setCurrentUser(user)
      }
    } catch (error) {
      if (generation === getAuthGeneration()) {
        discardCsrf()
        if (error instanceof ApiError && error.status === 401) {
          if (getAuthState().user) publishAuthChange()
          clearCurrentUser()
          return
        }
        setAuthState({ status: 'error', user: null, error: error instanceof Error ? error.message : '无法确认登录状态' })
      }
      throw error
    }
  })()
  identityCheck = { generation, request }
  try { await request } finally { if (identityCheck?.request === request) identityCheck = null }
}

async function checkApiFailure(error: unknown, generation: number, path: string): Promise<void> {
  if (!(error instanceof ApiError) || generation !== getAuthGeneration()) return
  if (error.code === 'CSRF_INVALID') {
    discardCsrf()
    await recheckIdentity(generation)
    if (getAuthState().status === 'authenticated' || getAuthState().status === 'anonymous') {
      const current = getAuthGeneration()
      try { await getCsrf() } catch (failure) {
        if (current === getAuthGeneration()) {
          discardCsrf()
          setAuthState({ status: 'error', user: null, error: failure instanceof Error ? failure.message : '无法刷新认证令牌' })
        }
        throw failure
      }
    }
  } else if (error.code === 'PASSWORD_CHANGE_REQUIRED') {
    const user = getAuthState().user
    if (user) setCurrentUser({ ...user, mustChangePassword: true })
  } else if ((error.code === 'UNAUTHENTICATED' || error.status === 401) &&
      path !== '/api/auth/login' && path !== '/api/auth/me') {
    discardCsrf()
    publishAuthChange()
    clearCurrentUser()
  }
}

async function request<T>(
  path: string,
  options: RequestOptions,
  accept: string,
  parse: (response: Response) => Promise<T>,
): Promise<T> {
  const { method = 'GET', body, signal, headers: extraHeaders } = options
  const generation = getAuthGeneration()
  const headers: Record<string, string> = { ...(extraHeaders ?? {}), Accept: accept }
  const multipart = body instanceof FormData
  if (body !== undefined && !multipart) headers['Content-Type'] = 'application/json'
  if (method !== 'GET') {
    if (syncAuthMarker()) throw new ApiError('SESSION_CHANGED', '登录状态已变化，请重新操作', 0)
    if (identityCheck?.generation === generation) await identityCheck.request
    if (path !== '/api/auth/login' && getAuthState().status !== 'authenticated') {
      throw new ApiError('SESSION_CHANGED', '请重新登录', 0)
    }
    headers['X-CSRF-TOKEN'] = await getCsrf()
    if (syncAuthMarker()) throw new ApiError('SESSION_CHANGED', '登录状态已变化，请重新操作', 0)
    if (identityCheck?.generation === generation) await identityCheck.request
  }
  if (generation !== getAuthGeneration()) throw new ApiError('SESSION_CHANGED', '登录状态已变化，请重新操作', 0)
  const response = await fetchResponse(path, {
    method, headers, body: multipart ? body : JSON.stringify(body), signal,
  })
  try {
    const result = await parse(response)
    if (method !== 'GET' && (syncAuthMarker() || generation !== getAuthGeneration())) {
      throw new ApiError('SESSION_CHANGED', '登录状态已变化，请重新操作', 0)
    }
    return result
  } catch (error) {
    await checkApiFailure(error, generation, path)
    if (error instanceof ApiError && error.code === 'CSRF_INVALID') {
      throw new ApiError(error.code, '认证令牌已更新，请重新操作', error.status, error.requestId)
    }
    throw error
  }
}

export function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  return request(path, options, 'application/json', readApiResponse<T>)
}

export function apiZip(path: string, signal: AbortSignal): Promise<Blob> {
  return request(path, { signal }, 'application/zip, application/json', async (response) => {
    const type = response.headers.get('content-type')?.split(';')[0].trim().toLowerCase()
    if (response.ok && type === 'application/zip') return response.blob()
    await readApiResponse(response)
    throw new ApiError('INVALID_ZIP', '服务未返回 ZIP 文件', response.status)
  })
}

export function apiStream(path: string, options: RequestOptions): Promise<Response> {
  return request(path, options, 'text/event-stream, application/json', async (response) => {
    const type = response.headers.get('content-type')?.split(';')[0].trim().toLowerCase()
    if (response.ok && type === 'text/event-stream') return response
    await readApiResponse(response)
    throw new ApiError('INVALID_STREAM', '服务未返回流式响应', response.status)
  })
}

export function buildQuery(
  params: Record<string, string | number | boolean | null | undefined>,
): string {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && String(value).trim() !== '') {
      search.set(key, String(value).trim())
    }
  }
  const qs = search.toString()
  return qs ? `?${qs}` : ''
}

export function isAbortError(error: unknown): boolean {
  return error instanceof DOMException && error.name === 'AbortError'
}

export function createOperationId(): string {
  const randomUuid = typeof globalThis.crypto?.randomUUID === 'function' ? globalThis.crypto.randomUUID() : null
  if (randomUuid) return randomUuid
  return `op_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 12)}`
}

export async function cancelOperation(operationId: string): Promise<void> {
  if (!operationId) return
  try {
    await apiRequest<{ cancelled: boolean }>(`/api/admin/operations/${encodeURIComponent(operationId)}/cancel`, {
      method: 'POST',
    })
  } catch {
    // 取消指令为尽力释放后台资源，不阻塞或打断用户当前页面操作。
  }
}
