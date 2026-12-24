export type CurrentUser = {
  id: number
  username: string
  displayName: string
  role: 'ADMIN' | 'SUPER_ADMIN'
  mustChangePassword: boolean
}

type AuthState = {
  status: 'loading' | 'anonymous' | 'authenticated' | 'error'
  user: CurrentUser | null
  error: string | null
}

let state: AuthState = { status: 'loading', user: null, error: null }
let generation = 0
const listeners = new Set<() => void>()
const authMarkerKey = 'auth-change'
let authMarker: string | null | undefined
let onAuthChange: (() => void) | undefined

function readAuthMarker(): string | null {
  try { return typeof window === 'undefined' ? null : window.localStorage.getItem(authMarkerKey) }
  catch { return null }
}

export function syncAuthMarker(): boolean {
  if (typeof window === 'undefined') return false
  const next = readAuthMarker()
  if (authMarker === undefined) {
    authMarker = next
    return false
  }
  if (authMarker === next) return false
  authMarker = next
  setAuthState({ status: 'loading', user: null, error: null }, true)
  onAuthChange?.()
  return true
}

export function watchAuthChanges(refresh: () => void): () => void {
  if (typeof window === 'undefined') return () => {}
  onAuthChange = refresh
  syncAuthMarker()
  const listener = (event: StorageEvent) => {
    if (event.key === authMarkerKey || event.key === null) syncAuthMarker()
  }
  window.addEventListener('storage', listener)
  return () => {
    window.removeEventListener('storage', listener)
    onAuthChange = undefined
  }
}

export function publishAuthChange() {
  if (typeof window === 'undefined') return
  try {
    // HTTP 页面可能无法使用 randomUUID，标记仅用于通知，无需作为凭据。
    const marker = `${Date.now()}-${Math.random()}`
    window.localStorage.setItem(authMarkerKey, marker)
    authMarker = marker
  } catch {
    // 受限浏览器环境可能禁用本地存储。
  }
}

export const getAuthState = () => state
export const getAuthGeneration = () => generation
export function subscribeAuth(listener: () => void) {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}

export function setAuthState(next: AuthState, invalidate = false) {
  if (invalidate || state.user?.id !== next.user?.id || state.status !== next.status ||
      state.user?.mustChangePassword !== next.user?.mustChangePassword) generation++
  state = next
  for (const listener of listeners) listener()
}

export function setCurrentUser(user: CurrentUser) {
  setAuthState({ status: 'authenticated', user, error: null })
}

export function clearCurrentUser() {
  setAuthState({ status: 'anonymous', user: null, error: null })
}

export function safeReturnPath(value: unknown): string {
  if (typeof value !== 'string' || !value.startsWith('/') || value.startsWith('//') ||
      /[\\\u0000-\u001f]/.test(value)) return '/providers'
  try {
    const url = new URL(value, 'https://console.invalid')
    const routes = ['/providers', '/models', '/knowledge-bases', '/mcp-servers', '/channels', '/agents', '/playground', '/runs', '/users', '/login-logs']
    if (url.origin !== 'https://console.invalid' || !routes.includes(url.pathname)) return '/providers'
    return url.pathname + url.search + url.hash
  } catch {
    return '/providers'
  }
}
