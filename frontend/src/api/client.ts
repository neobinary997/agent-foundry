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
}

export async function apiRequest<T>(
  path: string,
  options: RequestOptions = {},
): Promise<T> {
  const { method = 'GET', body, signal } = options
  const headers: Record<string, string> = {
    Accept: 'application/json',
  }
  if (body !== undefined) {
    headers['Content-Type'] = 'application/json'
  }

  let response: Response
  try {
    response = await fetch(path, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal,
    })
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') {
      throw err
    }
    throw new ApiError('NETWORK_ERROR', '无法连接到后端服务，请确认后端已启动', 0)
  }

  let payload: ApiResponse<T> | null = null
  try {
    payload = (await response.json()) as ApiResponse<T>
  } catch {
    payload = null
  }

  if (!response.ok) {
    throw new ApiError(
      payload?.code ?? 'HTTP_ERROR',
      payload?.message ?? `请求失败 (HTTP ${response.status})`,
      response.status,
      payload?.requestId ?? '',
    )
  }

  if (!payload || payload.code !== 'OK') {
    throw new ApiError(
      payload?.code ?? 'UNKNOWN_ERROR',
      payload?.message ?? '服务返回格式异常',
      response.status,
      payload?.requestId ?? '',
    )
  }

  return payload.data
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
