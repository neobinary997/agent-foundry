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
