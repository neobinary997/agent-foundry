import { useState } from 'react';
import { Link } from '@tanstack/react-router';
import { Dialog } from '@base-ui/react/dialog';
import { Button } from '@base-ui/react/button';
import type { components } from './api';
import { roles } from './Accounts';
import { AdminDialog } from './AdminDialog';
import './targetPanel.css';

type Schema = components['schemas'];

export function TargetPanel({ review, busy, save }: {
  review: Schema['TargetReview']; busy: boolean;
  save: (body: Schema['BindTarget']) => Promise<string | undefined>;
}) {
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<string>();
  const [agent, setAgent] = useState('');
  const [version, setVersion] = useState('');
  const selected = review.agents.find(item => item.agent_id === agent);
  const current = review.agents.find(item => item.agent_id === review.target?.agent_id);
  const unchanged = agent === review.target?.agent_id && Number(version) === review.target?.version;
  function begin() { setError(undefined); setAgent(''); setVersion(''); setOpen(true); }
  async function submit() {
    if (!selected || !version || !selected.versions.includes(Number(version)) || unchanged || busy) return;
    setError(undefined);
    const message = await save({ instance_id: review.instance_id, agent_id: agent, version: Number(version) });
    if (message) setError(message);
    else setOpen(false);
  }
  return <section className="tp-panel channel-box">
    <div className="tp-heading">
      <h2>调试目标</h2>
      <Button className={review.target ? 'action' : 'action primary'} disabled={busy || !review.agents.length} onClick={begin}>{review.target ? '更换目标' : '绑定目标'}</Button>
    </div>
    {!review.agents.length && <p className="tp-note">当前范围内暂无可绑定的草稿。<Link to="/agents">前往 Agent 管理</Link></p>}
    <dl className="tp-facts">
      <div><dt>当前 Agent</dt><dd>{review.target ? <>{current?.name ?? '当前目标不可选'}<small>{review.target.agent_id}</small></> : '未绑定'}</dd></div>
      <div><dt>草稿版本</dt><dd>{review.target ? `版本 ${review.target.version}` : '未选择'}</dd></div>
      <div><dt>管理范围</dt><dd>{review.scope}</dd></div>
    </dl>
    <div className="tp-heading tp-subheading">
      <h2>员工权限</h2>
      <Link className="action" to="/channels" search={{ instance_id: review.instance_id }}>员工映射</Link>
    </div>
    {!review.target && review.employees.length > 0 && <p className="tp-note">绑定后可查看员工对该 Agent 的权限。</p>}
    {!review.employees.length ? <p className="tp-note">暂无员工映射。点击「员工映射」关联员工。</p> :
      <table className="tp-employees" aria-label="映射员工的有效权限">
        <thead><tr><th>内部员工</th><th>飞书 open_id（脱敏）</th><th>调试</th><th>读取本人历史</th></tr></thead>
        <tbody>{review.employees.map((employee, index) => (
          <tr key={index}>
            <td>{roles[employee.account].name} <code>{employee.account}</code></td>
            <td><code>{employee.external_id_hint}</code></td>
            <td data-label="调试">{permission(employee.can_debug)}</td>
            <td data-label="读取本人历史">{permission(employee.can_read_own_history)}</td>
          </tr>
        ))}</tbody>
      </table>}
    {open && <AdminDialog dirty={!!agent || !!version} title={review.target ? '更换目标' : '绑定目标'} busy={busy} cancel={() => setOpen(false)}
      description={review.target
        ? '新会话使用所选版本。同一 Agent 换版后可继续原会话，换到其他 Agent 后不能续接原会话。'
        : '选择 Agent 和草稿版本。绑定不会授予员工调试权限。'}>
      <form className="tp-form" onSubmit={event => { event.preventDefault(); void submit(); }}>
        <label className="channel-field">Agent
          <select required value={agent} disabled={busy} onChange={event => { setAgent(event.target.value); setVersion(''); }}>
            <option value="">请选择 Agent</option>
            {review.agents.map(item => <option key={item.agent_id} value={item.agent_id}>{item.name} · {item.agent_id.slice(0, 8)}</option>)}
          </select>
        </label>
        {selected && <code className="tp-id">{selected.agent_id}</code>}
        <label className="channel-field">草稿版本
          <select required value={version} disabled={busy || !selected} onChange={event => setVersion(event.target.value)}>
            <option value="">请选择版本</option>
            {selected?.versions.map(v => <option key={v} value={v}>版本 {v}</option>)}
          </select>
        </label>
        {error && <p role="alert">{error}</p>}
        <div className="admin-footer">
          <Dialog.Close className="action" disabled={busy}>取消</Dialog.Close>
          <Button type="submit" className="action primary" disabled={busy || !agent || !version || unchanged}>
            {busy ? '保存中…' : review.target ? '确认更换' : '确认绑定'}
          </Button>
        </div>
      </form>
    </AdminDialog>}
  </section>;
}

function permission(value: boolean | null) {
  return <span className={value ? 'iv-status iv-connected' : 'iv-status'}>
    {value === null ? '待绑定' : value ? '允许' : '无权限'}
  </span>;
}
