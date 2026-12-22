import { useEffect, useState } from 'react';
import { Link, useNavigate, useSearch } from '@tanstack/react-router';
import createClient from 'openapi-fetch';
import type { components, paths } from './api';
import { selectHistory, selectRun } from './navigation';
import { Button } from '@base-ui/react/button';
import { ListLoading, RefreshButton } from './ListControls';
import { labels, stages, time, usageFacts } from './historyDisplay';
import { loadExecution } from './runLookup';
import { reasonLabel } from './auditLabels';
import { HugeiconsIcon } from '@hugeicons/react';
import { Search01Icon } from '@hugeicons/core-free-icons';
import './history.css';
import { RequestError } from './RequestError';

const client = createClient<paths>();
type Schema = components['schemas'];
type Refresh = { refreshSession: (action: 'current') => void };

function useHistory(mode: 'sessions' | 'runs', refreshSession: Refresh['refreshSession']) {
  const search = useSearch({ strict: false });
  const [sessions, setSessions] = useState<Schema['SessionSummary'][]>([]);
  const [detail, setDetail] = useState<Schema['SessionDetail']>();
  const [execution, setExecution] = useState<Schema['RunDetail']>();
  const [events, setEvents] = useState<Schema['HistoryEvent'][]>([]);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [revision, setRevision] = useState(0);
  const [pages, setPages] = useState(1);
  const [hasMore, setHasMore] = useState(false);
  const { session_id, run_id, request_id } = search;
  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    setLoading(true);
    setError('');
    setSessions([]);
    setDetail(undefined);
    setExecution(undefined);
    setEvents([]);
    function check(response: Response, failure?: Schema['Error']) {
      if (response.status === 401) refreshSession('current');
      if (!response.ok) throw new Error(failure ? failure.error + ' · 请求 ID ' + failure.request_id : '无法读取历史记录。');
    }
    async function load() {
      try {
        const all: Schema['SessionSummary'][] = [];
        let cursor: Schema['HistoryCursor'] | null | undefined;
        let count = 0;
        while (request_id === undefined) {
          const page = await client.POST('/api/history/sessions', { body: { cursor }, signal: controller.signal });
          check(page.response, page.error);
          if (!page.data) return;
          all.push(...page.data.sessions);
          cursor = page.data.next_cursor;
          count++;
          if (!cursor || (count >= pages && (session_id === undefined || selectHistory(all, session_id)))) break;
        }
        if (active) setHasMore(!!cursor);
        const selected = selectHistory(all, session_id);
        let loaded: Schema['SessionDetail'] | undefined;
        if (selected) {
          let after = 0;
          do {
            const page = await client.POST('/api/history/detail', {
              body: { session_id: selected.session_id, after_sequence: after, include_messages: mode === 'sessions' }, signal: controller.signal,
            });
            check(page.response, page.error);
            if (!page.data) return;
            loaded = loaded ? { ...page.data, messages: [...loaded.messages, ...page.data.messages] } : page.data;
            after = page.data.next_after ?? 0;
          } while (after);
        }
        const target = request_id ?? selectRun(loaded?.runs ?? [], run_id)?.request_id;
        const found = mode === 'runs' && target !== undefined
          ? await loadExecution(client, target, controller.signal, check)
          : undefined;
        if (active) {
          setSessions(all);
          setDetail(loaded);
          setExecution(found?.execution);
          setEvents(found?.events ?? []);
        }
      } catch (cause) {
        if (active) setError(cause instanceof Error && cause.name === 'Error' ? cause.message : '无法读取历史记录，请检查网络连接。');
      } finally {
        if (active) setLoading(false);
      }
    }
    void load();
    return () => { active = false; controller.abort(); };
  }, [mode, session_id, run_id, request_id, revision, refreshSession, pages]);
  const session = selectHistory(sessions, session_id);
  return { sessions, session, detail, execution, events, loading, error, session_id, run_id, request_id,
    hasMore, more: () => setPages(Math.ceil(sessions.length / 20) + 1),
    retry: () => setRevision(n => n + 1) };
}

function RequestSearch({ requestId, busy, retry }: { requestId?: string; busy: boolean; retry: () => void }) {
  const navigate = useNavigate();
  const [input, setInput] = useState(requestId ?? '');
  function search(value: string) {
    setInput(value);
    if (value && value === requestId) retry();
    else void navigate({ to: '/runs', search: value ? { request_id: value } : {} });
  }
  return <form className="list-tools" onSubmit={event => { event.preventDefault(); search(input.trim()); }}>
    <label className="list-search">
      <HugeiconsIcon icon={Search01Icon} size={16} />
      <input type="search" aria-label="请求 ID" placeholder="按完整请求 ID 查询"
        value={input} onChange={event => setInput(event.target.value)} />
    </label>
    <Button className="action primary" type="submit" disabled={busy || !input.trim()}>查询</Button>
    <Button className="action" type="button" disabled={!input && requestId === undefined} onClick={() => search('')}>重置</Button>
    <RefreshButton busy={busy} refresh={retry} />
  </form>;
}

function RunDetail({ execution, events }: { execution: Schema['RunDetail']; events: Schema['HistoryEvent'][] }) {
  const { run, failure_stage, error_code, usage } = execution;
  return <>
    <dl className="history-facts">
      <div><dt>执行 ID</dt><dd><code>{run.run_id}</code></dd></div>
      <div><dt>请求 ID</dt><dd><code>{run.request_id}</code></dd></div>
      <div><dt>引擎</dt><dd>{run.engine}</dd></div>
      <div><dt>模型</dt><dd>{run.model}</dd></div>
      <div><dt>执行状态</dt><dd>{labels[run.status]}</dd></div>
      {failure_stage && <div><dt>失败环节</dt><dd>{stages[failure_stage]}</dd></div>}
      {error_code && <div><dt>原因</dt><dd>{reasonLabel(error_code)}</dd></div>}
    </dl>
    <h3>模型用量</h3>
    {!usage.length && <p className="description">未知</p>}
    {usage.map((item, index) => <div className="history-usage" key={index}>
      <p>{item.granularity === 'turn' ? '整轮汇总' : `第 ${index + 1} 次调用`} · {item.source === 'runtime' ? '运行时' : '供应商响应'}
        {item.provider && ' · ' + item.provider}{item.model && ' · ' + item.model}</p>
      <dl>{usageFacts(item.usage).map(([name, value]) =>
        <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>
    </div>)}
    <h3>事件时间线</h3>
    <ol className="history-events">
      {events.map(event => <li key={event.sequence} data-state={event.kind}>
        <span>#{event.sequence}</span><strong>{labels[event.kind]}</strong>
        <time dateTime={event.occurred_at}>{time(event.occurred_at)}</time>
      </li>)}
    </ol>
  </>;
}

function Messages({ detail }: { detail: Schema['SessionDetail'] }) {
  return <>
    {detail.messages.length === 0 && <p className="description">没有可查看的消息正文。</p>}
    <ol className="history-messages">{detail.messages.map(message => <li key={message.sequence}>
      <div className="history-byline">
        <strong>{message.role === 'user' ? '用户' : '助手'}</strong>
        <time dateTime={message.created_at}>{time(message.created_at)}</time>
        {message.role === 'user' && <Link to="/runs" search={{ session_id: detail.session_id, run_id: message.run_id }}>
          查看执行
        </Link>}
      </div>
      <p>{message.body}</p>
    </li>)}</ol>
  </>;
}

export function History({ mode, refreshSession }: Refresh & { mode: 'sessions' | 'runs' }) {
  const state = useHistory(mode, refreshSession);
  const { sessions, session, detail, execution, events, loading, error, session_id, run_id, request_id } = state;
  const origin = execution ?? detail;
  const missing = (session_id !== undefined && !session) || (run_id !== undefined && !selectRun(detail?.runs ?? [], run_id));
  const showRuns = mode === 'runs';
  return <section className="console-page history-page">
    <header className="page-heading"><h1>{showRuns ? '执行记录' : '会话记录'}</h1>
      {!showRuns && <RefreshButton busy={loading} refresh={state.retry} />}</header>
    {showRuns && <RequestSearch key={request_id} requestId={request_id} busy={loading} retry={state.retry} />}
    {error ? <RequestError message={error} retry={state.retry} />
      : loading ? <ListLoading>正在读取历史记录…</ListLoading>
      : missing ? <div className="list-empty"><p role="alert">记录不存在或当前账号无权访问。</p>
        <Link className="action" to="/sessions">返回本人会话</Link></div>
      : !origin ? <div className="list-empty">
        <p>暂无可查看的{showRuns ? '执行' : '会话'}记录。完成获授权的试调后，可在这里查看。</p>
        <Link className="action" to="/">返回工作台</Link></div>
      : <div className={session ? 'history-layout' : 'history-result'}>
        {session && <nav className="history-index" aria-label="本人会话">
          <h2>本人会话</h2>
          {sessions.map(item => <Link key={item.session_id} to={showRuns ? '/runs' : '/sessions'}
            search={{ session_id: item.session_id }} aria-current={session.session_id === item.session_id ? 'true' : undefined}
            data-selected={session.session_id === item.session_id}>
            <strong>{time(item.created_at)}</strong>
            <span>草稿 v{item.version} · 会话 {item.session_id.slice(0, 10)}</span>
          </Link>)}
          {state.hasMore && <Button className="action" onClick={state.more}>加载更多会话</Button>}
        </nav>}
        <article className="history-detail">
          <header><h2>{showRuns ? '执行详情' : '会话消息'}</h2>
            <Link className="action" to={showRuns ? '/sessions' : '/runs'} search={{ session_id: origin.session_id }}>
              {showRuns ? '查看会话' : '查看全部执行'}
            </Link>
          </header>
          <div className="history-origin">
            <span>会话 <code>{origin.session_id}</code></span>
            <span>Agent <code>{origin.agent_id}</code> · 草稿 v{origin.version}</span>
          </div>
          {!showRuns && detail && <Messages detail={detail} />}
          {execution && <>
            {detail && <nav className="history-turns" aria-label="会话内执行">
              {detail.runs.map((item, index) => <Link key={item.run_id} to="/runs"
                search={{ session_id: detail.session_id, run_id: item.run_id }}
                data-selected={execution.run.run_id === item.run_id} aria-current={execution.run.run_id === item.run_id ? 'true' : undefined}>
                第 {index + 1} 轮 · {labels[execution.run.run_id === item.run_id ? execution.run.status : item.status]}
              </Link>)}
            </nav>}
            <RunDetail execution={execution} events={events} />
          </>}
        </article>
      </div>}
  </section>;
}
