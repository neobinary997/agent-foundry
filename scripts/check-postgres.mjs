// 仅由 check-readiness.sh 对一次性测试容器执行，不连接外部模型。
import assert from 'node:assert/strict'
import { randomBytes } from 'node:crypto'

const base = process.argv[2]
assert.match(base, /^http:\/\/127\.0\.0\.1:\d+$/)
const username = 'smoketest'
const currentPassword = process.env.INITIAL_ADMIN_PASSWORD
const newPassword = randomBytes(24).toString('hex')
let cookie = ''

async function request(path, body, method = body ? 'POST' : 'GET') {
  const headers = { Accept: 'application/json' }
  if (method !== 'GET') {
    const csrf = await request('/auth/csrf')
    headers[csrf.headerName] = csrf.token
    headers['Content-Type'] = 'application/json'
  }
  if (cookie) headers.Cookie = cookie
  const response = await fetch(base + '/api' + path, {
    method, headers, body: JSON.stringify(body), redirect: 'error', signal: AbortSignal.timeout(8000),
  })
  assert.ok(response.ok, `${method} ${path} HTTP ${response.status}`)
  cookie = response.headers.get('set-cookie')?.split(';')[0] ?? cookie
  return (await response.json()).data
}

const admin = await request('/auth/login', { username, password: currentPassword })
assert.equal(admin.mustChangePassword, true)
await request('/auth/change-password', { currentPassword, newPassword })
cookie = ''
await request('/auth/login', { username, password: newPassword })
assert.equal((await request('/admin/users?keyword=SMOKE&enabled=true')).total, 1)

const provider = await request('/admin/providers', {
  name: 'Smoke', protocol: 'OPENAI', baseUrl: 'https://example.invalid/v1', apiKey: randomBytes(24).toString('hex'),
})
assert.ok(provider.id > 0)
assert.equal((await request('/admin/providers?keyword=smoke'))[0].id, provider.id)
const model = await request('/admin/models', {
  providerId: provider.id, modelCode: 'smoke', displayName: '演示', supportTools: true,
})
assert.equal(model.supportTools, true)
const skills = '/admin/skills'
const draft = {
  markdown: '---\nname: weekly-report\ndescription: 周报\n---\n阅读 references/guide.md',
  resources: [{ path: 'references/guide.md', content: '测试模板' }], enabled: true,
}
const created = await request(skills, draft)
assert.equal(created.version, 1)
const archive = await fetch(base + '/api' + skills + '/' + created.id + '/export', {
  headers: { Cookie: cookie }, signal: AbortSignal.timeout(8000),
})
assert.equal(archive.headers.get('content-type'), 'application/zip')
const zip = await archive.blob()
const agent = await request('/admin/agents', { name: '演示', modelId: model.id, systemPrompt: '测试', skillIds: [created.id] })
assert.equal(agent.modelAvailable, true)
assert.deepEqual(agent.skillIds, [created.id])
assert.equal(await request(skills + '/' + created.id + '/binding-count'), 1)
await request(skills + '/' + created.id, undefined, 'DELETE')
assert.deepEqual((await request('/admin/agents/' + agent.id)).skillIds, [])
const form = new FormData()
form.append('file', zip, 'weekly-report.zip')
const csrf = await request('/auth/csrf')
const upload = await fetch(base + '/api' + skills + '/import', {
  method: 'POST', body: form, headers: { Cookie: cookie, [csrf.headerName]: csrf.token },
  signal: AbortSignal.timeout(8000),
})
assert.equal(upload.status, 200)
const restored = (await upload.json()).data
assert.equal(restored.enabled, false)
assert.equal(restored.markdown, draft.markdown)
assert.equal(restored.resources[0].content, draft.resources[0].content)
const session = await request('/playground/sessions', { agentId: agent.id })
const sessions = '/playground/sessions?agentId=' + agent.id
assert.equal((await request(sessions))[0].sessionKey, session.sessionKey)
await request('/playground/sessions/' + encodeURIComponent(session.sessionKey), undefined, 'DELETE')
assert.equal((await request(sessions)).length, 0)
await request('/auth/logout', {})
console.log('PostgreSQL 控制台及会话读写检查通过')
