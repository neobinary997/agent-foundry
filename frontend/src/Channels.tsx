import { useEffect, useState, type ReactNode } from 'react';
import { Link, useNavigate, useSearch } from '@tanstack/react-router';
import { Button } from '@base-ui/react/button';
import { HugeiconsIcon } from '@hugeicons/react';
import { Add01Icon } from '@hugeicons/core-free-icons';
import createClient, { type Middleware } from 'openapi-fetch';
import type { components, paths } from './api';
import { selectedInstance } from './channelSelection';
import { MappingList } from './MappingList';
import { MappingDialog, type MappingChange, type MappingSelection } from './MappingForms';
import { ListLoading, RefreshButton } from './ListControls';
import { RequestError } from './RequestError';

type Schema = components['schemas'];
type Account = Schema['Account'];
type Roles = Record<Account, { name: string }>;
const client = createClient<paths>();

function errorMessage(error: Schema['Error']) {
  return `${error.error} · 请求 ID ${error.request_id}`;
}

export function Channels({ roles, refreshSession }: {
  roles: Roles; refreshSession: (action: 'current') => void;
}) {
  const navigate = useNavigate({ from: '/channels' });
  const { instance_id } = useSearch({ from: '/channels' });
  const [directory, setDirectory] = useState<Schema['ChannelDirectory']>();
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
    const controller = new AbortController();
    const { signal } = controller;
    void client.GET('/api/channels', { signal }).then(result => {
      if (signal.aborted) return;
      if (result.response.status === 401 || result.response.status === 403) setDirectory(undefined);
      if (result.error) setError(errorMessage(result.error));
      else setDirectory(result.data);
    }).catch(() => { if (!signal.aborted) setError('无法读取渠道实例，请检查网络连接。'); });
    return () => controller.abort();
  }, [attempt]);

  const instance = directory && selectedInstance(directory.instances, instance_id);
  const context = directory && directory.instances.length > 0 && (
    <div className="mapping-context">
      <label className="channel-field">渠道实例
        <select value={instance?.instance_id ?? ''} onChange={event => {
          void navigate({ search: { instance_id: event.target.value } });
        }}>
          {!instance && <option value="" disabled>请选择可用实例</option>}
          {directory.instances.map(item => (
            <option key={item.instance_id} value={item.instance_id}>
              {item.name} · {item.application_id}
            </option>
          ))}
        </select>
      </label>
      {instance ? (
        <dl className="channel-meta">
          <div><dt>实例 ID</dt><dd><code>{instance.instance_id}</code></dd></div>
          <div><dt>管理范围</dt><dd>{directory.scope}</dd></div>
        </dl>
      ) : <p role="alert">该实例不存在或无权访问，请重新选择渠道实例。</p>}
      {instance && <Link className="action" to="/channel-instances"
        search={{ instance_id: instance.instance_id }}>返回实例详情</Link>}
    </div>
  );
  return (
    <section className="console-page">
      {!instance && <div className="page-heading"><h1>员工映射</h1></div>}
      {error && <RequestError message={error} retry={() => { setError(''); setAttempt(n => n + 1); }} />}
      {!directory && !error && <ListLoading>正在读取渠道实例…</ListLoading>}
      {directory && (directory.instances.length === 0
        ? <div className="list-empty">
          <p role="status">暂无渠道实例。请先新增实例，再关联员工。</p>
          <Link className="action mt-4 w-fit" to="/channel-instances">前往渠道实例</Link>
        </div>
        : instance ? <MappingPanel key={instance.instance_id} instance={instance}
            accounts={directory.accounts} roles={roles} context={context} /> : context)}
    </section>
  );
}

function MappingPanel({ instance, accounts, roles, context }: {
  context: ReactNode;
  instance: Schema['ChannelOption']; accounts: Account[]; roles: Roles;
}) {
  const { instance_id } = instance;
  const [mappings, setMappings] = useState<Schema['EmployeeMapping'][]>();
  const [readError, setReadError] = useState('');
  const [writeError, setWriteError] = useState('');
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState('');
  const [selection, setSelection] = useState<MappingSelection>();
  const [attempt, setAttempt] = useState(0);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    void client.POST('/api/channel-mappings/list', { body: { instance_id }, signal }).then(result => {
      if (signal.aborted) return;
      if (result.response.status === 401 || result.response.status === 403) setMappings(undefined);
      if (result.error) setReadError(errorMessage(result.error));
      else setMappings(result.data.mappings);
    }).catch(() => { if (!signal.aborted) setReadError('无法读取映射，请检查网络连接。'); })
      .finally(() => { if (!signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [instance_id, attempt]);

  function reload(message = '') {
    setSelection(undefined);
    setWriteError('');
    setReadError('');
    setNotice(message);
    setLoading(true);
    setAttempt(n => n + 1);
  }

  async function save(change: MappingChange) {
    if (saving || !mappings) return;
    setSaving(true);
    setNotice('');
    setWriteError('');
    try {
      const result = await writeMapping(instance_id, change);
      if (result.error) {
        // 编辑或解绑冲突后，必须重读原员工；新增冲突则保留表单供修正。
        if (result.response.status === 403) { setSelection(undefined); setMappings(undefined); }
        if (result.response.status === 409 && change.mode !== 'bind') {
          setSelection(undefined);
          setMappings(undefined);
          setLoading(true);
          setAttempt(n => n + 1);
        }
        setWriteError(errorMessage(result.error));
        return;
      }
      const message = { bind: '新增成功', change: '修改成功', unbind: '解绑成功' }[change.mode];
      setMappings(undefined);
      reload(`${message} · 请求 ID ${result.data.request_id}`);
    } catch {
      setWriteError('无法确认操作结果，请取消后刷新列表核对。');
    } finally {
      setSaving(false);
    }
  }

  function open(selection: MappingSelection) {
    setNotice('');
    setWriteError('');
    setSelection(selection);
  }

  const conflict = writeError && !selection;
  const busy = saving || loading || !mappings;
  return (
    <section className="mapping-panel" aria-label="员工映射列表">
      <div className="page-heading">
        <h1>员工映射</h1>
        <Button className="action primary" disabled={busy} onClick={() => open({ mode: 'bind' })}>
          <HugeiconsIcon icon={Add01Icon} size={16} />新增映射
        </Button>
      </div>
      <div className="mapping-tools">
        {context}
        <RefreshButton busy={loading || saving} refresh={() => reload()} />
      </div>
      {notice && <p role="status" className="channel-note">{notice}</p>}
      {conflict && <RequestError message={writeError} retry={() => reload()} retryLabel="刷新列表" />}
      {readError && <RequestError message={mappings ? '刷新失败，仍显示上次结果。' + readError : readError} retry={() => reload()} />}
      {!readError && !conflict && !mappings &&
        <ListLoading>正在读取员工映射…</ListLoading>}
      {mappings && <MappingList mappings={mappings} roles={roles} busy={busy}
        select={(mode, mapping) => open({ mode, mapping })} />}
      {selection && <MappingDialog instance={instance} accounts={accounts} roles={roles}
        selection={selection} busy={saving} error={writeError} save={save}
        cancel={() => { setSelection(undefined); setWriteError(''); }} />}
    </section>
  );
}

function writeMapping(instance_id: string, change: MappingChange) {
  switch (change.mode) {
    case 'bind':
      return client.POST('/api/channel-mappings/bind', {
        body: { instance_id, external_id: change.external_id, account: change.account },
      });
    case 'change':
      return client.POST('/api/channel-mappings/change', {
        body: { instance_id, mapping_id: change.mapping_id, account: change.account },
      });
    case 'unbind':
      return client.POST('/api/channel-mappings/unbind', {
        body: { instance_id, mapping_id: change.mapping_id },
      });
  }
}
