import { useCallback, useState, type FormEvent } from 'react'
import { Inbox, RefreshCw } from 'lucide-react'
import { Alert } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Empty, EmptyMedia, EmptyTitle } from '@/components/ui/empty'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  Table, TableBody, TableCaption, TableCell, TableHead, TableHeader, TableRow,
} from '@/components/ui/table'
import { Hint } from '@/components/saas-ui/hint'
import { ListSkeleton } from '../components/saas-ui/data-list-page'
import { listLoginLogs, parseLoginLogFilters, type LoginLogFilter, type LoginLogFilterDraft, type LoginLogResult } from '../api/login-logs'
import { useListResult } from '../hooks/use-collection'
import { DateTimePicker } from '../components/saas-ui/date-time-picker'
import { ListFilter, Pagination } from '../components/saas-ui/list-controls'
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
    <SectionPage title='登录日志' subtitle='审计控制台登录、退出与限流拦截记录。' innerScroll footer={
      <Pagination total={data?.total ?? 0} page={page} pages={pages} disabled={loading} onPageChange={setPage} />
    }>
      <form className='login-log-filters' onSubmit={apply}>
        <Label>用户 ID
          <Input inputMode='numeric' value={draft.userId} placeholder='用户 ID'
            onChange={(event) => setDraft({ ...draft, userId: event.target.value })} />
        </Label>
        <Label>账号
          <Input value={draft.username} maxLength={64} placeholder='精确匹配'
            onChange={(event) => setDraft({ ...draft, username: event.target.value })} />
        </Label>
        <div className='login-log-result'>
          <ListFilter label='结果' value={draft.result} options={RESULTS}
            onSelect={(value) => setDraft({ ...draft, result: value as Draft['result'] })} />
        </div>
        <DateTimePicker label='开始时间（含）' value={draft.from} onChange={(from) => setDraft({ ...draft, from })} />
        <DateTimePicker label='结束时间（不含）' value={draft.to} onChange={(to) => setDraft({ ...draft, to })} />
        <Button type='submit'>筛选</Button>
        <Button type='button' variant='link' className='af-link-btn' onClick={clear}>清除筛选</Button>
        <Button type='button' variant='ghost' size='icon' aria-label='刷新' disabled={loading}
          onClick={reload}><RefreshCw size={15} /></Button>
      </form>
      {validation && <Alert variant='destructive' className='af-alert-box'>{validation}</Alert>}
      {error && <Alert variant='destructive' className='af-alert-box'>
        <span>{error}</span>
        <Button type='button' variant='outline' onClick={reload}>重试</Button>
      </Alert>}
      <div className='su-scroll su-results' aria-busy={loading}>
        {loading && !data ? <ListSkeleton title='登录日志' /> : data && (
          <Table className='su-table login-log-table' data-empty={!data.items.length}>
            <TableCaption className='sr-only mt-0'>登录日志列表</TableCaption>
            <TableHeader><TableRow>
              {['时间', '账号 / 用户 ID', '来源 IP', '事件', '结果', '原因'].map((label) =>
                <TableHead key={label} scope='col'>{label}</TableHead>)}
            </TableRow></TableHeader>
            <TableBody>
              {!data.items.length && <TableRow><TableCell colSpan={6}><Empty className='af-empty'>
                <EmptyMedia><Inbox size={24} aria-hidden='true' /></EmptyMedia>
                <EmptyTitle>{Object.values(filter).some(Boolean) ? '没有匹配的登录日志' : '暂无登录日志'}</EmptyTitle>
              </Empty></TableCell></TableRow>}
              {data.items.map((log) => <TableRow key={log.id}>
                <TableCell className='tabular-nums text-xs text-muted-foreground'>{formatTime(log.createdAt)}</TableCell>
                <TableCell><Hint text={log.username}><div className='af-name'>{log.username}</div></Hint>
                  <div className='af-detail af-mono'>{log.userId === null ? '—' : '#' + log.userId}</div></TableCell>
                <TableCell className='af-mono'>{log.sourceIp}</TableCell>
                <TableCell>{log.eventType === 'LOGIN' ? '登录' : log.eventType === 'LOGOUT' ? '退出' : log.eventType}</TableCell>
                <TableCell><Badge variant='secondary' className={'af-badge ' + (log.result === 'SUCCESS' ? 'af-badge-success'
                  : log.result === 'LOCKED' ? 'af-badge-warning' : 'af-badge-danger')}>
                  <span className='af-dot' aria-hidden='true' />
                  {RESULTS.find((option) => option.value === log.result)?.label ?? log.result}
                </Badge></TableCell>
                <TableCell className='text-xs text-muted-foreground'>{log.reasonCode ? REASONS[log.reasonCode] ?? log.reasonCode : '—'}</TableCell>
              </TableRow>)}
            </TableBody>
          </Table>
        )}
      </div>
    </SectionPage>
  )
}
