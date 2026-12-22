import { useEffect, useState } from 'react';
import { Link, useSearch } from '@tanstack/react-router';
import createClient from 'openapi-fetch';
import type { components, paths } from './api';
import { selectHistory, selectRun } from './navigation';
import { Button } from '@base-ui/react/button';
import { ListLoading, RefreshButton } from './ListControls';
import './history.css';
import { RequestError } from './RequestError';

const client = createClient<paths>();
type Schema = components['schemas'];
type Refresh = { refreshSession: (action: 'current') => void };

function time(value: string) {
  return new Date(value).toLocaleString('zh-CN', { hour12: false });
}

function useHistory(mode: 'sessions' | 'runs', refreshSession: Refresh['refreshSession']) {
  const search = useSearch({ strict: false });
  const [sessions, setSessions] = useState<Schema['SessionSummary'][]>([]);
  const [detail, setDetail] = useState<Schema['SessionDetail']>();
  const [events, setEvents] = useState<Schema['HistoryEvent'][]>([]);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [revision, setRevision] = useState(0);
  const [pages, setPages] = useState(1);
  const [hasMore, setHasMore] = useState(false);
  const { session_id, run_id } = search;
  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    setLoading(true);
    setError('');
    setSessions([]);
    setDetail(undefined);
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
        do {
          const page = await client.POST('/api/history/sessions', { body: { cursor }, signal: controller.signal });
          check(page.response, page.error);
          if (!page.data) return;
          all.push(...page.data.sessions);
          cursor = page.data.next_cursor;
          count++;
        } while (cursor && (count < pages || (session_id && !selectHistory(all, session_id))));
        if (active) setHasMore(!!cursor);
        const selected = selectHistory(all, session_id);
        let loaded: Schema['SessionDetail'] | undefined;
        const timeline: Schema['HistoryEvent'][] = [];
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
          const run = selectRun(loaded?.runs ?? [], run_id);
          if (mode === 'runs' && run) {
            let afterEvent = 0;
            do {
              const page = await client.POST('/api/history/events', {
                body: { run_id: run.run_id, after_sequence: afterEvent }, signal: controller.signal,
              });
              check(page.response, page.error);
              if (!page.data) return;
              timeline.push(...page.data.events);
              afterEvent = page.data.next_after ?? 0;
            } while (afterEvent);
          }
        }
        if (active) {
          setSessions(all);
          setDetail(loaded);
          setEvents(timeline);
        }
      } catch (cause) {
        if (active) setError(cause instanceof Error && cause.name === 'Error' ? cause.message : '无法读取历史记录，请检查网络连接。');
      } finally {
        if (active) setLoading(false);
      }
    }
    void load();
    return () => { active = false; controller.abort(); };
  }, [mode, session_id, run_id, revision, refreshSession, pages]);
  const session = selectHistory(sessions, session_id);
  const run = selectRun(detail?.runs ?? [], run_id);
  return { sessions, session, detail, run, events, loading, error, session_id, run_id,
    hasMore, more: () => setPages(Math.ceil(sessions.length / 20) + 1),
    retry: () => setRevision(n => n + 1) };
}

const labels: Record<Schema['HistoryRun']['status'] | 'DELTA', string> = {
  PENDING: '等待执行', RUNNING: '执行中', DELTA: '输出片段', COMPLETED: '已完成',
  FAILED: '失败', TIMEOUT: '超时', CANCELLED: '已取消',
};

function RunDetail({ run, events }: { run: Schema['HistoryRun']; events: Schema['HistoryEvent'][] }) {
  return <>
    <dl className="history-facts">
      <div><dt>执行 ID</dt><dd><code>{run.run_id}</code></dd></div>
      <div><dt>请求 ID</dt><dd><code>{run.request_id}</code></dd></div>
      <div><dt>引擎</dt><dd>{run.engine}</dd></div>
      <div><dt>模型</dt><dd>{run.model}</dd></div>
    </dl>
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
  const { sessions, session, detail, run, events, loading, error, session_id, run_id } = state;
  const missing = (session_id !== undefined && !session) || (run_id !== undefined && !run);
  const showRuns = mode === 'runs';
  return <section className="console-page history-page">
    <header className="page-heading"><h1>{showRuns ? '执行记录' : '会话记录'}</h1>
      <RefreshButton busy={loading} refresh={state.retry} /></header>
    {error ? <RequestError message={error} retry={state.retry} />
      : loading ? <ListLoading>正在读取历史记录…</ListLoading>
      : missing ? <div className="list-empty"><p role="alert">记录不存在或当前账号无权访问。</p>
        <Link className="action" to="/sessions">返回本人会话</Link></div>
      : !session || !detail ? <div className="list-empty">
        <p>暂无可查看的{showRuns ? '执行' : '会话'}记录。完成获授权的试调后，可在这里查看。</p>
        <Link className="action" to="/">返回工作台</Link></div>
      : <div className="history-layout">
        <nav className="history-index" aria-label="本人会话">
          <h2>本人会话</h2>
          {sessions.map(item => <Link key={item.session_id} to={showRuns ? '/runs' : '/sessions'}
            search={{ session_id: item.session_id }} aria-current={session.session_id === item.session_id ? 'true' : undefined}
            data-selected={session.session_id === item.session_id}>
            <strong>{time(item.created_at)}</strong>
            <span>草稿 v{item.version} · 会话 {item.session_id.slice(0, 10)}</span>
          </Link>)}
          {state.hasMore && <Button className="action" onClick={state.more}>加载更多会话</Button>}
        </nav>
        <article className="history-detail">
          <header><h2>{showRuns ? '执行详情' : '会话消息'}</h2>
            <Link className="action" to={showRuns ? '/sessions' : '/runs'} search={{ session_id: session.session_id }}>
              {showRuns ? '查看会话' : '查看全部执行'}
            </Link>
          </header>
          <div className="history-origin">
            <span>会话 <code>{session.session_id}</code></span>
            <span>Agent <code>{detail.agent_id}</code> · 草稿 v{detail.version}</span>
          </div>
          {!showRuns ? <Messages detail={detail} /> : run && <>
            <nav className="history-turns" aria-label="会话内执行">
              {detail.runs.map((item, index) => <Link key={item.run_id} to="/runs"
                search={{ session_id: session.session_id, run_id: item.run_id }}
                data-selected={run.run_id === item.run_id} aria-current={run.run_id === item.run_id ? 'true' : undefined}>
                第 {index + 1} 轮 · {labels[item.status]}
              </Link>)}
            </nav>
            <RunDetail run={run} events={events} />
          </>}
        </article>
      </div>}
  </section>;
}
