import { useEffect, useRef, useState, type FormEvent } from 'react';
import { Dialog } from '@base-ui/react/dialog';
import { Button } from '@base-ui/react/button';
import createClient from 'openapi-fetch';
import type { components, paths } from './api';
import { AdminDialog } from './AdminDialog';

type Schema = components['schemas'];
const client = createClient<paths>();

export function AgentDebug({ agent, initialVersion, refreshSession, close, draftDirty }: {
  agent: Schema['AgentSummary']; initialVersion?: number; draftDirty?: boolean;
  refreshSession: (action: 'current') => void; close: () => void;
}) {
  const [version, setVersion] = useState(initialVersion ?? Math.max(...agent.versions));
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const input = useRef<HTMLTextAreaElement>(null);
  const pending = useRef(false);
  const active = useRef(true);
  const [error, setError] = useState('');
  const [response, setResponse] = useState<Schema['DebugResponse']>();
  useEffect(() => {
    active.current = true;
    return () => { active.current = false; };
  }, []);

  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending.current || !message.trim() || !agent.versions.includes(version)) return;
    pending.current = true;
    setBusy(true); setError(''); setResponse(undefined);
    try {
      const result = await client.POST('/api/agents/debug', { body: {
        agent_id: agent.agent_id, version, message: message.trim(),
      } });
      if (!active.current) return;
      if (result.response.status === 401) { refreshSession('current'); return; }
      if (result.error) setError(`${result.error.error}\n请求 ID ${result.error.request_id}`);
      else setResponse(result.data);
    } catch {
      if (active.current) setError('连接中断，未能确认执行结果。请核对后再发送。');
    } finally {
      pending.current = false;
      if (active.current) setBusy(false);
    }
  }

  return <AdminDialog title="试调 Agent" dirty={!!message.trim() && !response} navigationGuarded={draftDirty}
    initialFocus={input} description={agent.name} busy={busy} cancel={close}>
    <form className="agent-debug-form" onSubmit={send}>
      <label className="channel-field">已保存版本
        <select value={version} disabled={busy} onChange={e => {
          setVersion(Number(e.target.value)); setResponse(undefined); setError('');
        }}>
          {agent.versions.map(v => <option key={v} value={v}>版本 {v}</option>)}
        </select>
      </label>
      <label className="channel-field">消息
        <textarea ref={input} rows={4} required value={message} disabled={busy}
          onChange={e => { setMessage(e.target.value); setResponse(undefined); setError(''); }} placeholder="输入要发送的消息" />
      </label>
      <p className="text-sm text-muted-foreground">每次发送都会新建一个会话。</p>
      {error && <p role="alert">{error}</p>}
      {response && <div className="debug-result" role="status">
        <strong className={response.status === 'COMPLETED' ? 'status' : undefined}>{{ COMPLETED: '已完成', FAILED: '执行失败', TIMEOUT: '已超时', CANCELLED: '已取消' }[response.status]}</strong>
        {response.reply && <p>{response.reply}</p>}
        {response.reason && <p>{response.reason}</p>}
        <dl>
          <dt>请求 ID</dt><dd>{response.request_id}</dd>
          <dt>会话 ID</dt><dd>{response.session_id}</dd>
          <dt>执行 ID</dt><dd>{response.run_id}</dd>
        </dl>
      </div>}
      <div className="admin-footer">
        <Dialog.Close className="action" disabled={busy}>关闭</Dialog.Close>
        <Button type="submit" className="action primary" disabled={busy || !message.trim()}>{busy ? '执行中…' : '发送'}</Button>
      </div>
    </form>
  </AdminDialog>;
}
