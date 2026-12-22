import { useState, type ReactNode } from 'react';
import { Link } from '@tanstack/react-router';
import { Button } from '@base-ui/react/button';
import { Tooltip } from '@base-ui/react/tooltip';
import { Menu } from '@base-ui/react/menu';
import { Dialog } from '@base-ui/react/dialog';
import { HugeiconsIcon } from '@hugeicons/react';
import {
  ArrowDown01Icon, Audit01Icon, CodeIcon, Database01Icon, DashboardSquare01Icon, Exchange01Icon, Menu01Icon,
  Clock01Icon, File01Icon, Moon01Icon, ShieldUserIcon, Robot01Icon, SidebarLeft01Icon, Sun01Icon,
} from '@hugeicons/core-free-icons';
import { roles, RoleIcon } from './Accounts';
import { visiblePages, type Page } from './navigation';
import type { Account } from './session';
import './shell.css';

function Brand() {
  return <span className="cs-brand"><svg width="32" height="32" viewBox="0 0 32 32" aria-hidden="true">
    <rect width="32" height="32" rx="9" fill="var(--primary-solid)" />
    <path fill="white" d="M16 5 27 11 16 17 5 11Z" />
    <path fill="white" opacity=".74" d="m5 16 3.5-2 7.5 4 7.5-4 3.5 2-11 6z" />
    <path fill="white" opacity=".48" d="m5 21 3.5-2 7.5 4 7.5-4 3.5 2-11 6z" />
  </svg><strong>AgentFoundry</strong></span>;
}

function remember(key: string, value: string) {
  try { localStorage.setItem(key, value); }
  catch { /* 受限浏览器中仍保留本次操作。 */ }
}

function Theme() {
  const [dark, setDark] = useState(() => document.documentElement.classList.contains('dark'));
  const label = dark ? '切换到浅色模式' : '切换到深色模式';
  return <Button className="cs-icon" aria-label={label} title={label} onClick={() => {
    document.documentElement.classList.toggle('dark', !dark);
    remember('theme', dark ? 'light' : 'dark');
    setDark(!dark);
  }}><HugeiconsIcon icon={dark ? Sun01Icon : Moon01Icon} size={17} /></Button>;
}

export function LoginHeader() {
  return <header className="cs-login"><Brand /><span className="environment">开发环境</span><Theme /></header>;
}

const pageIcons = {
  '/': DashboardSquare01Icon, '/agents': CodeIcon, '/models': Database01Icon,
  '/channel-instances': Robot01Icon, '/channels': Exchange01Icon,
  '/sessions': File01Icon, '/runs': Clock01Icon, '/audit': Audit01Icon, '/account': ShieldUserIcon, '/accounts': Exchange01Icon,
};

function Navigation({ account, debuggable, history, compact = false, close }: {
  account: Account; debuggable: boolean; history: boolean; compact?: boolean; close?: () => void;
}) {
  const pages = visiblePages(account, debuggable, history);
  return (
    <nav className="cs-nav" aria-label="后台导航">
      {pages.map(({ path, title, group }, index) => {
        const link = <Link to={path} activeOptions={{ exact: true, includeSearch: false }}
          onClick={close} aria-label={title}>
          <HugeiconsIcon icon={pageIcons[path]} size={17} aria-hidden="true" />
          {!compact && <span>{title}</span>}
        </Link>;
        return <div key={path} className={pages[index - 1]?.group && !group ? 'cs-divider' : undefined}>
          {!compact && group && pages[index - 1]?.group !== group &&
            <div className="cs-group">{group}</div>}
          {compact ? <Tooltip.Root>
            <Tooltip.Trigger render={link} />
            <Tooltip.Portal>
              <Tooltip.Positioner side="right" sideOffset={8}>
                <Tooltip.Popup className="cs-tip">{title}</Tooltip.Popup>
              </Tooltip.Positioner>
            </Tooltip.Portal>
          </Tooltip.Root> : link}
        </div>;
      })}
    </nav>
  );
}

function MobileNavigation({ account, debuggable, history }: { account: Account; debuggable: boolean; history: boolean }) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Trigger className="cs-icon cs-mobile" aria-label="打开导航">
        <HugeiconsIcon icon={Menu01Icon} size={20} />
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Backdrop className="cs-backdrop" />
        <Dialog.Popup className="cs-drawer">
          <Dialog.Title className="sr-only">后台导航</Dialog.Title>
          <Brand />
          <Navigation account={account} debuggable={debuggable} history={history} close={() => setOpen(false)} />
          <Dialog.Close className="cs-close">关闭导航</Dialog.Close>
        </Dialog.Popup>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

type MenuProps = { account: Account; devLogin: boolean; logout: () => void };

function PersonalMenu({ account, devLogin, logout }: MenuProps) {
  return (
    <Menu.Root>
      <Menu.Trigger className="cs-user" aria-label={`个人菜单，${roles[account].name}`}>
        <RoleIcon account={account} />
        <span>{roles[account].name}</span>
        <HugeiconsIcon icon={ArrowDown01Icon} size={14} />
      </Menu.Trigger>
      <Menu.Portal>
        <Menu.Positioner className="cs-menu-positioner" sideOffset={8} align="end">
          <Menu.Popup className="cs-menu">
            <div className="cs-menu-name">{roles[account].name} · {account}</div>
            <Menu.Item render={<Link to="/account" />}>我的账号</Menu.Item>
            {devLogin && <Menu.Item render={<Link to="/accounts" />}>切换账号</Menu.Item>}
            <Menu.Item onClick={logout}>退出登录</Menu.Item>
          </Menu.Popup>
        </Menu.Positioner>
      </Menu.Portal>
    </Menu.Root>
  );
}

export function ConsoleShell({ account, debuggable, history, page, devLogin, logout, children }: MenuProps & {
  debuggable: boolean; history: boolean; page: Pick<Page, 'title' | 'group'>; children: ReactNode;
}) {
  const [collapsed, setCollapsed] = useState(() => {
    try { return localStorage.getItem('sidebar-collapsed') === 'true'; }
    catch { return false; }
  });
  const toggleLabel = collapsed ? '展开侧栏' : '折叠侧栏';
  return (
    <div className={collapsed ? 'cs-layout cs-collapsed' : 'cs-layout'}>
      <a className="cs-skip" href="#content" onClick={event => {
        event.preventDefault();
        document.getElementById('content')?.focus();
      }}>跳到正文</a>
      <header className="cs-top">
        <Button className="cs-icon cs-desktop" aria-label={toggleLabel} title={toggleLabel}
          aria-expanded={!collapsed} aria-controls="sidebar" onClick={() => {
            remember('sidebar-collapsed', String(!collapsed));
            setCollapsed(!collapsed);
          }}>
          <HugeiconsIcon icon={SidebarLeft01Icon} size={18} />
        </Button>
        <MobileNavigation account={account} debuggable={debuggable} history={history} />
        <Brand />
        <div className="cs-crumb">
          {page.group && <><span>{page.group}</span><span aria-hidden="true">/</span></>}
          <strong>{page.title}</strong>
        </div>
        <span className="environment">开发环境</span>
        <Theme />
        <PersonalMenu account={account} devLogin={devLogin} logout={logout} />
      </header>
      <aside className="cs-sidebar" id="sidebar">
        <Navigation account={account} debuggable={debuggable} history={history} compact={collapsed} />
      </aside>
      <main className="cs-main" id="content" tabIndex={-1}>{children}</main>
    </div>
  );
}
