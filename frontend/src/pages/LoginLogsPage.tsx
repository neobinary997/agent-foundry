import { useCallback, useState, type FormEvent } from 'react'
import { ChevronLeft, ChevronRight, Inbox, RefreshCw } from 'lucide-react'
import { listLoginLogs, parseLoginLogFilters, type LoginLogFilter, type LoginLogFilterDraft, type LoginLogResult } from '../api/login-logs'
import { useListResult } from '../hooks/use-collection'
import { ListFilter } from '../components/saas-ui/list-controls'
import { SectionPage } from '../components/saas-ui/section-page'
import './login-logs.css'

const RESULTS: { value: LoginLogResult; label: string }[] = [
  { value: 'SUCCESS', label: '成功' },
  { value: 'FAILURE', label: '失败' },
  { value: 'LOCKED', label: '限流' },
]
const REASONS: Record<string, string> = {
  BAD_CREDENTIALS: '凭据错误',
  UNKNOWN_USER: '账号不存在',
  DISABLED: '账号已停用',
  LIMIT_REACHED: '触发限制',
  RATE_LIMITED: '限制期间',
}
const PAGE_SIZE = 20
type Draft = LoginLogFilterDraft
const EMPTY: Draft = { userId: '', username: '', result: '', from: '', to: '' }

function formatTime(value: string) {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN', { hour12: false })
}

export function LoginLogsPage() {
  const [draft, setDraft] = useState<Draft>(EMPTY)
  const [filter, setFilter] = useState<LoginLogFilter>({})
  const [validation, setValidation] = useState<string | null>(null)
  const [page, setPage] = useState(1)
  const load = useCallback((signal: AbortSignal) =>
    listLoginLogs({ ...filter, page, pageSize: PAGE_SIZE }, signal), [filter, page])
  const { data, loading, error, reload } = useListResult(load)

  function apply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    try {
      const next = parseLoginLogFilters(draft)
      setValidation(null)
      setFilter(next)
      setPage(1)
    } catch (failure) {
      setValidation(failure instanceof Error ? failure.message : '筛选条件无效')
    }
  }

  function clear() {
    setDraft(EMPTY)
    setFilter({})
    setPage(1)
    setValidation(null)
  }

  const pages = Math.max(1, Math.ceil((data?.total ?? 0) / PAGE_SIZE))
  return (
    <SectionPage title='登录日志' innerScroll footer={
      <nav className='su-pagination' aria-label='分页'>
        <span>共 {data?.total ?? 0} 条</span>
        <button type='button' className='su-icon-button' aria-label='上一页' disabled={loading || page <= 1}
          onClick={() => setPage(page - 1)}><ChevronLeft size={16} /></button>
        <span className='su-page-index' aria-live='polite'>{page} / {pages}</span>
        <button type='button' className='su-icon-button' aria-label='下一页' disabled={loading || page >= pages}
          onClick={() => setPage(page + 1)}><ChevronRight size={16} /></button>
      </nav>
    }>
      <form className='login-log-filters' onSubmit={apply}>
        <label>用户 ID
          <input inputMode='numeric' value={draft.userId} placeholder='用户 ID'
            onChange={(event) => setDraft({ ...draft, userId: event.target.value })} />
        </label>
        <label>账号
          <input value={draft.username} maxLength={64} placeholder='精确匹配'
            onChange={(event) => setDraft({ ...draft, username: event.target.value })} />
        </label>
        <div className='login-log-result'>
          <ListFilter label='结果' value={draft.result} options={RESULTS}
            onSelect={(value) => setDraft({ ...draft, result: value as Draft['result'] })} />
        </div>
        <label>开始时间（含）
          <input type='datetime-local' step='1' value={draft.from}
            onChange={(event) => setDraft({ ...draft, from: event.target.value })} />
        </label>
        <label>结束时间（不含）
          <input type='datetime-local' step='1' value={draft.to}
            onChange={(event) => setDraft({ ...draft, to: event.target.value })} />
        </label>
        <button type='submit' className='su-primary'>筛选</button>
        <button type='button' className='af-link-btn' onClick={clear}>清除筛选</button>
        <button type='button' className='su-icon-button' aria-label='刷新' disabled={loading}
          onClick={reload}><RefreshCw size={15} /></button>
      </form>
      {validation && <div className='af-alert-box' role='alert'>{validation}</div>}
      {error && <div className='af-alert-box' role='alert'>
        <span>{error}</span>
        <button type='button' onClick={reload}>重试</button>
      </div>}
      <div className='su-scroll su-results' aria-busy={loading}>
        {loading && !data ? <div className='af-skeleton-list' role='status' aria-label='正在加载登录日志'>
          {[1, 2, 3].map((key) => <div key={key} className='af-skeleton-row' aria-hidden='true' />)}
        </div> : data && (
          <table className='su-table login-log-table' data-empty={!data.items.length}>
            <caption className='su-sr'>登录日志列表</caption>
            <thead><tr>
              {['时间', '账号 / 用户 ID', '来源 IP', '事件', '结果', '原因'].map((label) =>
                <th key={label} scope='col'>{label}</th>)}
            </tr></thead>
            <tbody>
              {!data?.items.length && <tr><td colSpan={6}><div className='af-empty'>
                <Inbox size={24} aria-hidden='true' /><strong>{Object.values(filter).some(Boolean) ? '没有匹配的登录日志' : '暂无登录日志'}</strong>
              </div></td></tr>}
              {data.items.map((log) => <tr key={log.id}>
                <td>{formatTime(log.createdAt)}</td>
                <td><div className='af-truncate' title={log.username}>{log.username}</div>
                  <div className='af-muted'>{log.userId === null ? '—' : '#' + log.userId}</div></td>
                <td className='af-mono'>{log.sourceIp}</td>
                <td>{log.eventType === 'LOGIN' ? '登录' : log.eventType === 'LOGOUT' ? '退出' : log.eventType}</td>
                <td><span className={'af-badge ' + (log.result === 'SUCCESS' ? 'af-badge-success'
                  : log.result === 'LOCKED' ? 'af-badge-warning' : 'af-badge-danger')}>
                  {RESULTS.find((option) => option.value === log.result)?.label ?? log.result}
                </span></td>
                <td>{log.reasonCode ? REASONS[log.reasonCode] ?? log.reasonCode : '—'}</td>
              </tr>)}
            </tbody>
          </table>
        )}
      </div>
    </SectionPage>
  )
}
