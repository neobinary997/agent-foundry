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

export const getAuthState = () => state
export const getAuthGeneration = () => generation
export function subscribeAuth(listener: () => void) {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}

export function setAuthState(next: AuthState) {
  if (state.user?.id !== next.user?.id || state.status !== next.status ||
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
    const routes = ['/providers', '/models', '/mcp-servers', '/channels', '/agents', '/playground', '/runs']
    if (url.origin !== 'https://console.invalid' || !routes.includes(url.pathname)) return '/providers'
    return url.pathname + url.search + url.hash
  } catch {
    return '/providers'
  }
}
