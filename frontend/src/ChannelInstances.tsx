import { useCallback, useEffect, useState, useRef, type ComponentProps } from 'react';
import { Link, useSearch } from '@tanstack/react-router';
import { Dialog } from '@base-ui/react/dialog';
import { HugeiconsIcon } from '@hugeicons/react';
import { Add01Icon } from '@hugeicons/core-free-icons';
import { ListLoading } from './ListControls';
import { Button } from '@base-ui/react/button';
import { AdminDialog } from './AdminDialog';
import createClient from 'openapi-fetch';
import type { components, paths } from './api';
import { InstanceDialog } from './InstanceDialog';
import { failureText, InstanceDetails, InstanceList } from './InstanceViews';
import { TargetPanel } from './TargetPanel';
import { RequestError } from './RequestError';

type Schema = components['schemas'];
type Item = Schema['InstanceInfo'];
type Operation = 'enable' | 'disable' | 'reconnect';
type Modal = { kind: 'form'; item?: Item } | { kind: 'confirm'; item: Item; action: Operation };
type Feedback = { message: string; failed: boolean };
type Refresh = { refreshSession: (action: 'current') => void };

const client = createClient<paths>();
const titles = { enable: '启用', disable: '停用', reconnect: '重连' };
const effects = {
  enable: '启用后将尝试连接已绑定的机器人。',
  disable: '停用后将停止接收消息并取消自动重连。',
  reconnect: '将断开当前连接，重新连接此实例。',
};

export function ChannelInstances({ refreshSession }: Refresh) {
  const { instance_id } = useSearch({ from: '/channel-instances' });
  const [search, setSearch] = useState('');
  const [status, setStatus] = useState('');
  const [cards, setCards] = useState(false);
  const position = useRef<{ top: number; id?: string }>({ top: 0 });
  return <InstancePage key={instance_id} id={instance_id} refreshSession={refreshSession}
    listState={{ search, setSearch, status, setStatus, cards, setCards, position }} />;
}

function InstancePage({ id, refreshSession, listState }: Refresh & {
  id?: string; listState: ComponentProps<typeof InstanceList>['listState'];
}) {
  const [catalog, setCatalog] = useState<Schema['InstanceCatalog']>();
  const [review, setReview] = useState<Schema['TargetReview']>();
  const [reviewError, setReviewError] = useState('');
  const [feedback, setFeedback] = useState<Feedback>();
  const [modal, setModal] = useState<Modal>();
  const [busy, setBusy] = useState(true);
  const [controller] = useState(() => new AbortController());
  const { signal } = controller;

  const showTarget = useCallback((instance_id: string, target: Item['target']) => {
    setCatalog(current => current && ({
      ...current,
      instances: current.instances.map(item => item.instance_id === instance_id ? { ...item, target } : item),
    }));
  }, []);

  const loadTarget = useCallback(async (instance_id: string) => {
    setReviewError('');
    try {
      const result = await client.POST('/api/channel-instances/target', { body: { instance_id }, signal });
      if (signal.aborted) return;
      if (result.response.status === 401) { setCatalog(undefined); return refreshSession('current'); }
      if (result.error) {
        setReview(undefined);
        setReviewError(formatError(result.error));
        return;
      }
      setReview(result.data);
      showTarget(instance_id, result.data.target);
    } catch {
      if (!signal.aborted) {
        setReview(undefined);
        setReviewError('无法读取绑定目标和员工权限，请重试。');
      }
    }
  }, [refreshSession, signal, showTarget]);

  const refresh = useCallback(async (keepNotice = false) => {
    setBusy(true);
    if (!keepNotice) setFeedback(undefined);
    try {
      const result = await client.GET('/api/channel-instances', { signal });
      if (signal.aborted) return;
      if (result.response.status === 401) { setCatalog(undefined); return refreshSession('current'); }
      if (result.error) {
        if (result.response.status === 403) setCatalog(undefined);
        setFeedback({ failed: true, message: formatError(result.error) });
      } else {
        setCatalog(result.data);
        if (id && result.data.instances.some(entry => entry.instance_id === id)) {
          await loadTarget(id);
        }
      }
    } catch {
      if (!signal.aborted) setFeedback({ failed: true, message: '无法读取渠道实例，请检查网络连接。' });
    } finally {
      if (!signal.aborted) setBusy(false);
    }
  }, [refreshSession, signal, id, loadTarget]);

  useEffect(() => {
    void refresh();
    return () => controller.abort();
  }, [controller, refresh]);

  const item = catalog?.instances.find(entry => entry.instance_id === id);

  const pending = item?.status === 'connecting' || item?.status === 'reconnecting';
  useEffect(() => {
    if (!pending || modal || busy || feedback?.failed) return;
    const timer = window.setTimeout(() => {
      if (!document.hidden) void refresh(true);
    }, 3000);
    return () => window.clearTimeout(timer);
  }, [pending, modal, busy, refresh, feedback?.failed]);

  function open(next?: Modal) {
    setFeedback(undefined);
    setModal(next);
  }

  async function submit(request: () => Promise<
    { data: Schema['InstanceResult'] | Schema['ProbeResult']; error?: never; response: Response }
    | { error: Schema['Error']; data?: never; response: Response }
  >, success: string) {
    if (busy) return;
    setBusy(true);
    setFeedback(undefined);
    try {
      const result = await request();
      if (signal.aborted) return;
      if (result.response.status === 401) { setCatalog(undefined); return refreshSession('current'); }
      if (result.response.status === 403) {
        setModal(undefined);
        setCatalog(undefined);
      }
      if (result.error) {
        setFeedback({ failed: true, message: formatError(result.error) });
        return;
      }
      const data = result.data;
      setModal(undefined);
      if ('instance' in data) {
        const updated = data.instance;
        setCatalog(previous => previous && {
          ...previous,
          instances: previous.instances.some(entry => entry.instance_id === updated.instance_id)
            ? previous.instances.map(entry => entry.instance_id === updated.instance_id ? updated : entry)
            : [...previous.instances, updated],
        });
      }
      const failure = 'failure' in data ? data.failure : null;
      const message = failure ? failureText[failure] : success;
      setFeedback({ failed: !!failure, message: `${message} · 请求 ID ${data.request_id}` });
    } catch {
      if (!signal.aborted) setFeedback({ failed: true, message: '无法确认操作结果，请刷新后核对。' });
    } finally {
      if (!signal.aborted) setBusy(false);
    }
  }

  async function bindTarget(body: Schema['BindTarget']): Promise<string | undefined> {
    if (busy || body.instance_id !== id) return '请刷新后重试。';
    setBusy(true);
    setFeedback(undefined);
    try {
      const result = await client.POST('/api/channel-instances/bind-target', { body, signal });
      if (signal.aborted) return;
      if (result.response.status === 401) {
        refreshSession('current');
        return;
      }
      if (result.error) {
        const message = formatError(result.error);
        if (result.response.status === 403) {
          setCatalog(undefined);
          setFeedback({ failed: true, message });
        }
        return message;
      }
      setReview(undefined);
      showTarget(body.instance_id, result.data.target);
      setFeedback({ failed: false, message: `目标已更新 · 请求 ID ${result.data.request_id}` });
      await loadTarget(body.instance_id);
    } catch {
      return '无法确认绑定结果，请取消并刷新核对。';
    } finally {
      if (!signal.aborted) setBusy(false);
    }
  }

  function save(body: Schema['CreateInstance'] | Schema['UpdateInstance']) {
    if ('instance_id' in body) {
      void submit(() => client.POST('/api/channel-instances/update', { body, signal }), '修改成功');
    } else {
      void submit(() => client.POST('/api/channel-instances/create', { body, signal }), '新增成功，实例默认停用');
    }
  }

  function run(action: Operation | 'test') {
    if (!item) return;
    if (action === 'test') {
      void submit(() => client.POST('/api/channel-instances/test', {
        body: { instance_id: item.instance_id }, signal,
      }), '测试通过，凭据和连接可用');
    } else {
      open({ kind: 'confirm', item, action });
    }
  }

  function confirm() {
    if (modal?.kind !== 'confirm') return;
    const { action, item: { instance_id, revision } } = modal;
    if (action === 'reconnect') {
      void submit(() => client.POST('/api/channel-instances/reconnect', {
        body: { instance_id }, signal,
      }), '已请求重连');
    } else {
      void submit(() => client.POST('/api/channel-instances/enable', {
        body: { instance_id, revision, enabled: action === 'enable' }, signal,
      }), action === 'enable' ? '已启用，请核对连接状态' : '已停用');
    }
  }

  const edit = (entry: Item) => open({ kind: 'form', item: entry });
  const cancel = () => open();
  return (
    <section className="console-page iv-page">
      <div className="page-heading"><h1>{id === undefined ? '渠道实例' : '实例详情'}</h1>
        {id === undefined && catalog && <Button className="action primary" disabled={busy} onClick={() => open({ kind: 'form' })}><HugeiconsIcon icon={Add01Icon} size={16} />新增实例</Button>}
      </div>
      {!catalog && busy && <ListLoading>正在读取渠道实例…</ListLoading>}
      {feedback && !modal && (feedback.failed && !catalog
        ? <RequestError message={feedback.message} retry={() => void refresh()} />
        : <p className="channel-note" role={feedback.failed ? 'alert' : 'status'}>{feedback.message}</p>)}
      {catalog && (id === undefined
        ? <InstanceList items={catalog.instances} busy={busy} listState={listState}
            edit={edit} refresh={() => void refresh()} />
        : item
          ? <>
              <InstanceDetails item={item} busy={busy} edit={edit} run={run} refresh={() => void refresh()} />
              {reviewError
                ? <RequestError message={reviewError} retry={() => void refresh()} />
                : review
                  ? <TargetPanel review={review} busy={busy} save={bindTarget} />
                  : busy && <p role="status" className="mt-5">正在读取绑定目标和员工权限…</p>}
            </>
          : <div className="channel-box">
              <p role="alert">该实例不存在或无权访问。</p>
              <Link className="action mt-4 w-fit" to="/channel-instances">返回渠道实例</Link>
            </div>)}
      {catalog && modal?.kind === 'form' &&
        <InstanceDialog types={catalog.types} item={modal.item} busy={busy}
          error={feedback?.message ?? ''} save={save} cancel={cancel} />}
      {modal?.kind === 'confirm' &&
        <AdminDialog title={`确认${titles[modal.action]}实例`} busy={busy} cancel={cancel}
          description={effects[modal.action]}>
          <p className="mt-3 wrap-anywhere">{modal.item.name} · <code>{modal.item.application_id}</code></p>
          {feedback && <p role="alert" className="mt-4">{feedback.message}</p>}
          <div className="admin-footer">
            <Dialog.Close className="action" disabled={busy}>取消</Dialog.Close>
            <Button className={modal.action === 'disable' ? 'action mapping-danger' : 'action primary'} disabled={busy} onClick={confirm}>
              确认{titles[modal.action]}
            </Button>
          </div>
        </AdminDialog>}
    </section>
  );
}

function formatError(error: Schema['Error']) {
  return `${error.error} · 请求 ID ${error.request_id}`;
}
