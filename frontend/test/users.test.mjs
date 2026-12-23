import assert from 'node:assert/strict'
import { after, test } from 'node:test'
import { createServer } from 'vite'

const server = await createServer({ configFile: false, optimizeDeps: { noDiscovery: true, include: [] }, server: { middlewareMode: true, ws: false }, appType: 'custom' })
after(() => server.close())
const users = await server.ssrLoadModule('/src/api/users.ts')
const client = await server.ssrLoadModule('/src/api/client.ts')
const auth = await server.ssrLoadModule('/src/utils/auth.ts')
const current = { id: 1, username: 'example', displayName: '示例', role: 'SUPER_ADMIN', mustChangePassword: false }
const ok = (data) => Response.json({ code: 'OK', message: 'success', data })

test('用户分页查询与管理写入使用契约字段和 CSRF', async () => {
  const original = globalThis.fetch
  const calls = []
  auth.setCurrentUser(current)
  client.discardCsrf()
  globalThis.fetch = async (path, options) => {
    calls.push({ path, options })
    if (path === '/api/auth/csrf') return ok({ headerName: 'X-CSRF-TOKEN', token: 'test-token' })
    if (path === '/api/auth/me') return ok(current)
    return ok(path.startsWith('/api/admin/users?') ? { items: [], total: 0, page: 2, pageSize: 20 } : null)
  }
  try {
    await users.listUsers({ keyword: '示例', role: 'ADMIN', enabled: false, page: 2, pageSize: 20 })
    await users.createUser({ username: 'example', displayName: '示例', role: 'ADMIN', temporaryPassword: 'temporary-password' })
    await users.updateUser(2, { displayName: '新名称', role: 'SUPER_ADMIN' })
    await users.setUserEnabled(2, false)
    await users.resetUserPassword(2, 'temporary-password')
    const query = new URL(calls[0].path, 'http://localhost').searchParams
    assert.equal(query.get('enabled'), 'false')
    assert.equal(query.get('role'), 'ADMIN')
    assert.equal(query.get('page'), '2')
    const writes = calls.filter(({ options }) => options.method && options.method !== 'GET')
    assert.deepEqual(writes.map(({ path, options }) => [options.method, path]), [
      ['POST', '/api/admin/users'], ['PUT', '/api/admin/users/2'],
      ['PATCH', '/api/admin/users/2/enabled'], ['POST', '/api/admin/users/2/reset-password'],
    ])
    assert.ok(writes.every(({ options }) => options.headers['X-CSRF-TOKEN'] === 'test-token'))
    assert.deepEqual(JSON.parse(writes[2].options.body), { enabled: false })
    assert.deepEqual(JSON.parse(writes[3].options.body), { temporaryPassword: 'temporary-password' })
  } finally {
    globalThis.fetch = original
    client.discardCsrf()
    auth.clearCurrentUser()
  }
})
