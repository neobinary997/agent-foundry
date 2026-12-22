import type { Account } from './session';

export type Page = {
  path: '/' | '/agents' | '/models' | '/channel-instances' | '/channels' | '/audit' | '/account' | '/accounts' | '/sessions' | '/runs';
  title: string;
  group?: string;
  personal?: boolean;
  adminOnly?: boolean;
  auditOnly?: boolean;
  history?: boolean;
};

const pages: Page[] = [
  { path: '/', title: '工作台' },
  { path: '/agents', title: 'Agent 管理' },
  { path: '/models', title: '模型管理', adminOnly: true },
  { path: '/channel-instances', title: '渠道实例', group: '渠道管理', adminOnly: true },
  { path: '/channels', title: '员工映射', group: '渠道管理', adminOnly: true },
  { path: '/sessions', title: '会话记录', history: true },
  { path: '/runs', title: '执行记录', history: true },
  { path: '/audit', title: '审计日志', auditOnly: true },
  { path: '/account', title: '我的账号', personal: true },
  { path: '/accounts', title: '切换账号', personal: true },
];

function canVisit(page: Page, account: Account, debuggable = false, history = false) {
  if (page.history) return ['admin', 'developer', 'user'].includes(account) || (account === 'tester' && history);
  if (page.auditOnly) return account === 'admin' || account === 'auditor';
  if (page.path === '/agents') return account === 'admin' || account === 'developer' || debuggable;
  return !page.adminOnly || account === 'admin';
}

export function visiblePages(account: Account, debuggable = false, history = false) {
  return pages.filter(page => !page.personal && canVisit(page, account, debuggable, history))
    .map(page => page.path === '/agents' && account !== 'admin' && account !== 'developer' ? { ...page, title: 'Agent 试调' } : page);
}

export function resolvePage(pathname: string, account: Account, devLogin: boolean, debuggable = false, history = false) {
  if (pathname === '/accounts' && !devLogin) return undefined;
  return [...visiblePages(account, debuggable, history), ...pages.filter(page => page.personal && canVisit(page, account))].find(page => page.path === pathname);
}

function versionNumber(value: unknown) {
  return typeof value === 'number' && Number.isSafeInteger(value) && value > 0 ? value : 0;
}

export function modelSearch(search: Record<string, unknown>): { resource_id?: string; revision?: number } {
  if (!Object.hasOwn(search, 'resource_id') && !Object.hasOwn(search, 'revision')) return {};
  return {
    resource_id: typeof search.resource_id === 'string' ? search.resource_id : '',
    revision: versionNumber(search.revision),
  };
}

export function agentSearch(search: Record<string, unknown>): { agent_id?: string; version?: number } {
  if (!Object.hasOwn(search, 'agent_id') && !Object.hasOwn(search, 'version')) return {};
  return {
    agent_id: typeof search.agent_id === 'string' ? search.agent_id : '',
    version: versionNumber(search.version),
  };
}

export function historySearch(search: Record<string, unknown>): { session_id?: string; run_id?: string } {
  if (!Object.hasOwn(search, 'session_id') && !Object.hasOwn(search, 'run_id')) return {};
  return {
    session_id: typeof search.session_id === 'string' ? search.session_id : '',
    ...(Object.hasOwn(search, 'run_id') ? { run_id: typeof search.run_id === 'string' ? search.run_id : '' } : {}),
  };
}

export function selectHistory<T extends { session_id: string }>(sessions: T[], id?: string): T | undefined {
  return id === undefined ? sessions[0] : sessions.find(session => session.session_id === id);
}

export function selectRun<T extends { run_id: string }>(runs: T[], id?: string): T | undefined {
  return id === undefined ? runs[runs.length - 1] : runs.find(run => run.run_id === id);
}

export function runSearch(search: Record<string, unknown>): { request_id?: string; session_id?: string; run_id?: string } {
  if (Object.hasOwn(search, 'request_id')) {
    return { request_id: typeof search.request_id === 'string' ? search.request_id : '' };
  }
  return historySearch(search);
}
