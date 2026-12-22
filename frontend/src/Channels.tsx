import { useEffect, useState } from 'react';
import { Button } from '@base-ui/react/button';
import createClient, { type Middleware } from 'openapi-fetch';
import type { components, paths } from './api';

type Schema = components['schemas'];
type Account = Schema['Account'];
type Mapping = Schema['EmployeeMapping'];
const client = createClient<paths>();
type Roles = Record<Account, { name: string }>;

function errorMessage(error: { error: string; request_id: string }) {
  return `${error.error} · 请求 ID ${error.request_id}`;
}

export function Channels({ roles, refreshSession }: {
  roles: Roles; refreshSession: (action: 'current') => void;
}) {
  const [directory, setDirectory] = useState<Schema['ChannelDirectory']>();
  const [instance, setInstance] = useState('');
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let active = true;
    const auth: Middleware = {
      onResponse({ response }) {
        if (active && response.status === 401) refreshSession('current');
      },
    };
    client.use(auth);
    return () => {
      active = false;
      client.eject(auth);
    };
  }, [refreshSession]);
  useEffect(() => {
    let active = true;
    void client.GET('/api/channels').then(result => {
      if (!active) return;
      if (result.error) setError(errorMessage(result.error));
      else {
        setDirectory(result.data);
        setInstance(result.data.instances[0]?.instance_id ?? '');
      }
    }).catch(() => { if (active) setError('无法连接开发后台。'); });
    return () => { active = false; };
  }, [attempt]);
  return (
    <div>
      <h1>员工映射</h1>
      <p className="channel-description">按渠道实例维护飞书用户与已有员工的对应关系。</p>
      {error && <div role="alert">{error} <Button className="action" onClick={() => {
        setError(''); setDirectory(undefined); setAttempt(n => n + 1);
      }}>重试</Button></div>}
      {!directory && !error && <p className="channel-description">正在读取渠道实例…</p>}
      {directory && (directory.instances.length === 0
        ? <div className="channel-note">暂无已保存的渠道实例。请先保存渠道实例，再登记员工映射。</div>
        : <>
          <label className="channel-field">渠道实例
            <select value={instance} onChange={event => setInstance(event.target.value)}>
              {directory.instances.map(item => <option key={item.instance_id} value={item.instance_id}>
                {item.name} · {item.channel} · {item.application_id}
              </option>)}
            </select>
          </label>
          <MappingPanel key={instance} instance={instance} accounts={directory.accounts} scope={directory.scope} roles={roles} />
        </>)}
    </div>
  );
}

function MappingPanel({ instance, accounts, scope, roles }: {
  instance: string; accounts: Account[]; scope: string; roles: Roles;
}) {
  const [mappings, setMappings] = useState<Mapping[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [external, setExternal] = useState('');
  const [account, setAccount] = useState<Account | ''>('');
  const [selection, setSelection] = useState<Mapping>();
  const [target, setTarget] = useState<Account | ''>('');
  const [mode, setMode] = useState<'change' | 'unbind'>();
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let active = true;
    void client.POST('/api/channel-mappings/list', { body: { instance_id: instance } }).then(result => {
      if (!active) return;
      if (result.error) setError(errorMessage(result.error));
      else setMappings(result.data.mappings);
      setLoading(false);
    }).catch(() => {
      if (active) { setError('无法连接开发后台。'); setLoading(false); }
    });
    return () => { active = false; };
  }, [instance, attempt]);

  function reload() {
    setSelection(undefined); setMode(undefined);
    setLoading(true); setError(''); setAttempt(n => n + 1);
  }
  async function submit(action: 'bind' | 'change' | 'unbind') {
    if (loading) return;
    const request = action === 'bind'
      ? account && external.trim() && client.POST('/api/channel-mappings/bind', {
          body: { instance_id: instance, external_id: external.trim(), account },
        })
      : selection && (action === 'change'
        ? target && client.POST('/api/channel-mappings/change', {
            body: { instance_id: instance, mapping_id: selection.mapping_id, account: target },
          })
        : client.POST('/api/channel-mappings/unbind', {
            body: { instance_id: instance, mapping_id: selection.mapping_id },
          }));
    if (!request) return;
    setLoading(true); setError(''); setNotice('');
    try {
      const result = await request;
      if (result.error) {
        setError(errorMessage(result.error));
        setLoading(false);
        return;
      }
      const message = { bind: '映射已登记', change: '映射已更正', unbind: '映射已解除' }[action];
      setNotice(`${message} · 请求 ID ${result.data.request_id}`);
      if (action === 'bind') { setExternal(''); setAccount(''); }
      reload();
    } catch {
      setError('无法连接开发后台，请刷新列表核对操作结果。');
      setLoading(false);
    }
  }
  return (
    <>
      <p className="channel-description">管理范围 · {scope}</p>
      {error && <div role="alert">{error} <Button className="action" onClick={reload} disabled={loading}>刷新列表</Button></div>}
      {notice && <p role="status" className="channel-note">{notice}</p>}
      <form className="channel-box" onSubmit={event => { event.preventDefault(); void submit('bind'); }}>
        <h2>登记映射</h2>
        <div className="grid gap-x-4 sm:grid-cols-2">
        <label className="channel-field">已核实的飞书 open_id
          <input required value={external} onChange={event => setExternal(event.target.value)} autoComplete="off" />
        </label>
        <label className="channel-field">已有员工
          <select required value={account} onChange={event => setAccount(event.target.value as Account | '')}>
            <option value="">请选择员工</option>
            {accounts.map(id => <option key={id} value={id}>{roles[id].name} · {id}</option>)}
          </select>
        </label>
        </div>
        <Button type="submit" className="action primary" disabled={loading}>登记映射</Button>
      </form>
      <div className="channel-box">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2>已登记映射</h2>
          <Button className="action" disabled={loading} onClick={reload}>刷新列表</Button>
        </div>
        {loading && <p className="channel-description">正在处理…</p>}
        {!loading && mappings.length === 0 && <p className="channel-description">此实例暂无员工映射。</p>}
        {mappings.map(mapping => (
          <div className="mapping-row" key={mapping.mapping_id}>
            <div><strong>{mapping.external_id_hint}</strong><p className="channel-description">{roles[mapping.account].name} · {mapping.account}</p></div>
            <div className="flex flex-wrap gap-2">
              <Button className="action" disabled={loading} onClick={() => {
                setSelection(mapping); setTarget(mapping.account); setMode('change');
              }}>更正</Button>
              <Button className="action" disabled={loading} onClick={() => {
                setSelection(mapping); setMode('unbind');
              }}>解绑</Button>
            </div>
          </div>
        ))}
        {mode && selection && <div className="channel-note">
          <h2>{mode === 'change' ? '确认更正映射' : '确认解除映射'}</h2>
          <p>{selection.external_id_hint} · 当前员工 {roles[selection.account].name} · {selection.account}</p>
          {mode === 'change' && <label className="channel-field">目标员工
            <select value={target} onChange={event => setTarget(event.target.value as Account)}>
              {accounts.map(id => <option key={id} value={id}>{roles[id].name} · {id}</option>)}
            </select>
          </label>}
          <div className="mt-3 flex flex-wrap gap-2">
            <Button className="action primary" disabled={loading || (mode === 'change' && target === selection.account)} onClick={() => void submit(mode)}>确认{mode === 'change' ? '更正' : '解绑'}</Button>
            <Button className="action" disabled={loading} onClick={() => setMode(undefined)}>取消</Button>
          </div>
        </div>}
      </div>
    </>
  );
}
