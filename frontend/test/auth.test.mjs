import assert from 'node:assert/strict'
import { after, test } from 'node:test'
import { createServer } from 'vite'

const server = await createServer({ configFile: false, optimizeDeps: { noDiscovery: true, include: [] }, server: { middlewareMode: true, ws: false }, appType: 'custom' })
after(() => server.close())
const client = await server.ssrLoadModule('/src/api/client.ts')
const auth = await server.ssrLoadModule('/src/api/auth.ts')
const store = await server.ssrLoadModule('/src/utils/auth.ts')
const knowledge = await server.ssrLoadModule('/src/api/knowledge.ts')
const providers = await server.ssrLoadModule('/src/api/providers.ts')
const mcp = await server.ssrLoadModule('/src/api/mcp.ts')
const skills = await server.ssrLoadModule('/src/api/skills.ts')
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
  assert.equal(store.safeReturnPath('/'), '/')
  assert.equal(store.safeReturnPath('/playground?agentId=2#reply'), '/playground?agentId=2#reply')
  assert.equal(store.safeReturnPath('/users'), '/users')
  assert.equal(store.safeReturnPath('/skills?enabled=false'), '/skills?enabled=false')
  assert.equal(store.safeReturnPath('/knowledge-bases?id=8&tab=search'), '/knowledge-bases?id=8&tab=search')
  assert.equal(store.safeReturnPath('/login-logs?page=2'), '/login-logs?page=2')
  for (const path of ['//evil.example', '/\\evil.example', 'https://evil.example', '/login', '/unknown', null]) {
    assert.equal(store.safeReturnPath(path), '/')
  }
})

test('技能导入使用 multipart，修改携带版本并保留二进制资源，导出只接受 ZIP', async () => {
  const file = new File(['zip'], 'weekly-report.zip')
  const signal = new AbortController().signal
  await withFetch(path => {
    if (path === '/api/auth/csrf') return token('skill')
    if (path === '/api/auth/me') return ok(user)
    if (path.endsWith('/export')) return new Response('zip', { headers: { 'Content-Type': 'application/zip' } })
    return ok({ id: 7, enabled: false, version: 2 })
  }, async calls => {
    store.setCurrentUser(user)
    await skills.listSkills(signal, '周报', 'false')
    assert.equal(calls.at(-1).path, '/api/admin/skills?keyword=%E5%91%A8%E6%8A%A5&enabled=false')
    const imported = await skills.importSkill(file, signal)
    const { path, options } = calls.at(-1)
    assert.equal(path, '/api/admin/skills/import')
    assert.equal(options.headers['X-CSRF-TOKEN'], 'skill')
    assert.equal(options.headers['Content-Type'], undefined)
    assert.equal(options.body.get('file').name, file.name)
    const resources = [{ path: 'assets/logo.png', content: null }, { path: 'references/guide.md', content: '正文' }]
    const draft = { markdown: '技能说明', resources: resources.map(resource => ({ ...resource, size: 7 })), enabled: true }
    await skills.saveSkill(draft, imported)
    assert.equal(calls.at(-1).path, '/api/admin/skills/7')
    assert.equal(calls.at(-1).options.method, 'PUT')
    assert.deepEqual(JSON.parse(calls.at(-1).options.body), { ...draft, resources, version: 2, previousEnabled: false })
    await skills.toggleSkill(7, true, imported)
    assert.deepEqual(JSON.parse(calls.at(-1).options.body), { enabled: true, version: 2 })
    const zip = await skills.exportSkill(7, signal)
    assert.equal(calls.at(-1).path, '/api/admin/skills/7/export')
    assert.equal(await zip.text(), 'zip')
  })
  await withFetch(() => ok({}), async () => {
    await assert.rejects(skills.exportSkill(7, signal), { code: 'INVALID_ZIP' })
  })
})

test('手动上传原件复用身份核验与 CSRF，保留文件名和原始内容，由浏览器添加 multipart 边界', async () => {
  const file = new File(['# 使用说明'], '说明.md', { type: 'text/markdown' })
  await withFetch((path) => {
    if (path === '/api/auth/csrf') return token('upload')
    if (path === '/api/auth/me') return ok(user)
    return ok({ id: 2, status: 'PENDING' })
  }, async (calls) => {
    await assert.rejects(knowledge.uploadDocument(7, file), { code: 'SESSION_CHANGED' })
    assert.equal(calls.length, 0)
    store.setCurrentUser(user)
    const { status } = await knowledge.uploadDocument(7, file)
    assert.equal(status, 'PENDING')
    const { path, options } = calls.at(-1)
    assert.equal(path, '/api/admin/knowledge-bases/7/documents')
    assert.equal(options.method, 'POST')
    assert.equal(options.headers['Content-Type'], undefined)
    assert.equal(options.headers['X-CSRF-TOKEN'], 'upload')
    assert.ok(options.body instanceof FormData)
    assert.equal(options.body.get('file').name, '说明.md')
    assert.equal(await options.body.get('file').text(), '# 使用说明')
  })
})

test('检索测试只发送指定知识库的问题和参数，分页预览按知识库与文档限定', async () => {
  await withFetch((path) => {
    if (path === '/api/auth/csrf') return token('search')
    if (path === '/api/auth/me') return ok(user)
    return ok({ hits: [], durationMs: 5 })
  }, async (calls) => {
    store.setCurrentUser(user)
    const filters = { query: '使用说明', topK: 3, minScore: 0 }
    const { signal } = new AbortController()
    const result = await knowledge.searchKnowledge(12, filters, signal)
    assert.deepEqual(result.hits, [])
    const { path, options } = calls.at(-1)
    assert.equal(path, '/api/admin/knowledge-bases/12/search')
    assert.equal(options.method, 'POST')
    assert.equal(options.headers['Content-Type'], 'application/json')
    assert.equal(options.headers['X-CSRF-TOKEN'], 'search')
    assert.equal(options.signal, signal)
    assert.deepEqual(JSON.parse(options.body), filters)
    await knowledge.listChunks(12, 2, 3, signal)
    assert.equal(calls.at(-1).path, '/api/admin/knowledge-bases/12/documents/2/chunks?page=3&pageSize=10')
  })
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
  let identities = 0
  await withFetch((path) => {
    if (path === '/api/auth/csrf') return token('token-' + ++tokens)
    if (path === '/api/auth/me') return ok({ ...user, id: ++identities === 1 ? 1 : 2 })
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
  let identities = 0
  await withFetch((path) => {
    if (path === '/api/auth/csrf') return token('token')
    if (path === '/api/auth/me') {
      if (++identities === 1) return ok(user)
      throw new Error('offline')
    }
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
    if (path === '/api/auth/me') return ok({ ...user, mustChangePassword: true })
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
    if (path === '/api/auth/me') return ok({ ...user, role: 'SUPER_ADMIN' })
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

test('anonymous login CSRF failure preserves original error and refreshes token without replay', async () => {
  let tokens = 0
  await withFetch(path => {
    if (path === '/api/auth/csrf') return token('token-' + ++tokens)
    if (path === '/api/auth/me') return fail(401, 'UNAUTHENTICATED')
    return fail(403, 'CSRF_INVALID')
  }, async calls => {
    await assert.rejects(auth.login('admin', 'sample'), { code: 'CSRF_INVALID' })
    assert.equal(tokens, 2)
    assert.equal(calls.filter(c => c.path === '/api/auth/login').length, 1)
    assert.equal(store.getAuthState().status, 'anonymous')
  })
})

test('another tab changing identity clears state before restore and blocks an old write', async () => {
  const previousWindow = globalThis.window
  const values = new Map()
  const events = new Map()
  globalThis.window = {
    localStorage: {
      getItem: key => values.get(key) ?? null,
      setItem: (key, value) => values.set(key, value),
    },
    addEventListener: (name, fn) => events.set(name, fn),
    removeEventListener: name => events.delete(name),
  }
  let refresh
  let stop
  try {
    await withFetch(path => {
      if (path === '/api/auth/csrf') return token('old-token')
      if (path === '/api/auth/me') return ok({ ...user, id: 2 })
      throw new Error('old write must not be sent')
    }, async calls => {
      store.setCurrentUser(user)
      stop = store.watchAuthChanges(() => {
        client.discardCsrf()
        assert.equal(store.getAuthState().user, null)
        refresh = auth.restoreIdentity()
      })
      values.set('auth-change', 'another-tab')
      // The storage event may still be queued when the old tab submits.
      await assert.rejects(client.apiRequest('/api/admin/example', { method: 'POST' }), { code: 'SESSION_CHANGED' })
      await refresh
      assert.equal(store.getAuthState().user.id, 2)
      assert.equal(calls.filter(c => c.path === '/api/admin/example').length, 0)
      values.set('auth-change', 'logout')
      events.get('storage')({ key: 'auth-change' })
      assert.equal(store.getAuthState().user, null)
      await refresh
    })
  } finally {
    stop?.()
    if (previousWindow === undefined) delete globalThis.window
    else globalThis.window = previousWindow
  }
})

test('a token from a newer cookie cannot authorize an old page before the storage event', async () => {
  await withFetch(path => {
    if (path === '/api/auth/csrf') return token('new-session-token')
    if (path === '/api/auth/me') return ok({ ...user, id: 2 })
    throw new Error('write must not be sent')
  }, async calls => {
    store.setCurrentUser(user)
    await assert.rejects(client.apiRequest('/api/playground/sessions', { method: 'POST' }), { code: 'SESSION_CHANGED' })
    assert.equal(store.getAuthState().user.id, 2)
    assert.equal(calls.some(c => c.path === '/api/playground/sessions'), false)
  })
})

test('a delayed session creation cannot continue into a stream after identity changes', async () => {
  let resolve
  await withFetch(path => {
    if (path === '/api/auth/csrf') return token('old-token')
    if (path === '/api/auth/me') return ok(user)
    if (path === '/api/playground/sessions') return new Promise(r => { resolve = r })
    throw new Error('stream must not be sent')
  }, async calls => {
    store.setCurrentUser(user)
    const pending = client.apiRequest('/api/playground/sessions', { method: 'POST' })
      .then(() => client.apiStream('/api/playground/chat/stream', { method: 'POST' }))
    while (!resolve) await new Promise(r => setImmediate(r))
    store.clearCurrentUser()
    store.setCurrentUser({ ...user, id: 2 })
    resolve(ok({ sessionKey: 'old-session' }))
    await assert.rejects(pending, { code: 'SESSION_CHANGED' })
    assert.equal(calls.some(c => c.path === '/api/playground/chat/stream'), false)
  })
})

test('each marker change invalidates an earlier identity restore while loading', async () => {
  const previousWindow = globalThis.window
  const values = new Map()
  const events = new Map()
  globalThis.window = {
    localStorage: { getItem: key => values.get(key) ?? null, setItem: (key, value) => values.set(key, value) },
    addEventListener: (name, fn) => events.set(name, fn),
    removeEventListener: name => events.delete(name),
  }
  const responses = []
  const requests = []
  let stop
  try {
    await withFetch(path => {
      assert.equal(path, '/api/auth/me')
      return new Promise(resolve => responses.push(resolve))
    }, async () => {
      store.syncAuthMarker()
      stop = store.watchAuthChanges(() => {
        client.discardCsrf()
        requests.push(auth.restoreIdentity())
      })
      const initial = auth.restoreIdentity()
      for (const marker of ['first', 'second']) {
        values.set('auth-change', marker)
        events.get('storage')({ key: 'auth-change' })
      }
      assert.equal(responses.length, 3)
      responses[1](ok({ ...user, id: 2 }))
      responses[0](ok(user))
      await initial
      await requests[0]
      assert.equal(store.getAuthState().status, 'loading')
      responses[2](ok({ ...user, id: 3 }))
      await requests[1]
      assert.equal(store.getAuthState().user.id, 3)
    })
  } finally {
    stop?.()
    if (previousWindow === undefined) delete globalThis.window
    else globalThis.window = previousWindow
  }
})

test('知识库编辑和应用试切参数提交原始版本和文档数，新建无需版本', async () => {
  const fields = {
    name: '知识库', description: null, enabled: true, embeddingModelId: 4,
    chunkStrategy: 'FIXED', chunkConfig: {}, chunkSize: 180, chunkOverlap: 10,
  }
  const original = { ...fields, id: 2, documentCount: 0, updatedAt: '2026-12-24T00:00:00.123Z' }
  await withFetch((path) => {
    if (path === '/api/auth/csrf') return token('update')
    if (path === '/api/auth/me') return ok(user)
    return ok(original)
  }, async (calls) => {
    store.setCurrentUser(user)
    await knowledge.saveKnowledgeBase(null, fields)
    assert.deepEqual(JSON.parse(calls.at(-1).options.body), fields)
    await knowledge.saveKnowledgeBase(original, { ...fields, chunkSize: 240 })
    const { path, options } = calls.at(-1)
    assert.equal(path, '/api/admin/knowledge-bases/2')
    assert.equal(options.method, 'PUT')
    assert.deepEqual(JSON.parse(options.body), {
      ...fields, chunkSize: 240, expectedUpdatedAt: original.updatedAt, expectedDocumentCount: 0,
    })
  })
})

test('试切按文件或样例发送临时设置，正式上传只提交文件和预览令牌', async () => {
  const file = new File(['试切'], 'sample.md')
  const config = {
    chunkStrategy: 'MARKDOWN', chunkConfig: { headingLevel: 3 },
    chunkSize: 180, chunkOverlap: 10, embeddingModelId: 4,
  }
  await withFetch((path) => {
    if (path === '/api/auth/csrf') return token('preview')
    if (path === '/api/auth/me') return ok(user)
    return ok({ previewToken: 'verified' })
  }, async (calls) => {
    store.setCurrentUser(user)
    const { signal } = new AbortController()
    const result = await knowledge.previewChunks(1, file, config, 2, signal)
    const { path, options } = calls.at(-1)
    assert.equal(path, '/api/admin/knowledge-bases/1/preview')
    assert.equal(options.method, 'POST')
    assert.equal(options.headers['X-CSRF-TOKEN'], 'preview')
    assert.equal(options.headers['Content-Type'], undefined)
    assert.equal(options.signal, signal)
    assert.deepEqual(JSON.parse(options.body.get('config')), config)
    assert.equal(options.body.get('file').name, 'sample.md')
    assert.equal(options.body.has('documentId'), false)
    assert.equal(options.body.get('page'), '2')
    assert.equal(options.body.get('pageSize'), '10')
    await knowledge.previewChunks(1, 123, config, 1, signal)
    const saved = calls.at(-1).options.body
    assert.equal(saved.get('documentId'), '123')
    assert.equal(saved.has('file'), false)
    assert.equal(calls.filter((call) => call.path.includes('/documents')).length, 0)
    await knowledge.uploadDocument(1, file, result.previewToken)
    const upload = calls.at(-1)
    assert.equal(upload.path, '/api/admin/knowledge-bases/1/documents')
    assert.deepEqual([...upload.options.body.keys()], ['file', 'previewToken'])
    assert.equal(upload.options.body.get('previewToken'), 'verified')
  })
})

test('模型测试与 MCP 同步透传操作标识与取消信号，取消通知走安全端点且不阻塞界面', async () => {
  await withFetch((path) => {
    if (path === '/api/auth/csrf') return token('cancel-csrf')
    if (path === '/api/auth/me') return ok(user)
    if (path.endsWith('/cancel')) return ok({ cancelled: true })
    return ok({ success: true })
  }, async (calls) => {
    store.setCurrentUser(user)
    const opId = client.createOperationId()
    assert.match(opId, /^[A-Za-z0-9_-]{8,64}$/)
    const controller = new AbortController()
    await providers.testProviderConnectivity(3, { modelId: 9 }, controller.signal, opId)
    const testCall = calls.at(-1)
    assert.equal(testCall.path, '/api/admin/providers/3/test')
    assert.equal(testCall.options.headers['X-Operation-Id'], opId)
    assert.equal(testCall.options.headers['X-CSRF-TOKEN'], 'cancel-csrf')
    assert.equal(testCall.options.signal, controller.signal)

    await mcp.syncMcpServerTools(4, controller.signal, opId)
    const syncCall = calls.at(-1)
    assert.equal(syncCall.path, '/api/admin/mcp-servers/4/sync')
    assert.equal(syncCall.options.headers['X-Operation-Id'], opId)

    await client.cancelOperation(opId)
    const cancelCall = calls.at(-1)
    assert.equal(cancelCall.path, `/api/admin/operations/${opId}/cancel`)
    assert.equal(cancelCall.options.method, 'POST')
    assert.equal(cancelCall.options.headers['X-CSRF-TOKEN'], 'cancel-csrf')
  })
})
