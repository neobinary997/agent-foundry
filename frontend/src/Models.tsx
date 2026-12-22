import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Link, useNavigate, useSearch } from '@tanstack/react-router';
import { Button } from '@base-ui/react/button';
import { Dialog } from '@base-ui/react/dialog';
import { ListLoading, RefreshButton } from './ListControls';
import { HugeiconsIcon } from '@hugeicons/react';
import { Add01Icon, ArrowLeft01Icon, Search01Icon } from '@hugeicons/core-free-icons';
import createClient from 'openapi-fetch';
import type { components, paths } from './api';
import { AdminDialog } from './AdminDialog';
import { RequestError } from './RequestError';
import './models.css';

type Schema = components['schemas'];
type Option = Schema['ModelOption'];
type Info = Schema['ModelInfo'];
type Protocol = Schema['SaveModel']['protocol'];
const validReference = (value: string) => /^env:[A-Za-z_][A-Za-z0-9_]*$/.test(value);
const protocols: Protocol[] = ['responses', 'anthropic_messages', 'simulated'];
const labels: Record<Protocol, string> = {
  responses: 'OpenAI Responses', anthropic_messages: 'Anthropic Messages', simulated: '本地模拟',
};
function protocolName(value: string) {
  const known = protocols.find(p => p === value);
  return known ? labels[known] : value;
}
const client = createClient<paths>();

export function Models({ refreshSession }: { refreshSession: (action: 'current') => void }) {
  const search = useSearch({ from: '/models' });
  if (search.resource_id !== undefined && (!search.resource_id || !search.revision)) {
    return <><p role="alert">模型服务地址无效，请从列表选择版本。</p>
      <Link className="action w-fit mt-4" to="/models" search={{}}>返回服务列表</Link></>;
  }
  return <ModelWorkspace refreshSession={refreshSession} />;
}

function ModelWorkspace({ refreshSession }: { refreshSession: (action: 'current') => void }) {
  const search = useSearch({ from: '/models' });
  const navigate = useNavigate({ from: '/models' });
  const { resource_id, revision } = search;
  const [options, setOptions] = useState<Option[]>();
  const [detail, setDetail] = useState<Info>();
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  const [filter, setFilter] = useState('');
  const [protocolFilter, setProtocolFilter] = useState('');
  const [form, setForm] = useState<Info | 'new'>();
  const [formError, setFormError] = useState('');
  const [busy, setBusy] = useState(false);
  const saving = useRef(false);
  const generation = useRef(0);
  const [loading, setLoading] = useState(true);
  const listFrame = useRef<HTMLDivElement>(null);
  const position = useRef(0);
  const lastModel = useRef<string | undefined>(undefined);

  useEffect(() => {
    setForm(undefined);
    setBusy(false);
  }, [resource_id, revision]);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    generation.current++;
    setLoading(true); setError('');
    setDetail(previous => previous && previous.resource_id === resource_id && previous.revision === revision ? previous : undefined);
    function clearDenied(status: number) {
      if (status !== 401 && status !== 403) return;
      setOptions(undefined);
      setDetail(undefined);
      setForm(undefined);
      if (status === 401) refreshSession('current');
    }
    async function load() {
      try {
        const catalog = await client.GET('/api/models', { signal });
        if (signal.aborted) return;
        clearDenied(catalog.response.status);
        if (catalog.error) { setError('读取模型目录失败 · 请求 ID ' + catalog.error.request_id); return; }
        setOptions(catalog.data.models);
        if (resource_id && revision) {
          const result = await client.POST('/api/models/detail', { body: { resource_id, revision }, signal });
          if (signal.aborted) return;
          clearDenied(result.response.status);
          if (result.error) {
            if (result.response.status === 404) setDetail(undefined);
            setError('读取模型详情失败 · 请求 ID ' + result.error.request_id);
          }
          else setDetail(result.data.service);
        }
      } catch { if (!signal.aborted) setError('无法连接开发后台，请重试。'); }
      finally { if (!signal.aborted) setLoading(false); }
    }
    void load();
    return () => { controller.abort(); generation.current++; };
  }, [resource_id, revision, attempt, refreshSession]);

  useLayoutEffect(() => {
    const frame = listFrame.current;
    if (resource_id || !frame) return;
    frame.scrollTop = position.current;
    if (lastModel.current) {
      frame.querySelector<HTMLAnchorElement>(`a[data-model="${CSS.escape(lastModel.current)}"]`)?.focus({ preventScroll: true });
      lastModel.current = undefined;
    }
  }, [resource_id, filter, protocolFilter]);

  const latest = [...new Map((options ?? []).slice().sort((a, b) => a.revision - b.revision)
    .map(item => [item.resource_id, item])).values()];
  const visible = latest.filter(item => (!protocolFilter || item.protocol === protocolFilter) &&
    [item.name, item.model, item.resource_id].some(value => value.toLowerCase().includes(filter.trim().toLowerCase())));
  const versions = (options ?? []).filter(item => item.resource_id === resource_id).sort((a, b) => b.revision - a.revision);
  function openForm(item: Info | 'new') { setFormError(''); setForm(item); }
  function refresh() { if (loading) return; setLoading(true); setError(''); setAttempt(n => n + 1); }
  async function save(body: Schema['SaveModel']) {
    if (saving.current) return;
    saving.current = true;
    const current = generation.current;
    setBusy(true); setFormError('');
    try {
      const result = await client.POST('/api/models/save', { body });
      if (current !== generation.current) return;
      if (result.response.status === 401) { refreshSession('current'); return; }
      if (result.error) { setFormError(result.error.error + ' · 请求 ID ' + result.error.request_id); return; }
      setForm(undefined);
      setBusy(false);
      await navigate({ search: { resource_id: result.data.service.resource_id, revision: result.data.service.revision }, ignoreBlocker: true });
    } catch { if (current === generation.current) setFormError('无法保存，请刷新目录核对结果后重试。'); }
    finally { saving.current = false; if (current === generation.current) setBusy(false); }
  }

  return <section className="console-page models-page">
    <div className="page-heading">
      <h1>{resource_id ? '模型服务详情' : '模型管理'}</h1>
      {!resource_id && <Button className="action primary" onClick={() => openForm('new')}><HugeiconsIcon icon={Add01Icon} size={16} />新增服务</Button>}
    </div>
    {error && <RequestError message={((resource_id ? detail : options) ? '刷新失败，仍显示上次结果。' : '') + error} retry={refresh} />}
    {!options && !error && <ListLoading>正在读取模型服务…</ListLoading>}
    {!resource_id ? <>
      <div className="list-tools">
        <label className="list-search"><HugeiconsIcon icon={Search01Icon} size={16} />
          <input type="search" aria-label="搜索模型服务" placeholder="搜索名称或模型编码" value={filter}
            onChange={e => { position.current = 0; setFilter(e.target.value); }} />
        </label>
        <select aria-label="协议筛选" value={protocolFilter} onChange={e => { position.current = 0; setProtocolFilter(e.target.value); }}>
          <option value="">全部协议</option>{protocols.map(p => <option key={p} value={p}>{labels[p]}</option>)}
        </select>
        <RefreshButton busy={loading} refresh={refresh} />
      </div>
      {options && <div className="list-frame models-table" ref={listFrame}
        onScroll={e => { position.current = e.currentTarget.scrollTop; }} aria-busy={loading}>
        <table><thead><tr><th>服务名称</th><th>协议</th><th>模型编码</th><th>版本</th><th>状态</th><th>操作</th></tr></thead>
          <tbody>{visible.map(item => <tr key={item.resource_id}>
            <td><strong>{item.name}</strong><small>{item.resource_id}</small></td>
            <td>{protocolName(item.protocol)}</td><td>{item.model}</td><td>版本 {item.revision}</td>
            <td><span className={item.enabled ? 'models-enabled' : 'models-disabled'}>{item.enabled ? '启用' : '停用'}</span></td>
            <td><div className="list-actions"><Link to="/models" data-model={item.resource_id}
              onClick={() => { position.current = listFrame.current?.scrollTop ?? 0; lastModel.current = item.resource_id; }}
              search={{ resource_id: item.resource_id, revision: item.revision }}>详情</Link></div></td>
          </tr>)}</tbody></table>
        {!visible.length && <div className="list-empty">
          <p>{latest.length ? '没有符合筛选条件的服务。' : '暂无模型服务。点击「新增服务」开始配置。'}</p>
          {latest.length > 0 && <Button className="action" onClick={() => { setFilter(''); setProtocolFilter(''); }}>清除筛选</Button>}
        </div>}
      </div>}
      {options && <p className="list-count">共 {visible.length} 个服务</p>}
    </> : <>
      <div className="list-tools">
        <Link className="action" to="/models" search={{}}><HugeiconsIcon icon={ArrowLeft01Icon} size={16} />返回服务列表</Link>
        <select aria-label="选择版本" value={revision ?? ''} onChange={e => void navigate({ search: { resource_id, revision: Number(e.target.value) } })}>
          <option value="" disabled>选择版本</option>{versions.map(v => <option key={v.revision} value={v.revision}>版本 {v.revision}</option>)}
        </select>
        <RefreshButton busy={loading} refresh={refresh} />
      </div>
      {loading && !detail && options && <p role="status">正在读取服务详情…</p>}
      {detail && detail.resource_id === resource_id && detail.revision === revision && <div className="channel-box models-detail">
        <h2>{detail.name}</h2>
        <dl className="models-facts">
          <div><dt>资源 ID</dt><dd><code>{detail.resource_id}</code></dd></div>
          <div><dt>版本</dt><dd>{detail.revision}</dd></div>
          <div><dt>协议</dt><dd>{protocolName(detail.protocol)}</dd></div>
          <div><dt>模型编码</dt><dd>{detail.model}</dd></div>
          <div><dt>服务地址</dt><dd>{detail.endpoint}</dd></div>
          <div><dt>凭据引用</dt><dd>{validReference(detail.credential_ref) ? detail.credential_ref : '引用不可显示'}</dd></div>
          <div><dt>状态</dt><dd>{detail.enabled ? '启用' : '停用'}</dd></div>
        </dl>
        <div className="models-actions">
          {detail.revision === versions[0]?.revision
            ? <Button className="action primary" onClick={() => openForm(detail)}>编辑服务</Button>
            : <span className="text-sm text-muted-foreground">历史版本为只读。</span>}
          {detail.protocol === 'simulated'
            ? <span className="text-sm text-muted-foreground">本地模拟无需测试连接。</span>
            : <ConnectionTest key={detail.resource_id + ':' + detail.revision} service={detail} refreshSession={refreshSession} />}
        </div>
      </div>}
    </>}
    {form && <ModelForm item={form} busy={busy} error={formError} cancel={() => setForm(undefined)} save={save} />}
  </section>;
}

const probeReasons: Record<NonNullable<Schema['ModelProbe']['reason']>, string> = {
  model_unavailable: '服务不可用，请核对部署环境中授权的服务地址和凭据引用。',
  engine_failure: '未收到有效回复，请核对模型编码、协议和服务状态。',
  run_timeout: '等待模型回复超时，请稍后重试。',
  not_found: '找不到该服务版本，请刷新列表。',
  invalid_config: '配置无效，请核对服务地址、模型编码和协议。',
};

function ConnectionTest({ service, refreshSession }: {
  service: Info; refreshSession: (action: 'current') => void;
}) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<{ success: boolean; message: string; requestId?: string }>();
  const pending = useRef<AbortController | null>(null);
  useEffect(() => () => pending.current?.abort(), []);

  async function test() {
    if (pending.current) return;
    const controller = new AbortController();
    pending.current = controller;
    setBusy(true);
    setFeedback(undefined);
    try {
      const { resource_id, revision } = service;
      const result = await client.POST('/api/models/test', { body: { resource_id, revision }, signal: controller.signal });
      if (controller.signal.aborted) return;
      if (result.response.status === 401) { refreshSession('current'); return; }
      if (result.error) {
        setFeedback({ success: false, message: result.error.error, requestId: result.error.request_id });
        return;
      }
      const data = result.data;
      if (data.resource_id !== resource_id || data.revision !== revision) {
        setFeedback({ success: false, message: '返回的服务版本不符，请刷新详情。', requestId: data.request_id });
        return;
      }
      setFeedback({
        success: data.success, requestId: data.request_id,
        message: data.success ? '已收到模型回复。' : data.reason ? probeReasons[data.reason] : '未能完成连接测试。',
      });
    } catch {
      if (!controller.signal.aborted) setFeedback({ success: false, message: '无法确认测试结果，请检查网络连接。' });
    } finally {
      pending.current = null;
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  return <>
    <Button className="action" disabled={!service.enabled} onClick={() => { setFeedback(undefined); setOpen(true); }}>测试连接</Button>
    {open && <AdminDialog title="测试模型连接" description="将向所选版本发送一条测试消息，可能产生调用费用。" busy={busy} cancel={() => setOpen(false)}>
      <dl className="model-probe-fields">
        <dt>模型服务</dt><dd>{service.name} · 版本 {service.revision}</dd>
        <dt>协议</dt><dd>{protocolName(service.protocol)}</dd>
        <dt>模型编码</dt><dd>{service.model}</dd>
      </dl>
      {busy && <p role="status">正在等待模型回复…</p>}
      {feedback && <div className="model-feedback">
        <strong className={feedback.success ? 'status' : undefined} role={feedback.success ? 'status' : 'alert'}>
          {feedback.success ? '连接成功' : '连接测试失败'}
        </strong>
        <p>{feedback.message}</p>
        {feedback.requestId && <small>请求 ID {feedback.requestId}</small>}
      </div>}
      <div className="admin-footer">
        <Dialog.Close className="action" disabled={busy}>{feedback ? '关闭' : '取消'}</Dialog.Close>
        <Button className="action primary" disabled={busy} onClick={() => void test()}>
          {busy ? '测试中…' : feedback ? '重新测试' : '开始测试'}
        </Button>
      </div>
    </AdminDialog>}
  </>;
}

function ModelForm({ item, busy, error, cancel, save }: {
  item: Info | 'new'; busy: boolean; error: string; cancel: () => void; save: (body: Schema['SaveModel']) => Promise<void>;
}) {
  const initial = item === 'new' ? undefined : item;
  const [name, setName] = useState(initial?.name ?? '');
  const [protocol, setProtocol] = useState<Protocol>(protocols.find(p => p === initial?.protocol) ?? 'responses');
  const [model, setModel] = useState(initial?.model ?? '');
  const [endpoint, setEndpoint] = useState(initial?.endpoint ?? '');
  const [credential, setCredential] = useState(initial && validReference(initial.credential_ref) ? initial.credential_ref : '');
  const [invalid, setInvalid] = useState(false);
  const credentialInput = useRef<HTMLInputElement>(null);
  const dirty = name !== (initial?.name ?? '') || protocol !== (protocols.find(p => p === initial?.protocol) ?? 'responses') ||
    model !== (initial?.model ?? '') || endpoint !== (initial?.endpoint ?? '') ||
    credential !== (initial && validReference(initial.credential_ref) ? initial.credential_ref : '');
  return <AdminDialog title={initial ? '编辑模型服务' : '新增模型服务'} description={initial ? '保存将创建新版本，已绑定的草稿仍使用原版本。' : '仅填写环境变量引用。保存不会测试连接。'} busy={busy} cancel={cancel} drawer dirty={dirty}>
    <form className="models-form" onSubmit={e => {
      e.preventDefault();
      if (busy) return;
      if (!validReference(credential)) { setInvalid(true); credentialInput.current?.focus(); return; }
      void save({ name, protocol, model, endpoint, credential_ref: credential,
        base: initial ? { resource_id: initial.resource_id, revision: initial.revision } : null });
    }}>
      <fieldset disabled={busy} className="min-w-0">
        <label className="channel-field">服务名称<input required value={name} onChange={e => setName(e.target.value)} /></label>
        <label className="channel-field">协议<select value={protocol} onChange={e => { const next = protocols.find(p => p === e.target.value); if (next) setProtocol(next); }}>
          {protocols.map(p => <option key={p} value={p}>{labels[p]}</option>)}
        </select></label>
        <label className="channel-field">模型编码<input required value={model} onChange={e => setModel(e.target.value)} /></label>
        <label className="channel-field">服务地址<input required value={endpoint} onChange={e => setEndpoint(e.target.value)} /></label>
        <label className="channel-field">凭据引用<input ref={credentialInput} aria-invalid={invalid} aria-describedby={invalid ? 'model-credential-error' : undefined} required autoComplete="off" placeholder="env:MODEL_API_KEY" value={credential}
          onChange={e => { setCredential(e.target.value); setInvalid(false); }} /></label>
      </fieldset>
      {invalid && <p id="model-credential-error" role="alert">请填写 env:变量名，禁止输入凭据内容。</p>}
      {error && <p role="alert">{error}</p>}
      <div className="admin-footer">
        <Dialog.Close className="action" disabled={busy}>取消</Dialog.Close>
        <Button type="submit" className="action primary" disabled={busy}>{initial ? '保存新版本' : '保存'}</Button>
      </div>
    </form>
  </AdminDialog>;
}
