import { createContext, useContext, useEffect, useState } from 'react';
import createClient from 'openapi-fetch';
import type { components, paths } from './api';
import type { Account } from './session';

const client = createClient<paths>();
type Agent = components['schemas']['AgentSummary'];
type Access = { history: boolean; agents: Agent[]; error: string; loading: boolean; retry: () => void };
const empty: Access = { history: false, agents: [], error: '', loading: false, retry: () => {} };
export const DebugAccessContext = createContext<Access>(empty);
export const useDebugAccess = () => useContext(DebugAccessContext);

export function useDebugAccessLoader(account: Account | null | undefined, pathname: string, refreshSession: (action: 'current') => void) {
  const [attempt, setAttempt] = useState(0);
  const key = `${account}:${pathname}:${attempt}`;
  const [state, setState] = useState<{ key: string; history: boolean; agents: Agent[]; error: string }>();
  const restricted = account === 'tester' || account === 'user';
  useEffect(() => {
    if (!restricted) { setState(undefined); return; }
    let current = true;
    void client.GET('/api/agents/debuggable').then(result => {
      if (!current) return;
      if (result.response.status === 401) { refreshSession('current'); return; }
      setState({ key, history: result.data?.can_read_history ?? false, agents: result.data?.agents ?? [],
        error: result.error ? `${result.error.error} · 请求 ID ${result.error.request_id}` : '' });
    }).catch(() => {
      if (current) setState({ key, history: false, agents: [], error: '无法读取试调权限，请重试。' });
    });
    return () => { current = false; };
  }, [restricted, key, refreshSession]);
  const matched = restricted && state?.key === key ? state : undefined;
  return { history: matched?.history ?? false, agents: matched?.agents ?? [], error: matched?.error ?? '',
    loading: restricted && !matched, retry: () => setAttempt(n => n + 1) };
}
