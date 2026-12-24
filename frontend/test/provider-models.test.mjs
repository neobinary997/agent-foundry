import assert from 'node:assert/strict'
import { after, test } from 'node:test'
import { createServer } from 'vite'

const server = await createServer({ configFile: false, optimizeDeps: { noDiscovery: true, include: [] }, server: { middlewareMode: true, ws: false }, appType: 'custom' })
after(() => server.close())
const { groupProviderModels, legacyModelPath } = await server.ssrLoadModule('/src/utils/provider-models.ts')

const providers = [
  { id: 1, name: 'Alpha', enabled: true, protocol: 'OPENAI', baseUrl: 'https://one.invalid', remark: null },
  { id: 2, name: 'Beta', enabled: false, protocol: 'OPENAI', baseUrl: 'https://two.invalid', remark: '备用' },
  { id: 3, name: 'Empty', enabled: true, protocol: 'ANTHROPIC', baseUrl: 'https://three.invalid', remark: null },
]
const models = [
  { id: 11, providerId: 1, displayName: '对话', modelCode: 'chat', enabled: true },
  { id: 12, providerId: 1, displayName: '推理', modelCode: 'reasoner', enabled: false },
  { id: 21, providerId: 2, displayName: '备用对话', modelCode: 'chat', enabled: true },
]
const groups = (filters = {}, items = models) => groupProviderModels(providers, items, { keyword: '', ...filters })
const ids = (groups) => groups.map((group) => group.children.map((model) => model.id))

test('groups by provider ID, including empty providers, and starts collapsed', () => {
  assert.deepEqual(ids(groups()), [[11, 12], [21], []])
  assert.ok(groups().every((group) => !group.expand))
  const moved = models.map((m) => m.id === 12 ? { ...m, providerId: 3 } : m)
  assert.deepEqual(ids(groups({}, moved)), [[11], [21], [12]])
})

test('searches provider details and expands only matching models for a model query', () => {
  assert.deepEqual(ids(groups({ keyword: 'ALPHA' })), [[11, 12]])
  assert.deepEqual(ids(groups({ keyword: 'two.invalid' })), [[21]])
  assert.deepEqual(ids(groups({ keyword: 'REASON' })), [[12]])
  assert.deepEqual(ids(groups({ keyword: '对话' })), [[11], [21]])
  assert.equal(groups({ keyword: '推理' })[0].expand, true)
  assert.deepEqual(groups({ keyword: 'missing' }), [])
})

test('provider status, protocol, and model status filter independently', () => {
  assert.deepEqual(ids(groups({ enabled: 'false', modelEnabled: 'true' })), [[21]])
  assert.deepEqual(ids(groups({ modelEnabled: 'false' })), [[12]])
  assert.deepEqual(ids(groups({ protocol: 'ANTHROPIC' })), [[]])
  assert.deepEqual(groups({ providerId: '3', modelEnabled: 'true' }), [])
  assert.equal(groups({ providerId: '3' })[0].expand, true)
})

test('按模型类型只保留有匹配项的厂商并自动展开，兼容状态和关键词筛选', () => {
  const typed = models.map((model) => ({ ...model, modelType: model.id === 12 ? 'EMBEDDING' : 'CHAT' }))
  const embeddings = groups({ modelType: 'EMBEDDING' }, typed)
  assert.deepEqual(ids(embeddings), [[12]])
  assert.equal(embeddings[0].expand, true)
  assert.deepEqual(ids(groups({ keyword: 'Alpha', modelType: 'CHAT' }, typed)), [[11]])
  assert.deepEqual(groups({ modelEnabled: 'true', modelType: 'EMBEDDING' }, typed), [])
})

test('legacy links preserve the provider and apply status to models, not providers', () => {
  assert.equal(legacyModelPath(''), '/providers')
  assert.equal(legacyModelPath('?providerId=1&enabled=false&keyword=chat&page=4'),
    '/providers?providerId=1&keyword=chat&modelEnabled=false')
})
