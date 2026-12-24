import assert from 'node:assert/strict'
import { after, test } from 'node:test'
import { createServer } from 'vite'

const server = await createServer({ configFile: false, optimizeDeps: { noDiscovery: true, include: [] }, server: { middlewareMode: true, ws: false }, appType: 'custom' })
after(() => server.close())
const { listLoginLogs, parseLoginLogFilters } = await server.ssrLoadModule('/src/api/login-logs.ts')
const empty = { userId: '', username: '', result: '', from: '', to: '' }

test('筛选时间按本地时区转换为 UTC，允许单边边界', () => {
  const from = '2026-01-01T08:00:00'
  const to = '2026-01-02T08:00:00'
  const filter = parseLoginLogFilters({ ...empty, userId: ' 12 ', username: ' Alice ', result: 'LOCKED', from, to })
  assert.deepEqual(filter, { userId: '12', username: 'Alice', result: 'LOCKED', from: new Date(from).toISOString(), to: new Date(to).toISOString() })
  assert.equal(parseLoginLogFilters({ ...empty, to }).from, undefined)
  assert.equal(parseLoginLogFilters({ ...empty, from }).to, undefined)
})

test('拒绝无效账号、用户 ID 和非递增时间范围', () => {
  for (const change of [{ userId: '0' }, { userId: '1.5' }, { username: 'a b' }, { from: 'invalid' },
    { from: '2026-01-02T08:00', to: '2026-01-02T08:00' },
    { from: '2026-01-03T08:00', to: '2026-01-02T08:00' }]) {
    assert.throws(() => parseLoginLogFilters({ ...empty, ...change }))
  }
})

test('日志查询传递全部条件、分页和取消信号', async () => {
  const original = globalThis.fetch
  const controller = new AbortController()
  let request
  globalThis.fetch = async (path, options) => {
    request = { path, options }
    return Response.json({ code: 'OK', message: 'success', data: { items: [], total: 0, page: 2, pageSize: 20 } })
  }
  try {
    const result = await listLoginLogs({ userId: '12', username: 'alice', result: 'FAILURE', from: '2026-01-01T00:00:00Z', to: '2026-01-02T00:00:00Z', page: 2 }, controller.signal)
    const url = new URL(request.path, 'http://localhost')
    assert.equal(url.pathname, '/api/admin/login-logs')
    assert.deepEqual(Object.fromEntries(url.searchParams), { userId: '12', username: 'alice', result: 'FAILURE', from: '2026-01-01T00:00:00Z', to: '2026-01-02T00:00:00Z', page: '2', pageSize: '20' })
    assert.equal(request.options.signal, controller.signal)
    assert.equal(result.page, 2)
  } finally {
    globalThis.fetch = original
  }
})

test('日期选择器保留本地日期与秒，拒绝不完整或越界的时间', async () => {
  const { localDateTime } = await server.ssrLoadModule('/src/components/saas-ui/date-time-picker.tsx')
  const day = new Date(2028, 1, 29, 12)
  const from = localDateTime(day, [0, 1, 2])
  const to = localDateTime(day, [23, 59, 59])
  assert.equal(from, '2028-02-29T00:01:02')
  assert.equal(to, '2028-02-29T23:59:59')
  assert.equal(parseLoginLogFilters({ ...empty, from, to }).from, new Date(2028, 1, 29, 0, 1, 2).toISOString())
  for (const time of [[null, 5, 0], [24, 0, 0], [0, 60, 0], [0, 0, 60]]) {
    assert.equal(localDateTime(day, time), '')
  }
})
