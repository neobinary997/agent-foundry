const LOGIN_KEY = 'af-placeholder-logged-in'
const OPERATOR_KEY = 'af-placeholder-operator'

let memoryLoggedIn = false
let memoryOperator = 'Admin'

export function isPlaceholderLoggedIn(): boolean {
  try {
    return sessionStorage.getItem(LOGIN_KEY) === '1'
  } catch {
    return memoryLoggedIn
  }
}

export function getPlaceholderOperator(): string {
  try {
    return sessionStorage.getItem(OPERATOR_KEY) || memoryOperator
  } catch {
    return memoryOperator
  }
}

export function setPlaceholderLogin(operatorName: string): void {
  const name = operatorName.trim() || 'Admin'
  memoryLoggedIn = true
  memoryOperator = name
  try {
    sessionStorage.setItem(LOGIN_KEY, '1')
    sessionStorage.setItem(OPERATOR_KEY, name)
  } catch {
    // Fallback to in-memory state when storage is unavailable
  }
}

export function clearPlaceholderLogin(): void {
  memoryLoggedIn = false
  try {
    sessionStorage.removeItem(LOGIN_KEY)
  } catch {
    // Ignore storage error
  }
}
