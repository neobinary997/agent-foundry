import { useDebugAccess } from './DebugAccess';
import { RequestError } from './RequestError';
import { Button } from '@base-ui/react/button';
import { HugeiconsIcon, type IconSvgElement } from '@hugeicons/react';
import {
  ArrowRight01Icon, Audit01Icon, CodeIcon, Database01Icon, Exchange01Icon, Loading03Icon,
  Refresh01Icon, Robot01Icon, ShieldUserIcon, TestTube01Icon, User02Icon,
} from '@hugeicons/core-free-icons';
import { Link } from '@tanstack/react-router';
import type { Account, Session } from './session';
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
    <div className="w-full max-w-[448px]">
      <h1>{session.account ? '切换账号' : '选择账号登录'}</h1>
      <p className="mt-2 text-sm text-muted-foreground">
        {session.account
          ? `当前账号为 ${session.account}，切换后原会话将退出。`
          : '仅供开发与验收使用，选择模拟账号即可登录。'}
      </p>
      <div className="mt-6 grid gap-2">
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
  return (
    <>
      <h1 className="mb-6">我的账号</h1>
      <div className="flex items-center gap-3">
        <RoleIcon account={account} />
        <div>
          <strong className="block text-base">{roles[account].name}</strong>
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
      <div className="mt-7 flex">
        <Button className="action" onClick={refresh}>
          <HugeiconsIcon icon={Refresh01Icon} size={16} />刷新身份
        </Button>
      </div>
    </>
  );
}

export function Workbench({ account }: { account: Account }) {
  const access = useDebugAccess();
  const manage = account === 'admin' || account === 'developer';
  const pages = visiblePages(account, access.agents.length > 0);
  const channels = pages.some(page => page.path === '/channels');
  return (
    <>
      <h1>工作台</h1>
      <p className="mt-2 text-sm text-muted-foreground">
        {roles[account].name} · <code>{account}</code>
      </p>
      <section className="mt-7" aria-labelledby="workbench-actions">
        <h2 id="workbench-actions" className="mb-3 font-semibold">常用操作</h2>
        {access.error && <RequestError message={access.error} retry={access.retry} />}
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {pages.some(page => page.path === '/agents') && (
            <Link to="/agents" className="account">
              <span className="role-icon developer"><HugeiconsIcon icon={CodeIcon} size={21} /></span>
              <span><strong>{manage ? 'Agent 管理' : 'Agent 试调'}</strong><span className="description">{manage ? '创建 Agent，编辑草稿和查看版本' : '试调已获授权的 Agent 版本'}</span></span>
              <HugeiconsIcon className="arrow" icon={ArrowRight01Icon} size={18} />
            </Link>
          )}
          {pages.some(page => page.path === '/models') && (
            <Link to="/models" className="account">
              <span className="role-icon tester"><HugeiconsIcon icon={Database01Icon} size={21} /></span>
              <span><strong>模型管理</strong><span className="description">配置模型服务和查看版本</span></span>
              <HugeiconsIcon className="arrow" icon={ArrowRight01Icon} size={18} />
            </Link>
          )}
          {channels && (
            <Link to="/channel-instances" className="account">
              <span className="role-icon admin" aria-hidden="true">
                <HugeiconsIcon icon={Robot01Icon} size={21} />
              </span>
              <span>
                <strong>渠道实例</strong>
                <span className="description">配置机器人，查看连接状态</span>
              </span>
              <HugeiconsIcon className="arrow" icon={ArrowRight01Icon} size={18} />
            </Link>
          )}
          {channels && (
            <Link to="/channels" className="account">
              <span className="role-icon mapping-icon" aria-hidden="true">
                <HugeiconsIcon icon={Exchange01Icon} size={21} />
              </span>
              <span>
                <strong>员工映射</strong>
                <span className="description">为飞书用户关联内部员工</span>
              </span>
              <HugeiconsIcon className="arrow" icon={ArrowRight01Icon} size={18} />
            </Link>
          )}
          {pages.some(page => page.path === '/audit') && (
            <Link to="/audit" className="account">
              <span className="role-icon auditor"><HugeiconsIcon icon={Audit01Icon} size={21} /></span>
              <span><strong>审计日志</strong><span className="description">查询授权决定和操作结果</span></span>
              <HugeiconsIcon className="arrow" icon={ArrowRight01Icon} size={18} />
            </Link>
          )}
          <Link to="/account" className="account">
            <RoleIcon account={account} />
            <span>
              <strong>我的账号</strong>
              <span className="description">查看岗位权限，刷新登录身份</span>
            </span>
            <HugeiconsIcon className="arrow" icon={ArrowRight01Icon} size={18} />
          </Link>
        </div>
      </section>
      <section className="mt-7">
        <h2 className="font-semibold">{channels ? '首次配置飞书' : '核对访问权限'}</h2>
        <p className="mt-2 text-sm text-muted-foreground">
          {channels
            ? '先在「渠道实例」中新增飞书机器人，测试连接后，从实例详情进入「员工映射」关联员工。'
            : '在「我的账号」中核对当前身份和岗位权限。如需其他权限，请联系管理员。'}
        </p>
      </section>
    </>
  );
}
