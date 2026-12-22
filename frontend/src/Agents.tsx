import { useEffect, useRef, useState, type FormEvent } from 'react';
import { Button } from '@base-ui/react/button';
import { Link, useNavigate, useSearch } from '@tanstack/react-router';
import { HugeiconsIcon } from '@hugeicons/react';
import { Add01Icon, Refresh01Icon, Search01Icon } from '@hugeicons/core-free-icons';
import createClient from 'openapi-fetch';
import type { components, paths } from './api';
import type { Account } from './session';
import { AdminDialog } from './AdminDialog';
import { RequestError } from './RequestError';
import { AgentGrants } from './AgentGrants';
import { AgentDebug } from './AgentDebug';
import { useDebugAccess } from './DebugAccess';
import './agents.css';

type Schema = components['schemas'];
type DraftResult = Schema['DraftResult'];
const client = createClient<paths>();

function message(error: Schema['Error']) {
  return `${error.error} · 请求 ID ${error.request_id}`;
}

export function Agents(props: { account: Account; refreshSession: (action: 'current') => void }) {
  if (props.account !== 'admin' && props.account !== 'developer') {
    return <DebugWorkspace key={props.account} refreshSession={props.refreshSession} />;
  }
  return <AgentWorkspace key={props.account} account={props.account} refreshSession={props.refreshSession} />;
}

function AgentWorkspace({ account, refreshSession }: { account: Account; refreshSession: (action: 'current') => void }) {
  const [debug, setDebug] = useState<{ agent: Schema['AgentSummary']; version?: number }>();
  const search = useSearch({ from: '/agents' });
  const navigate = useNavigate();
  const active = useRef(true);
  const [catalog, setCatalog] = useState<Schema['AgentCatalog']>();
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  const [query, setQuery] = useState('');
  const [creating, setCreating] = useState(false);
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const [createError, setCreateError] = useState('');

  useEffect(() => {
    active.current = true;
    let current = true;
    void client.GET('/api/agents').then(result => {
      if (!current) return;
      if (result.response.status === 401) refreshSession('current');
      if (result.response.status === 403 || result.response.status === 401) setCatalog(undefined);
      if (result.error) setError(message(result.error));
      else setCatalog(result.data);
    }).catch(() => { if (current) setError('无法连接开发后台。'); });
    return () => { current = false; active.current = false; };
  }, [attempt, refreshSession]);

  function reload() { setError(''); setAttempt(n => n + 1); }

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || !name.trim()) return;
    setBusy(true); setCreateError('');
    try {
      const result = await client.POST('/api/agents', { body: { name: name.trim() } });
      if (!active.current) return;
      if (result.response.status === 401) refreshSession('current');
      if (result.error) setCreateError(message(result.error));
      else {
        setCreating(false); setName(''); reload();
        await navigate({ to: '/agents', search: { agent_id: result.data.agent_id, version: 1 } });
      }
    } catch { if (active.current) setCreateError('无法连接开发后台，请刷新列表核对结果。'); }
    finally { if (active.current) setBusy(false); }
  }

  if (Object.hasOwn(search, 'agent_id') || Object.hasOwn(search, 'version')) {
    if (!search.agent_id || !Number.isSafeInteger(search.version) || !search.version || search.version < 1) {
      return <section className="agents-page">
        <p role="alert">草稿地址无效，请从 Agent 列表选择版本。</p>
        <Link className="action w-fit" to="/agents" search={{}}>返回 Agent 列表</Link>
      </section>;
    }
    return <><DraftEditor key={`${search.agent_id}:${search.version}`} agentId={search.agent_id}
      version={search.version} account={account} refreshSession={refreshSession} updated={reload}
      openDebug={(agent, version) => setDebug({ agent, version })} />
      {debug && <AgentDebug agent={debug.agent} initialVersion={debug.version} refreshSession={refreshSession} close={() => setDebug(undefined)} />}
    </>;
  }

  const filtered = catalog?.agents.filter(agent =>
    [agent.name, agent.agent_id].some(value => value.toLowerCase().includes(query.trim().toLowerCase()))) ?? [];
  return <section className="agents-page">
    <h1>Agent 管理</h1>
    <div className="agents-toolbar">
      <Button className="action primary" onClick={() => { setCreating(true); setCreateError(''); }}>
        <HugeiconsIcon icon={Add01Icon} size={16} />新增 Agent
      </Button>
      <div className="agents-filters">
        <label className="agents-search"><HugeiconsIcon icon={Search01Icon} size={16} />
          <input type="search" aria-label="搜索 Agent" placeholder="搜索名称或 ID" value={query} onChange={e => setQuery(e.target.value)} />
        </label>
        <Button className="action" onClick={reload}><HugeiconsIcon icon={Refresh01Icon} size={16} />刷新</Button>
      </div>
    </div>
    {error && <RequestError message={error} retry={reload} />}
    {!catalog && !error && <p role="status">正在读取 Agent…</p>}
    {catalog && <div className="agents-table">
      <div className="agents-table-head"><span>Agent</span><span>草稿版本</span><span>操作</span></div>
      {filtered.map(agent => <div className="agents-row" key={agent.agent_id}>
        <div><strong>{agent.name}</strong><small>{agent.agent_id}</small></div>
        <span>{agent.versions.length} 个版本</span>
        <div className="agents-row-actions">
          {!!agent.versions.length && <Link className="action" to="/agents"
            search={{ agent_id: agent.agent_id, version: Math.max(...agent.versions) }}>编辑草稿</Link>}
          {agent.versions.length > 0 &&
            <Button className="action" onClick={() => setDebug({ agent })}>试调</Button>}
        </div>
      </div>)}
      {!filtered.length && <p className="agents-empty">{query ? '没有符合搜索条件的 Agent。' : '暂无 Agent。点击新增开始创建。'}</p>}
    </div>}
    {debug && <AgentDebug agent={debug.agent} initialVersion={debug.version} refreshSession={refreshSession} close={() => setDebug(undefined)} />}
    {creating && <AdminDialog title="新增 Agent" description="创建后可编辑第一个草稿版本。" busy={busy}
      cancel={() => setCreating(false)}>
      <form onSubmit={create}>
        <label className="channel-field">Agent 名称
          <input required value={name} disabled={busy} onChange={e => setName(e.target.value)} />
        </label>
        {createError && <p role="alert">{createError}</p>}
        <div className="admin-footer">
          <Button type="button" className="action" disabled={busy} onClick={() => setCreating(false)}>取消</Button>
          <Button type="submit" className="action primary" disabled={busy || !name.trim()}>{busy ? '创建中…' : '创建'}</Button>
        </div>
      </form>
    </AdminDialog>}
  </section>;
}

function DraftEditor({ agentId, version, account, refreshSession, updated, openDebug }: {
  openDebug: (agent: Schema['AgentSummary'], version: number) => void;
  agentId: string; version: number; account: Account; refreshSession: (action: 'current') => void; updated: () => void;
}) {
  const navigate = useNavigate();
  const active = useRef(true);
  const [draft, setDraft] = useState<DraftResult>();
  const [instructions, setInstructions] = useState('');
  const [engine, setEngine] = useState('');
  const [resource, setResource] = useState('');
  const [revision, setRevision] = useState<number | null>(null);
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  const [busy, setBusy] = useState(false);
  const [saveError, setSaveError] = useState('');

  useEffect(() => {
    active.current = true;
    let current = true;
    void client.POST('/api/agents/draft', { body: { agent_id: agentId, version } }).then(result => {
      if (!current) return;
      if (result.response.status === 401) refreshSession('current');
      if (result.response.status === 403 || result.response.status === 401) setDraft(undefined);
      if (result.error) setError(message(result.error));
      else {
        if (result.data.agent.agent_id !== agentId || result.data.version !== version) {
          setError('返回的草稿版本与请求不一致。');
          return;
        }
        setDraft(result.data); setInstructions(result.data.instructions ?? ''); setEngine(result.data.engine ?? '');
        setResource(result.data.binding?.resource_id ?? ''); setRevision(result.data.binding?.revision ?? null);
      }
    }).catch(() => { if (current) setError('无法连接开发后台。'); });
    return () => { current = false; active.current = false; };
  }, [agentId, version, attempt, refreshSession]);

  function reload() { setError(''); setAttempt(n => n + 1); }
  const latest = draft ? Math.max(...draft.agent.versions) : version;
  const readonly = version !== latest;
  const protocols = draft?.engines.find(option => option.name === engine)?.protocols ?? [];
  const compatible = (draft?.models ?? []).filter(model => model.enabled && protocols.includes(model.protocol));
  const services = [...new Set(compatible.map(model => model.resource_id))];
  const revisions = compatible.filter(model => model.resource_id === resource);
  const bindingValid = !resource || (revision !== null && revisions.some(model => model.revision === revision));

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || readonly || !draft || !bindingValid) return;
    setBusy(true); setSaveError('');
    try {
      const result = await client.POST('/api/agents/save', { body: {
        agent_id: agentId, version, instructions: instructions || null, engine: engine || null,
        binding: resource && revision !== null ? { resource_id: resource, revision } : null,
      } });
      if (!active.current) return;
      if (result.response.status === 401) refreshSession('current');
      if (result.response.status === 401 || result.response.status === 403) {
        setDraft(undefined); setError(result.error ? message(result.error) : '当前账号无权访问草稿。');
      } else if (result.error) setSaveError(message(result.error));
      else {
        updated();
        await navigate({ to: '/agents', search: { agent_id: agentId, version: result.data.version }, replace: true });
      }
    } catch { if (active.current) setSaveError('无法连接开发后台，请刷新核对草稿版本。'); }
    finally { if (active.current) setBusy(false); }
  }

  return <section className="agents-page">
    <div className="agents-toolbar">
      <h1>草稿详情</h1>
      <Link className="action w-fit" to="/agents" search={{}}>返回 Agent 列表</Link>
    </div>
    {error && <RequestError message={error} retry={reload} />}
    {!draft && !error && <p role="status">正在读取草稿…</p>}
    {draft && <>
      <div className="agents-detail-title"><div><h2>{draft.agent.name}</h2><small>{agentId}</small></div>
        <div className="agents-version-controls">
        <label className="channel-field">草稿版本
          <select value={version} disabled={busy} onChange={e => void navigate({ to: '/agents',
            search: { agent_id: agentId, version: Number(e.target.value) } })}>
            {draft.agent.versions.map(v => <option key={v} value={v}>版本 {v}{v === latest ? ' · 最新' : ''}</option>)}
          </select>
        </label>
        <Button className="action" disabled={busy} onClick={() => openDebug(draft.agent, version)}>试调已保存版本</Button>
        </div>
      </div>
      {readonly && <p className="channel-note">历史版本为只读。</p>}
      <form className="agents-editor" onSubmit={save}>
        <label className="channel-field">指令
          <textarea rows={5} value={instructions} readOnly={readonly} disabled={busy}
            onChange={e => setInstructions(e.target.value)} placeholder="输入 Agent 指令" />
        </label>
        <div className="agents-model-fields">
          <label className="channel-field">引擎
          <select value={engine} disabled={busy || readonly} onChange={e => setEngine(e.target.value)}>
            <option value="">暂不选择</option>
            {draft.engines.map(option => <option key={option.name} value={option.name}>{{ simulated: '本地模拟', codex: 'Codex', claude: 'Claude' }[option.name] ?? option.name}</option>)}
          </select>
        </label>
          <label className="channel-field">模型服务
            <select value={resource} disabled={busy || readonly} onChange={e => {
              setResource(e.target.value); setRevision(null);
            }}>
              <option value="">不绑定模型服务</option>
              {resource && !services.includes(resource) && <option value={resource}>当前服务（不兼容）· {resource}</option>}
              {services.map(id => <option key={id} value={id}>{compatible.find(model => model.resource_id === id)?.name ?? id} · {id.slice(0, 8)}</option>)}
            </select>
          </label>
          <label className="channel-field">服务版本
            <select value={revision ?? ''} disabled={busy || readonly || !resource}
              onChange={e => setRevision(e.target.value ? Number(e.target.value) : null)}>
              <option value="">请选择版本</option>
              {revision !== null && !revisions.some(model => model.revision === revision) &&
                <option value={revision}>版本 {revision}（不兼容）</option>}
              {revisions.map(model => <option key={model.revision} value={model.revision}>版本 {model.revision} · {model.model}</option>)}
            </select>
          </label>
        </div>
        {resource && <p className="agents-binding-id">资源 ID <code>{resource}</code>{revision !== null && ` · 版本 ${revision}`}</p>}
        {engine && !services.length && !resource && <p className="agents-binding-id">暂无兼容的模型服务，可先保存草稿。</p>}
        {!bindingValid && <p role="alert">当前服务版本与引擎不兼容或尚未选择。请重新选择版本，或将模型服务设为不绑定。</p>}
        {!readonly && <div className="agents-actions">
          <Button type="submit" className="action primary" disabled={busy || !bindingValid}>{busy ? '保存中…' : '保存新版本'}</Button>
        </div>}
        {saveError && <p role="alert">{saveError}</p>}
      </form>
      {account === 'admin' && <AgentGrants agentId={agentId} refreshSession={refreshSession} />}
    </>}
  </section>;
}

function DebugWorkspace({ refreshSession }: { refreshSession: (action: 'current') => void }) {
  const { agents, error, loading, retry } = useDebugAccess();
  const [debug, setDebug] = useState<Schema['AgentSummary']>();
  return <section className="agents-page">
    <div className="agents-toolbar"><h1>Agent 试调</h1>
      <Button className="action" onClick={() => { setDebug(undefined); retry(); }}>刷新</Button>
    </div>
    {error && <RequestError message={error} retry={retry} />}
    {loading && <p role="status">正在读取授权列表…</p>}
    {!loading && !error && <div className="agents-table">
      <div className="agents-table-head"><span>Agent</span><span>已授权版本</span><span>操作</span></div>
      {agents.map(agent => <div className="agents-row" key={agent.agent_id}>
        <div><strong>{agent.name}</strong><small>{agent.agent_id}</small></div>
        <span>{agent.versions.length} 个版本</span>
        <Button className="action" disabled={!agent.versions.length} onClick={() => setDebug(agent)}>试调</Button>
      </div>)}
      {!agents.length && <p className="agents-empty">暂无获准试调的 Agent。</p>}
    </div>}
    {debug && <AgentDebug agent={debug} refreshSession={refreshSession} close={() => setDebug(undefined)} />}
  </section>;
}
