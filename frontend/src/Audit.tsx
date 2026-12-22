import { useEffect, useRef, useState } from 'react';
import { Button } from '@base-ui/react/button';
import createClient from 'openapi-fetch';
import type { components, paths } from './api';
import { HugeiconsIcon } from '@hugeicons/react';
import { Search01Icon } from '@hugeicons/core-free-icons';
import { ListLoading, RefreshButton } from './ListControls';
import { RequestError } from './RequestError';
import { AdminDialog } from './AdminDialog';
import { actionLabel, reasonLabel } from './auditLabels';
import './audit.css';

type Entry = components['schemas']['AuditEntry'];
type Page = components['schemas']['AuditPage'];
const client = createClient<paths>();
const outcomes = { allow: '允许', deny: '拒绝', success: '成功', failure: '失败', unknown: '未知' };

function outcome(entry: Entry) {
  const value = entry.decision ?? entry.result;
  return value ? outcomes[value] : '未记录';
}

function time(value: string) {
  return new Date(value).toLocaleString('zh-CN', { hour12: false });
}

export function Audit({ refreshSession }: { refreshSession: (action: 'current') => void }) {
  const searchInput = useRef<HTMLInputElement>(null);
  const [input, setInput] = useState('');
  const [requestId, setRequestId] = useState('');
  const [cursors, setCursors] = useState<(string | undefined)[]>([undefined]);
  const [revision, setRevision] = useState(0);
  const [page, setPage] = useState<Page>();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string>();
  const [selected, setSelected] = useState<Entry>();
  const before = cursors[cursors.length - 1];

  useEffect(() => {
    let active = true;
    const controller = new AbortController();
    setLoading(true);
    setError(undefined);
    async function load() {
      try {
        const result = await client.POST('/api/audit/query', {
          body: { ...(requestId ? { request_id: requestId } : {}), ...(before ? { before } : {}) },
          signal: controller.signal,
        });
        if (!active) return;
        if (result.response.status === 401) {
          refreshSession('current');
          return;
        }
        if (result.error) {
          if (result.response.status === 403) { setPage(undefined); setSelected(undefined); }
          setError(`${result.error.error} · 请求 ID ${result.error.request_id}`);
          return;
        }
        setPage(result.data);
      } catch {
        if (active) {
          setError('无法读取审计日志，请检查网络连接。');
        }
      } finally {
        if (active) setLoading(false);
      }
    }
    void load();
    return () => { active = false; controller.abort(); };
  }, [requestId, before, revision, refreshSession]);

  function search(value: string) {
    if (value !== requestId || before) setPage(undefined);
    setSelected(undefined);
    setRequestId(value);
    setCursors([undefined]);
    setRevision(n => n + 1);
  }

  function reset() {
    setInput('');
    search('');
    searchInput.current?.focus();
  }
  const refresh = () => setRevision(n => n + 1);

  return <section className="console-page audit-page">
    <header className="page-heading"><h1>审计日志</h1></header>
    <form className="list-tools audit-filter" onSubmit={event => { event.preventDefault(); search(input.trim()); }}>
      <label className="list-search">
        <HugeiconsIcon icon={Search01Icon} size={16} />
        <input ref={searchInput} aria-label="请求 ID" type="search" value={input} onChange={event => setInput(event.target.value)} placeholder="按完整请求 ID 查询" />
      </label>
      <Button className="action primary" type="submit" disabled={loading}>查询</Button>
      <Button className="action" type="button" onClick={reset} disabled={!input && !requestId}>重置</Button>
      <RefreshButton busy={loading} refresh={refresh} />
    </form>
    {requestId && <p className="audit-applied">当前请求 ID <code>{requestId}</code></p>}
    {error && <RequestError message={(page ? '刷新失败，仍显示上次结果。' : '') + error} retry={refresh} />}
    {!page && loading && <ListLoading>正在读取审计日志…</ListLoading>}
    {page && page.records.length > 0 && <div className="list-frame audit-scroll" aria-busy={loading}>
        <table aria-label="审计日志"><thead><tr><th>时间</th><th>操作</th><th>操作人</th><th>决定 / 结果</th><th>目标</th><th>操作详情</th></tr></thead>
          <tbody>{page.records.map(entry => <tr key={entry.audit_id}>
            <td>{time(entry.occurred_at)}</td><td>{actionLabel(entry.action)}</td>
            <td><code>{entry.principal_id}</code></td><td><span className="audit-outcome" data-value={entry.decision ?? entry.result}>{outcome(entry)}</span></td>
            <td><code>{entry.target_id}</code></td>
            <td><div className="list-actions"><Button className="action list-link" onClick={() => setSelected(entry)}>详情</Button></div></td>
          </tr>)}</tbody></table>
      </div>}
    {page?.records.length === 0 && <div className="list-empty">
      <p>{requestId ? '未找到匹配的记录，请核对请求 ID。' : '当前范围暂无审计记录。'}</p>
      {requestId && <Button className="action" onClick={reset}>清除查询</Button>}
    </div>}
    <footer className="audit-pagination list-count">
      {page && <span>本页 {page.records.length} 条记录</span>}
      <span className="ml-auto">第 {cursors.length} 页</span>
      <Button className="action" disabled={loading || cursors.length === 1} onClick={() => {
        setPage(undefined); setCursors(old => old.slice(0, -1));
      }}>上一页</Button>
      <Button className="action" disabled={loading || !page?.next_before} onClick={() => {
        const next = page?.next_before;
        if (next) { setPage(undefined); setCursors(old => [...old, next]); }
      }}>下一页</Button>
    </footer>
    {selected && <AdminDialog drawer title="审计详情" description={`${actionLabel(selected.action)} · ${time(selected.occurred_at)}`} busy={false} cancel={() => setSelected(undefined)}>
      <dl className="audit-facts">
        {[
          ['主体类型', selected.principal_kind === 'user' ? '用户' : '服务'],
          ['主体 ID', selected.principal_id], ['范围', selected.scope], ['目标 ID', selected.target_id],
          ['访问决定', selected.decision && outcomes[selected.decision]],
          ['操作结果', selected.result && outcomes[selected.result]],
          ['原因', selected.reason_code && reasonLabel(selected.reason_code)],
          ['请求 ID', selected.request_id], ['会话 ID', selected.session_id],
          ['执行 ID', selected.run_id], ['审计 ID', selected.audit_id],
        ].map(([label, value]) => value && <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
      </dl>
      <div className="admin-footer">
        <Button className="action" onClick={() => setSelected(undefined)}>关闭</Button>
        <Button className="action primary" onClick={() => {
          setInput(selected.request_id);
          search(selected.request_id);
          searchInput.current?.focus();
        }}>查询同一请求</Button>
      </div>
    </AdminDialog>}
  </section>;
}
