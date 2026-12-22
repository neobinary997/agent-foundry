import { createContext, useContext, useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { Button } from '@base-ui/react/button';
import { HugeiconsIcon, type IconSvgElement } from '@hugeicons/react';
import {
  ArrowRight01Icon, Audit01Icon, CodeIcon, Loading03Icon, Logout01Icon,
  Moon01Icon, Refresh01Icon, ShieldUserIcon, Sun01Icon, TestTube01Icon, User02Icon,
} from '@hugeicons/core-free-icons';
import { sessionApi, type Account, type Session } from './session';
import {
  createRootRoute, createRoute, createRouter, Link, Outlet, RouterProvider, useLocation, useNavigate,
} from '@tanstack/react-router';
import { RequestError } from './RequestError';
import { Channels } from './Channels';
import './styles.css';

const roles = {
  admin: { name: '超级管理员', icon: ShieldUserIcon, description: '管理平台资源、授权与审计' },
  developer: { name: '开发人员', icon: CodeIcon, description: '创建、编辑和调试 Agent' },
  tester: { name: '测试人员', icon: TestTube01Icon, description: '调试获授权的 Agent' },
  user: { name: '普通员工', icon: User02Icon, description: '使用已发布的 Agent' },
  auditor: { name: '审计人员', icon: Audit01Icon, description: '查询系统审计记录' },
} satisfies Record<Account, { name: string; icon: IconSvgElement; description: string }>;

function Header() {
  const [dark, setDark] = useState(document.documentElement.classList.contains('dark'));
  const label = dark ? '切换到浅色模式' : '切换到深色模式';
  function toggle() {
    document.documentElement.classList.toggle('dark', !dark);
    localStorage.setItem('theme', dark ? 'light' : 'dark');
    setDark(!dark);
  }
  return (
    <header className="flex items-center gap-3 px-4 py-4 sm:px-8 sm:py-6">
      <svg width="32" height="32" viewBox="0 0 32 32" aria-hidden="true">
        <rect width="32" height="32" rx="9" fill="var(--primary)" />
        <path fill="white" d="M16 5 27 11 16 17 5 11Z" />
        <path fill="white" opacity=".74" d="m5 16 3.5-2 7.5 4 7.5-4 3.5 2-11 6z" />
        <path fill="white" opacity=".48" d="m5 21 3.5-2 7.5 4 7.5-4 3.5 2-11 6z" />
      </svg>
      <span className="text-lg font-semibold tracking-tight">AgentFoundry</span>
      <span className="environment">开发环境</span>
      <Button className="theme ml-auto" title={label} aria-label={label} onClick={toggle}>
        <HugeiconsIcon icon={dark ? Sun01Icon : Moon01Icon} size={18} />
      </Button>
    </header>
  );
}

function RoleIcon({ account }: { account: Account }) {
  return (
    <span className={`role-icon ${account}`} aria-hidden="true">
      <HugeiconsIcon icon={roles[account].icon} size={21} />
    </span>
  );
}

type Action = Account | 'current' | 'logout';

type SessionState = {
  session: Session | undefined;
  pending: Action | null;
  update: (action: Action) => Promise<void>;
};

const SessionContext = createContext<SessionState | null>(null);

function useSession() {
  const state = useContext(SessionContext);
  if (!state) throw new Error('缺少会话上下文');
  return state;
}

function App() {
  const navigate = useNavigate();
  const channelPage = useLocation({ select: location => location.pathname === '/channels' });
  const [session, setSession] = useState<Session>();
  const [pending, setPending] = useState<Action | null>('current');
  const [error, setError] = useState<{ action: Action; message: string }>();

  async function update(action: Action) {
    setPending(action);
    setError(undefined);
    try {
      const result = await (action === 'current' ? sessionApi.current()
        : action === 'logout' ? sessionApi.logout() : sessionApi.login(action));
      if (result.error) {
        setError({ action, message: `${result.error.error}，请重试。请求 ID ${result.error.request_id}` });
      } else {
        setSession(result.data);
        if (action !== 'current') await navigate({ to: '/', replace: true });
      }
    } catch {
      setError({ action, message: '无法连接开发后台，请确认服务已启动后重试。' });
    } finally {
      setPending(null);
    }
  }

  useEffect(() => { void update('current'); }, []);
  return (
    <SessionContext.Provider value={{ session, pending, update }}>
      <Header />
      <main className="flex flex-1 items-center justify-center px-4 pt-4 pb-16">
        <section className={session?.account === 'admin' && channelPage ? "panel w-full max-w-4xl" : "panel w-full max-w-[448px]"} aria-busy={pending !== null}>
          {session?.account ? (
            <>
              <nav aria-label="后台导航" className="mb-6 flex flex-wrap gap-1">
                <Link to="/" activeOptions={{ exact: true }}>我的账号</Link>
                <Link to="/accounts">切换账号</Link>
                {session.account === 'admin' && <Link to="/channels">渠道管理</Link>}
              </nav>
              <Outlet />
            </>
          ) : <AccountPicker />}
          {error && <RequestError message={error.message} retry={() => update(error.action)} />}
        </section>
      </main>
    </SessionContext.Provider>
  );
}

function AccountDetails() {
  const { session, update, pending } = useSession();
  const account = session?.account;
  if (!account) return null;
  return (
    <>
      <div className="flex items-center gap-3">
        <RoleIcon account={account} />
        <div>
          <h1>{roles[account].name}</h1>
          <code>{account}</code>
        </div>
        <span className="status ml-auto">已登录</span>
      </div>
      <dl className="mt-7">
        <dt>岗位权限</dt>
        <dd>{roles[account].description}</dd>
        <dt>本次请求 ID</dt>
        <dd><code>{session.request_id}</code></dd>
      </dl>
      <div className="mt-7 flex justify-end gap-3">
        <Button className="action" onClick={() => update('current')} disabled={!!pending}>
          <HugeiconsIcon icon={Refresh01Icon} size={16} />刷新身份
        </Button>
        <Button className="action primary" onClick={() => update('logout')} disabled={!!pending}>
          <HugeiconsIcon icon={Logout01Icon} size={16} />退出登录
        </Button>
      </div>
    </>
  );
}

function AccountPicker() {
  const { session, update, pending } = useSession();
  return (
    <>
      <h1>{session?.account ? '切换开发账号' : '选择账号登录'}</h1>
      <p className="mt-2 text-sm text-muted-foreground">
        {session?.account
          ? `当前账号为 ${session.account}，切换后原会话将退出。`
          : '仅供开发与验收使用，选择模拟账号即可登录。'}
      </p>
      <div className="mt-6 grid gap-2">
        {session?.accounts.filter(id => id !== session.account).map((id) => (
          <Button key={id} className="account" disabled={!!pending} onClick={() => update(id)}>
            <RoleIcon account={id} />
            <span className="min-w-0">
              <span className="flex flex-wrap items-baseline gap-x-2">
                <strong className="font-semibold">{roles[id].name}</strong>
                <code>{id}</code>
              </span>
              <span className="description">{roles[id].description}</span>
            </span>
            <HugeiconsIcon className={pending === id ? 'spinner' : 'arrow'}
              icon={pending === id ? Loading03Icon : ArrowRight01Icon} size={18} />
          </Button>
        ))}
        {!session && pending && Array.from({ length: 5 }, (_, index) =>
          <div className="skeleton" key={index} />)}
      </div>
    </>
  );
}

function ChannelPage() {
  const { session } = useSession();
  return session?.account === 'admin' ? <Channels roles={roles} /> : <p role="alert">仅超级管理员可访问渠道管理。</p>;
}

const root = createRootRoute({ component: App, notFoundComponent: () => <p>页面不存在，请返回我的账号。</p> });
const routeTree = root.addChildren([
  createRoute({ getParentRoute: () => root, path: '/', component: AccountDetails }),
  createRoute({ getParentRoute: () => root, path: '/accounts', component: AccountPicker }),
  createRoute({ getParentRoute: () => root, path: '/channels', component: ChannelPage }),
]);
const router = createRouter({ routeTree });

declare module '@tanstack/react-router' {
  interface Register { router: typeof router }
}

createRoot(document.getElementById('root')!).render(<RouterProvider router={router} />);
