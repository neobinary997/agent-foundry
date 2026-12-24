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
  providerId: provider.id, modelCode: 'smoke', displayName: '演示', supportTools: false,
})
assert.equal(model.supportTools, false)
const agent = await request('/admin/agents', { name: '演示', modelId: model.id, systemPrompt: '测试' })
assert.equal(agent.modelAvailable, true)
const session = await request('/playground/sessions', { agentId: agent.id })
const sessions = '/playground/sessions?agentId=' + agent.id
assert.equal((await request(sessions))[0].sessionKey, session.sessionKey)
await request('/playground/sessions/' + encodeURIComponent(session.sessionKey), undefined, 'DELETE')
assert.equal((await request(sessions)).length, 0)
await request('/auth/logout', {})
console.log('PostgreSQL 控制台及会话读写检查通过')
