import { useEffect, useState } from 'react';
import createClient from 'openapi-fetch';
import type { components, paths } from './api';
import { RefreshButton } from './ListControls';
import './accounts.css';
import { useDebugAccess } from './DebugAccess';
import { RequestError } from './RequestError';
import { Button } from '@base-ui/react/button';
import { HugeiconsIcon, type IconSvgElement } from '@hugeicons/react';
import {
  ArrowRight01Icon, Audit01Icon, Clock01Icon, CodeIcon, Database01Icon, Exchange01Icon, File01Icon, Loading03Icon,
  Refresh01Icon, Robot01Icon, ShieldUserIcon, TestTube01Icon, User02Icon,
} from '@hugeicons/core-free-icons';
import { Link } from '@tanstack/react-router';
import type { Account, Session } from './session';
import { channelSummary } from './channelSelection';
import { labels, time } from './historyDisplay';
import { visiblePages } from './navigation';

export const roles = {
  admin: { name: '超级管理员', icon: ShieldUserIcon, description: '管理平台资源、授权与审计' },
  developer: { name: '开发人员', icon: CodeIcon, description: '创建、编辑和调试 Agent' },
  tester: { name: '测试人员', icon: TestTube01Icon, description: '调试获授权的 Agent' },
  user: { name: '普通员工', icon: User02Icon, description: '使用已发布的 Agent' },
  auditor: { name: '审计人员', icon: Audit01Icon, description: '查询系统审计记录' },
} satisfies Record<Account, { name: string; icon: IconSvgElement; description: string }>;

export function RoleIcon({ account }: { account: Account }) {
  return (
    <span className={`role-icon ${account}`} aria-hidden="true">
      <HugeiconsIcon icon={roles[account].icon} size={21} />
    </span>
  );
}

export function AccountPicker({ session, pending, update }: {
  session: Session; pending: Account | 'current' | 'logout' | null; update: (action: Account) => void;
}) {
  return (
    <div className="account-picker">
      <h1>{session.account ? '切换账号' : '选择账号登录'}</h1>
      <p className="mt-2 text-sm text-muted-foreground">
        {session.account
          ? `当前账号为 ${session.account}，切换后原会话将退出。`
          : '仅供开发与验收使用，选择模拟账号即可登录。'}
      </p>
      <div className="account-list">
        {session.accounts.filter(id => id !== session.account).map((id) => (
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
      </div>
    </div>
  );
}

export function AccountDetails({ session, refresh }: { session: Session; refresh: () => void }) {
  const account = session.account;
  if (!account) return null;
  return <section className="profile-page">
    <div className="page-heading">
      <h1>我的账号</h1>
      <Button className="action" onClick={refresh}>
        <HugeiconsIcon icon={Refresh01Icon} size={16} />刷新身份
      </Button>
    </div>
    <div className="profile-section">
      <div className="profile-heading">
        <RoleIcon account={account} />
        <div><strong>{roles[account].name}</strong><code>{account}</code></div>
        <span className="status ml-auto">已登录</span>
      </div>
      <dl className="profile-fields">
        <div><dt>岗位权限</dt><dd>{roles[account].description}</dd></div>
        <div><dt>本次请求 ID</dt><dd><code>{session.request_id}</code></dd></div>
      </dl>
      {session.accounts.length > 0 && <Link className="action w-fit" to="/accounts">
        <HugeiconsIcon icon={Exchange01Icon} size={16} />切换账号
      </Link>}
    </div>
  </section>;
}

const client = createClient<paths>();
type SummaryProps = { refreshSession: (action: 'current') => void };
type SummaryResponse<T> = { response: Response; data?: T; error?: components['schemas']['Error'] };
const getChannels = (signal: AbortSignal) => client.GET('/api/channel-instances', { signal });
const getRecent = (signal: AbortSignal) => client.GET('/api/history/recent', { signal });

function useSummary<T>(load: (signal: AbortSignal) => Promise<SummaryResponse<T>>,
  refreshSession: SummaryProps['refreshSession']) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    void load(signal).then(result => {
      if (signal.aborted) return;
      if (result.response.status === 401) return refreshSession('current');
      if (result.error) setError(result.error.error + ' · 请求 ID ' + result.error.request_id);
      else if (result.data) setData(result.data);
      else setError('未收到摘要，请重试。');
    }).catch(() => {
      if (!signal.aborted) setError('读取失败，请检查网络连接。');
    });
    return () => controller.abort();
  }, [attempt, load, refreshSession]);

  function refresh() { setData(undefined); setError(''); setAttempt(n => n + 1); }
  return { data, error, loading: !data && !error, refresh };
}

function RecentRuns({ refreshSession }: SummaryProps) {
  const { data, error, loading, refresh } = useSummary(getRecent, refreshSession);
  return <section aria-busy={loading}>
    <div className="page-heading"><h2>我的近期执行</h2>
      <RefreshButton busy={loading} refresh={refresh} />
    </div>
    {error && <RequestError message={error} retry={refresh} />}
    {loading && <p role="status">正在读取近期执行…</p>}
    {data && (data.runs.length === 0
      ? <div className="summary-empty">暂无可查看的执行记录</div>
      : <ol className="summary-panel">
          {data.runs.map(run => <li className="summary-run" key={run.run_id}>
            <div><strong>{run.model} · 草稿 v{run.version}</strong> <code title={run.run_id}>#{run.run_id.slice(0, 8)}</code>
              <p>Agent <code>{run.agent_id}</code></p>
            </div>
            <time dateTime={run.queued_at}>{time(run.queued_at)}</time>
            <span>{labels[run.status]}</span>
            <div className="flex gap-2">
              <Link className="action" to="/sessions" search={{ session_id: run.session_id }}>查看会话</Link>
              <Link className="action" to="/runs" search={{ session_id: run.session_id, run_id: run.run_id }}>
                执行详情
              </Link>
            </div>
          </li>)}
        </ol>)}
  </section>;
}

function ChannelSummary({ refreshSession }: SummaryProps) {
  const { data, error, loading, refresh } = useSummary(getChannels, refreshSession);
  const instances = data?.instances;
  const summary = instances && channelSummary(instances);
  return <section className="channel-summary" aria-busy={loading}>
    <div className="page-heading"><h2>渠道连接概况</h2>
      <RefreshButton busy={loading} refresh={refresh} />
    </div>
    {error && <RequestError message={error} retry={refresh} />}
    {!instances && loading && <p role="status">正在读取渠道概况…</p>}
    {instances && summary && (instances.length === 0
      ? <div className="summary-empty">
          <div><strong>尚未配置飞书机器人</strong>
            <p>先新增渠道实例并测试连接，再绑定 Agent 草稿和关联员工。</p>
          </div>
          <Link className="action" to="/channel-instances">前往渠道实例<HugeiconsIcon icon={ArrowRight01Icon} size={16} /></Link>
        </div>
      : <div className="summary-panel">
          <dl className="summary-stats">
            <div><dt>全部实例</dt><dd>{instances.length}</dd></div>
            <div><dt>已启用</dt><dd>{summary.enabled}</dd></div>
            <div><dt>已连接</dt><dd>{summary.connected}</dd></div>
            <div><dt>连接中</dt><dd>{summary.connecting}</dd></div>
            <div><dt>已停用</dt><dd>{summary.disabled}</dd></div>
            <div><dt>失败或重连中</dt><dd>{summary.issues.length}</dd></div>
          </dl>
          {summary.issues.map(item => <Link key={item.instance_id} className="summary-issue"
            to="/channel-instances" search={{ instance_id: item.instance_id }}>
            <span className={'iv-status iv-' + item.status}>{item.status === 'failed' ? '连接失败' : '重连中'}</span>
            <strong>{item.name}</strong><code>{item.application_id}</code>
            <HugeiconsIcon className="arrow" icon={ArrowRight01Icon} size={16} />
          </Link>)}
        </div>)}
  </section>;
}

export function Workbench({ account, refreshSession }: {
  account: Account; refreshSession: (action: 'current') => void;
}) {
  const access = useDebugAccess();
  const manage = account === 'admin' || account === 'developer';
  const pages = visiblePages(account, access.agents.length > 0, access.history);
  const shortcuts = [
    { path: '/agents', icon: CodeIcon, tone: 'developer', description: manage ? '创建 Agent，编辑草稿和查看版本' : '试调已获授权的 Agent 版本' },
    { path: '/models', icon: Database01Icon, tone: 'tester', description: '配置模型服务和测试连接' },
    { path: '/channel-instances', icon: Robot01Icon, tone: 'admin', description: '管理机器人、连接和调试目标' },
    { path: '/channels', icon: Exchange01Icon, tone: 'tester', description: '为飞书用户关联内部员工' },
    { path: '/sessions', icon: File01Icon, tone: 'developer', description: '按会话查看本人消息和草稿版本' },
    { path: '/runs', icon: Clock01Icon, tone: 'tester', description: '核对每轮请求、事件和执行状态' },
    { path: '/audit', icon: Audit01Icon, tone: 'auditor', description: '查询授权决定和操作结果' },
  ] as const;
  return <div className="workbench">
    <div className="page-heading"><h1>工作台</h1></div>
    <section aria-labelledby="workbench-actions">
      <h2 id="workbench-actions">常用操作</h2>
      {access.error && <RequestError message={access.error} retry={access.retry} />}
      {access.loading && <p role="status">正在读取试调权限…</p>}
      <div className="workbench-links">
        {shortcuts.map(item => {
          const page = pages.find(entry => entry.path === item.path);
          if (!page) return null;
          return <Link to={item.path} key={item.path} className="account">
            <span className={'role-icon ' + item.tone}><HugeiconsIcon icon={item.icon} size={18} /></span>
            <span><strong>{page.title}</strong><span className="description">{item.description}</span></span>
            <HugeiconsIcon className="arrow" icon={ArrowRight01Icon} size={16} />
          </Link>;
        })}
        <Link to="/account" className="account">
          <RoleIcon account={account} />
          <span><strong>我的账号</strong><span className="description">{roles[account].name} · <code>{account}</code></span></span>
          <HugeiconsIcon className="arrow" icon={ArrowRight01Icon} size={16} />
        </Link>
      </div>
    </section>
    {pages.some(page => page.path === '/runs') && <RecentRuns key={account} refreshSession={refreshSession} />}
    {account === 'admin' && <ChannelSummary refreshSession={refreshSession} />}
  </div>;
}
