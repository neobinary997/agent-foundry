import type { Account } from './session';

export type Page = {
  path: '/' | '/agents' | '/models' | '/channel-instances' | '/channels' | '/audit' | '/account' | '/accounts';
  title: string;
  group?: string;
  personal?: boolean;
  adminOnly?: boolean;
  auditOnly?: boolean;
};

const pages: Page[] = [
  { path: '/', title: '工作台' },
  { path: '/agents', title: 'Agent 管理' },
  { path: '/models', title: '模型管理', adminOnly: true },
  { path: '/channel-instances', title: '渠道实例', group: '渠道管理', adminOnly: true },
  { path: '/channels', title: '员工映射', group: '渠道管理', adminOnly: true },
  { path: '/audit', title: '审计日志', auditOnly: true },
  { path: '/account', title: '我的账号', personal: true },
  { path: '/accounts', title: '切换账号', personal: true },
];

function canVisit(page: Page, account: Account, debuggable = false) {
  if (page.auditOnly) return account === 'admin' || account === 'auditor';
  if (page.path === '/agents') return account === 'admin' || account === 'developer' || debuggable;
  return !page.adminOnly || account === 'admin';
}

export function visiblePages(account: Account, debuggable = false) {
  return pages.filter(page => !page.personal && canVisit(page, account, debuggable))
    .map(page => page.path === '/agents' && account !== 'admin' && account !== 'developer' ? { ...page, title: 'Agent 试调' } : page);
}

export function resolvePage(pathname: string, account: Account, devLogin: boolean, debuggable = false) {
  if (pathname === '/accounts' && !devLogin) return undefined;
  return [...visiblePages(account, debuggable), ...pages.filter(page => page.personal && canVisit(page, account))].find(page => page.path === pathname);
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
