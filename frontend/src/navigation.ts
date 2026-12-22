import type { Account } from './session';

export type Page = {
  path: '/' | '/channel-instances' | '/channels' | '/account' | '/accounts';
  title: string;
  group?: string;
  personal?: boolean;
  adminOnly?: boolean;
};

const pages: Page[] = [
  { path: '/', title: '工作台' },
  { path: '/channel-instances', title: '渠道实例', group: '渠道管理', adminOnly: true },
  { path: '/channels', title: '员工映射', group: '渠道管理', adminOnly: true },
  { path: '/account', title: '我的账号', personal: true },
  { path: '/accounts', title: '切换账号', personal: true },
];

function canVisit(page: Page, account: Account) {
  return !page.adminOnly || account === 'admin';
}

export function visiblePages(account: Account) {
  return pages.filter(page => !page.personal && canVisit(page, account));
}

export function resolvePage(pathname: string, account: Account, devLogin: boolean) {
  if (pathname === '/accounts' && !devLogin) return undefined;
  return pages.find(page => page.path === pathname && canVisit(page, account));
}
