import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import {
  createRootRoute, createRoute, createRouter, Link, Outlet, RouterProvider, useLocation, useNavigate,
} from '@tanstack/react-router';
import './styles.css';
import { DebugAccessContext, useDebugAccessLoader } from './DebugAccess';
import { AccountDetails, AccountPicker, roles, Workbench } from './Accounts';
import { Agents } from './Agents';
import { Audit } from './Audit';
import { History } from './History';
import { Models } from './Models';
import { Channels } from './Channels';
import { ChannelInstances } from './ChannelInstances';
import { channelSearch } from './channelSelection';
import { ConsoleShell, LoginHeader } from './ConsoleShell';
import { agentSearch, historySearch, runSearch, modelSearch, resolvePage } from './navigation';
import { PasswordLogin } from './PasswordLogin';
import { RequestError } from './RequestError';
import { sessionApi, type Account, type Session } from './session';

type Action = Account | 'current' | 'logout';
type Authenticated = {
  session: Session;
  account: Account;
  update: (action: Action) => void;
};

const SessionContext = createContext<Authenticated | null>(null);

function useSession() {
  const state = useContext(SessionContext);
  if (!state) throw new Error('缺少会话上下文');
  return state;
}

function App() {
  const navigate = useNavigate();
  const pathname = useLocation({ select: location => location.pathname });
  const locationKey = useLocation({ select: location => location.href });
  const [session, setSession] = useState<Session>();
  const [pending, setPending] = useState<Action | null>('current');
  const [error, setError] = useState<{ action: Action; message: string }>();
  const inFlight = useRef<Action | null>(null);

  const update = useCallback(async (action: Action, password?: string) => {
    if (inFlight.current) return;
    inFlight.current = action;
    setPending(action);
    setError(undefined);
    // 换号和退出开始时即卸载原页面，网络失败也不能恢复旧身份。
    setSession(old => old?.account ? { ...old, account: null } : old);
    try {
      const result = await (action === 'current' ? sessionApi.current()
        : action === 'logout' ? sessionApi.logout() : sessionApi.login(action, password));
      if (result.error) {
        const reason = password !== undefined && result.response.status === 401
          ? '账号或密码错误' : result.error.error;
        setError({ action, message: `${reason}，请重试。请求 ID ${result.error.request_id}` });
      } else {
        if (action !== 'current') await navigate({ to: '/', replace: true });
        setSession(result.data);
      }
    } catch {
      setError({ action, message: '无法连接开发后台，请确认服务已启动后重试。' });
    } finally {
      inFlight.current = null;
      setPending(null);
    }
  }, [navigate]);

  useEffect(() => {
    void update('current');
    function restore(event: PageTransitionEvent) {
      if (event.persisted) void update('current');
    }
    window.addEventListener('pageshow', restore);
    return () => window.removeEventListener('pageshow', restore);
  }, [update]);

  const account = session?.account;
  const debugAccess = useDebugAccessLoader(account, locationKey, update);
  const debuggable = debugAccess.agents.length > 0;
  const devLogin = !!session?.accounts.length;
  const detailKey = useLocation({ select: ({ search }) =>
    Object.hasOwn(search, 'instance_id') ? 'instance'
      : Object.hasOwn(search, 'agent_id') || Object.hasOwn(search, 'version') ? 'agent'
      : Object.hasOwn(search, 'resource_id') || Object.hasOwn(search, 'revision') ? 'model' : 'list',
  });
  const current = account && resolvePage(pathname, account, devLogin, debuggable, debugAccess.history);
  const detail = current?.path === '/channel-instances' && detailKey === 'instance' ? '实例详情'
    : current?.path === '/agents' && detailKey === 'agent' && (account === 'admin' || account === 'developer') ? '草稿详情'
    : current?.path === '/models' && detailKey === 'model' ? '模型服务详情'
    : undefined;
  const page = current && detail ? { ...current, title: detail, group: current.title } : current;
  const title = account ? page?.title ?? '页面不可用' : devLogin ? '选择账号登录' : '账号登录';
  useEffect(() => { document.title = `${title} · AgentFoundry`; }, [title]);

  if (!session || !account) {
    return (
      <>
        <LoginHeader />
        <main className="flex flex-1 items-center justify-center px-4 pt-4 pb-16">
          <section className="panel w-full max-w-[448px]" aria-busy={pending !== null}>
            {!session ? pending && <p role="status">正在读取登录方式…</p> : devLogin
              ? <AccountPicker session={session} pending={pending} update={update} />
              : <PasswordLogin pending={!!pending} login={update} />}
            {error && (error.action === 'current' || error.action === 'logout' || devLogin
              ? <RequestError message={error.message} retry={() => update(error.action)} />
              : <p className="mt-4" role="alert">{error.message}</p>)}
          </section>
        </main>
      </>
    );
  }
  return (
    <DebugAccessContext.Provider value={debugAccess}>
      <SessionContext.Provider value={{ session, account, update }}>
        <ConsoleShell account={account} debuggable={debuggable} history={debugAccess.history} devLogin={devLogin} page={page ?? { title }} logout={() => update('logout')}>
          {['/agents', '/sessions', '/runs'].includes(pathname) && debugAccess.loading ? <p role="status">正在读取访问权限…</p>
            : ['/agents', '/sessions', '/runs'].includes(pathname) && debugAccess.error ? <RequestError message={debugAccess.error} retry={debugAccess.retry} />
            : page ? <Outlet /> : (
            <>
              <h1>页面不可用</h1>
              <p className="my-4" role="alert">页面不存在或当前账号无权访问。</p>
              <Link className="action w-fit" to="/">返回工作台</Link>
            </>
          )}
        </ConsoleShell>
      </SessionContext.Provider>
    </DebugAccessContext.Provider>
  );
}

function Home() {
  const { account, update } = useSession();
  return <Workbench account={account} refreshSession={update} />;
}

function Profile() {
  const { session, update } = useSession();
  return <AccountDetails session={session} refresh={() => update('current')} />;
}

function SwitchAccount() {
  const { session, update } = useSession();
  return <AccountPicker session={session} pending={null} update={update} />;
}

function AgentPage() {
  const { account, update } = useSession();
  return <Agents account={account} refreshSession={update} />;
}

function HistoryPage({ mode }: { mode: 'sessions' | 'runs' }) {
  const { account, update } = useSession();
  return <History key={account} mode={mode} refreshSession={update} />;
}

function AuditPage() {
  const { account, update } = useSession();
  return <Audit key={account} refreshSession={update} />;
}

function ModelPage() {
  return <Models refreshSession={useSession().update} />;
}

function InstancePage() {
  const { update } = useSession();
  return <ChannelInstances refreshSession={update} />;
}

function ChannelPage() {
  const { update } = useSession();
  return <Channels roles={roles} refreshSession={update} />;
}

const root = createRootRoute({ component: App, notFoundComponent: () => null });
const routeTree = root.addChildren([
  createRoute({ getParentRoute: () => root, path: '/', component: Home }),
  createRoute({ getParentRoute: () => root, path: '/account', component: Profile }),
  createRoute({ getParentRoute: () => root, path: '/accounts', component: SwitchAccount }),
  createRoute({ getParentRoute: () => root, path: '/agents', validateSearch: agentSearch, component: AgentPage }),
  createRoute({ getParentRoute: () => root, path: '/sessions', validateSearch: historySearch, component: () => <HistoryPage mode="sessions" /> }),
  createRoute({ getParentRoute: () => root, path: '/runs', validateSearch: runSearch, component: () => <HistoryPage mode="runs" /> }),
  createRoute({ getParentRoute: () => root, path: '/audit', component: AuditPage }),
  createRoute({ getParentRoute: () => root, path: '/models', validateSearch: modelSearch, component: ModelPage }),
  createRoute({ getParentRoute: () => root, path: '/channel-instances', validateSearch: channelSearch, component: InstancePage }),
  createRoute({ getParentRoute: () => root, path: '/channels', validateSearch: channelSearch, component: ChannelPage }),
]);
const router = createRouter({ routeTree });

declare module '@tanstack/react-router' {
  interface Register { router: typeof router }
}

createRoot(document.getElementById('root')!).render(<RouterProvider router={router} />);
