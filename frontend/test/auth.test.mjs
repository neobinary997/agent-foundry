import assert from 'node:assert/strict'
import { after, test } from 'node:test'
import { createServer } from 'vite'

const server = await createServer({ configFile: false, optimizeDeps: { noDiscovery: true, include: [] }, server: { middlewareMode: true }, appType: 'custom' })
after(() => server.close())
const client = await server.ssrLoadModule('/src/api/client.ts')
const auth = await server.ssrLoadModule('/src/api/auth.ts')
const store = await server.ssrLoadModule('/src/utils/auth.ts')
const user = { id: 1, username: 'admin', displayName: '管理员', role: 'ADMIN', mustChangePassword: false }
const ok = (data) => Response.json({ code: 'OK', message: 'success', data })
const fail = (status, code) => Response.json({ code, message: code, data: null }, { status })
const token = (value) => ok({ headerName: 'X-CSRF-TOKEN', token: value })

async function withFetch(handler, run) {
  const original = globalThis.fetch
  client.discardCsrf()
  store.clearCurrentUser()
  const calls = []
  globalThis.fetch = async (path, options) => {
    calls.push({ path, options })
    assert.equal(options.credentials, 'same-origin')
    return handler(path, options)
  }
  try { await run(calls) } finally {
    globalThis.fetch = original
    client.discardCsrf()
    store.clearCurrentUser()
  }
}

test('return paths are limited to known internal pages', () => {
  assert.equal(store.safeReturnPath('/playground?agentId=2#reply'), '/playground?agentId=2#reply')
  for (const path of ['//evil.example', '/\\evil.example', 'https://evil.example', '/login', '/unknown', null]) {
    assert.equal(store.safeReturnPath(path), '/providers')
  }
})

test('login, writes and logout rotate CSRF tokens and restore identity', async () => {
  let tokens = 0
  await withFetch((path, options) => {
    if (path === '/api/auth/csrf') return token('token-' + ++tokens)
    if (path === '/api/auth/me') return ok(user)
    assert.equal(options.headers['X-CSRF-TOKEN'], path === '/api/auth/login' ? 'token-1' : 'token-2')
    return path === '/api/auth/login' ? ok(user) : ok(null)
  }, async () => {
    await auth.restoreIdentity()
    assert.equal(store.getAuthState().user.id, 1)
    store.clearCurrentUser()
    await auth.login('admin', 'example')
    await client.apiRequest('/api/admin/example', { method: 'POST' })
    await auth.logout()
    assert.equal(store.getAuthState().status, 'anonymous')
    assert.equal(tokens, 2)
  })
})

test('CSRF failure rechecks identity without replaying the write', async () => {
  let tokens = 0
  await withFetch((path) => {
    if (path === '/api/auth/csrf') return token('token-' + ++tokens)
    if (path === '/api/auth/me') return ok({ ...user, id: 2 })
    return fail(403, 'CSRF_INVALID')
  }, async (calls) => {
    store.setCurrentUser(user)
    await assert.rejects(client.apiRequest('/api/admin/example', { method: 'POST' }), { code: 'CSRF_INVALID' })
    assert.equal(store.getAuthState().user.id, 2)
    assert.equal(calls.filter(({ path }) => path === '/api/admin/example').length, 1)
    assert.equal(tokens, 2)
  })
})

test('failed identity recheck blocks further writes', async () => {
  await withFetch((path) => {
    if (path === '/api/auth/csrf') return token('token')
    if (path === '/api/auth/me') throw new Error('offline')
    return fail(403, 'CSRF_INVALID')
  }, async () => {
    store.setCurrentUser(user)
    await assert.rejects(client.apiRequest('/api/admin/example', { method: 'POST' }), { code: 'NETWORK_ERROR' })
    assert.equal(store.getAuthState().status, 'error')
    assert.equal(store.getAuthState().user, null)
  })
})

test('forbidden keeps identity, password requirement restricts it, unauthenticated clears it', async () => {
  let code = 'FORBIDDEN'
  await withFetch(() => fail(code === 'UNAUTHENTICATED' ? 401 : 403, code), async () => {
    store.setCurrentUser(user)
    await assert.rejects(client.apiRequest('/api/admin/example'), { code })
    assert.equal(store.getAuthState().user.mustChangePassword, false)
    code = 'PASSWORD_CHANGE_REQUIRED'
    await assert.rejects(client.apiRequest('/api/admin/example'), { code })
    assert.equal(store.getAuthState().user.mustChangePassword, true)
    code = 'UNAUTHENTICATED'
    await assert.rejects(client.apiRequest('/api/admin/example'), { code })
    assert.equal(store.getAuthState().user, null)
  })
})

test('late failures cannot clear a newer identity', async () => {
  let resolve
  await withFetch(() => new Promise((r) => { resolve = r }), async () => {
    store.setCurrentUser(user)
    const pending = client.apiRequest('/api/admin/example')
    store.clearCurrentUser()
    store.setCurrentUser({ ...user, id: 2 })
    resolve(fail(401, 'UNAUTHENTICATED'))
    await assert.rejects(pending, { code: 'UNAUTHENTICATED' })
    assert.equal(store.getAuthState().user.id, 2)
  })
})

test('failed password verification preserves login and successful change clears it', async () => {
  let valid = false
  await withFetch((path) => {
    if (path === '/api/auth/csrf') return token('token')
    return valid ? ok(null) : fail(400, 'CURRENT_PASSWORD_INVALID')
  }, async () => {
    store.setCurrentUser({ ...user, mustChangePassword: true })
    await assert.rejects(auth.changePassword('old', 'new'), { code: 'CURRENT_PASSWORD_INVALID' })
    assert.equal(store.getAuthState().user.id, 1)
    valid = true
    await auth.changePassword('old', 'new')
    assert.equal(store.getAuthState().status, 'anonymous')
  })
})

test('SSE keeps its abort signal and checks pre-stream JSON errors without replay', async () => {
  const stream = '/api/playground/chat/stream'
  const controller = new AbortController()
  const options = { method: 'POST', body: { message: 'sample' }, signal: controller.signal }
  let status = 200
  await withFetch((path, init) => {
    if (path === '/api/auth/csrf') return token('sample')
    assert.equal(path, stream)
    assert.equal(init.signal, controller.signal)
    assert.equal(init.headers['X-CSRF-TOKEN'], 'sample')
    assert.match(init.headers.Accept, /text\/event-stream/)
    if (status === 200) return new Response('data: {}\n\n', { headers: { 'Content-Type': 'text/event-stream; charset=utf-8' } })
    return fail(status, status === 401 ? 'UNAUTHENTICATED' : 'FORBIDDEN')
  }, async (calls) => {
    store.setCurrentUser({ ...user, role: 'SUPER_ADMIN' })
    const response = await client.apiStream(stream, options)
    assert.equal(await response.text(), 'data: {}\n\n')
    status = 403
    await assert.rejects(client.apiStream(stream, options), { code: 'FORBIDDEN' })
    assert.equal(store.getAuthState().user.role, 'SUPER_ADMIN')
    status = 401
    await assert.rejects(client.apiStream(stream, options), { code: 'UNAUTHENTICATED' })
    assert.equal(store.getAuthState().user, null)
    assert.equal(calls.filter(call => call.path === stream).length, 3)
  })
})

test('me can recover from a network error, then login enforces the server password flag', async () => {
  let offline = true
  await withFetch(path => {
    if (offline) throw new Error('offline')
    if (path === '/api/auth/me') return fail(401, 'UNAUTHENTICATED')
    if (path === '/api/auth/csrf') return token('sample')
    return ok({ ...user, mustChangePassword: true })
  }, async () => {
    await auth.restoreIdentity()
    assert.equal(store.getAuthState().status, 'error')
    offline = false
    await auth.restoreIdentity()
    assert.equal(store.getAuthState().status, 'anonymous')
    await auth.login('admin', 'sample')
    assert.equal(store.getAuthState().user.mustChangePassword, true)
  })
})
