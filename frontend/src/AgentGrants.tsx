import { useEffect, useRef, useState } from 'react';
import { Button } from '@base-ui/react/button';
import createClient from 'openapi-fetch';
import type { components, paths } from './api';
import { RefreshButton } from './ListControls';
import { AdminDialog } from './AdminDialog';
import { RequestError } from './RequestError';
import { roles } from './Accounts';
import './agentGrants.css';

type Schema = components['schemas'];
type Employee = Schema['EmployeeAccess'];
const client = createClient<paths>();

export function AgentGrants(props: { agentId: string; refreshSession: (action: 'current') => void }) {
  return <Grants key={props.agentId} {...props} />;
}

function Grants({ agentId, refreshSession }: { agentId: string; refreshSession: (action: 'current') => void }) {
  const [directory, setDirectory] = useState<Schema['GrantDirectory']>();
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  const [selected, setSelected] = useState<Employee>();
  const [dialogError, setDialogError] = useState('');
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const lifetime = useRef<AbortController | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    lifetime.current = controller;
    setLoading(true); setError('');
    void client.POST('/api/agents/grants', { body: { agent_id: agentId }, signal: controller.signal }).then(result => {
      if (controller.signal.aborted) return;
      if (result.response.status === 401) { refreshSession('current'); return; }
      if (result.response.status === 403) setDirectory(undefined);
      if (result.error) setError('读取授权失败 · 请求 ID ' + result.error.request_id);
      else setDirectory(result.data);
    }).catch(() => { if (!controller.signal.aborted) setError('无法读取授权，请检查网络连接。'); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [agentId, attempt, refreshSession]);
  async function confirm() {
    if (!selected || busy || !lifetime.current) return;
    const signal = lifetime.current.signal;
    setBusy(true); setDialogError('');
    try {
      const body: Schema['ChangeGrant'] = { agent_id: agentId, account: selected.account };
      const result = await (selected.granted
        ? client.POST('/api/agents/revoke', { body, signal })
        : client.POST('/api/agents/grant', { body, signal }));
      if (signal.aborted) return;
      if (result.response.status === 401) { refreshSession('current'); return; }
      if (result.error) { setDialogError('授权变更失败 · 请求 ID ' + result.error.request_id); return; }
      setSelected(undefined);
      setDirectory(result.data);
    } catch { if (!signal.aborted) setDialogError('无法确认变更结果，请关闭后刷新核对。'); }
    finally { if (!signal.aborted) setBusy(false); }
  }
  return <section className="channel-box ag-panel">
    <div className="ag-heading"><h2>员工调试授权</h2>
      <RefreshButton busy={busy || loading} refresh={() => setAttempt(n => n + 1)} />
    </div>
    <p className="ag-note">管理范围 · {directory?.scope ?? '读取中'}　授权对该 Agent 的所有草稿版本生效。</p>
    {error && <RequestError message={error} retry={() => setAttempt(n => n + 1)} />}
    {!directory && !error && <p role="status">正在读取授权…</p>}
    {directory && (directory.employees.length ? <div className="ag-table-wrap">
      <table className="ag-table">
        <thead><tr><th>员工</th><th>调试</th><th>读取本人历史</th><th>操作</th></tr></thead>
        <tbody>{directory.employees.map(employee => <tr key={employee.account}>
          <td><strong>{roles[employee.account].name}</strong><small>{employee.account}</small></td>
          <td>{employee.can_debug ? '允许' : '未授权'}</td>
          <td>{employee.can_read_own_history ? '允许' : '未授权'}</td>
          <td><Button className="action" disabled={busy || loading || !!error} onClick={() => { setDialogError(''); setSelected(employee); }}>
            {employee.granted ? '撤销授权' : '授权'}
          </Button></td>
        </tr>)}</tbody>
      </table>
    </div> : <p className="ag-note">当前范围暂无可授权员工。</p>)}
    {selected && <AdminDialog title={selected.granted ? '确认撤销授权' : '确认授权'} busy={busy}
      cancel={() => setSelected(undefined)}
      description={selected.granted
        ? '撤销该 Agent 的调试授权和对应的本人历史读取授权。普通员工自带的本人历史权限仍然保留。'
        : '授予该 Agent 的调试与本人历史读取权限。普通员工自带本人历史权限。此操作不会发布 Agent。'}>
      <p className="ag-note">员工 · {roles[selected.account].name}（{selected.account}）</p>
      {dialogError && <p role="alert">{dialogError}</p>}
      <div className="admin-footer">
        <Button className="action" disabled={busy} onClick={() => setSelected(undefined)}>取消</Button>
        <Button className={selected.granted ? 'action mapping-danger' : 'action primary'} disabled={busy} onClick={() => void confirm()}>{selected.granted ? '确认撤销' : '确认授权'}</Button>
      </div>
    </AdminDialog>}
  </section>;
}
