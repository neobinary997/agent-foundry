import { useSyncExternalStore } from 'react'
import { getAuthState, subscribeAuth } from '../utils/auth'

export function useAuth() {
  return useSyncExternalStore(subscribeAuth, getAuthState)
}
