import assert from 'node:assert/strict'
import { after, test } from 'node:test'
import { createServer } from 'vite'
import { canLowerReasoning, runtimeOptions, withReasoningEffort } from '../src/utils/agent-runtime.ts'

const server = await createServer({
  configFile: false,
  optimizeDeps: { noDiscovery: true, include: [] },
  server: { middlewareMode: true, ws: false },
  appType: 'custom',
})
after(() => server.close())
const { listAgentPage } = await server.ssrLoadModule('/src/api/agents.ts')

test('Agent 分页保留筛选条件、总数和当前页编辑数据，支持取消旧请求', async t => {
  const original = globalThis.fetch
  t.after(() => { globalThis.fetch = original })
  const controller = new AbortController()
  const result = {
    items: [{ id: 7, name: '助手', systemPrompt: '回答问题', mcpBindings: [{ mcpServerId: 2, allowedTools: [] }] }],
    page: 2, pageSize: 20, total: 21,
  }
  const requests = []
  globalThis.fetch = async (path, options) => {
    requests.push(new URL(path, 'http://localhost').searchParams)
    assert.equal(options.signal, controller.signal)
    return Response.json({ code: 'OK', data: result })
  }
  assert.deepEqual(await listAgentPage({ keyword: '助手', enabled: 'false', page: 2, pageSize: 20 }, controller.signal), result)
  assert.deepEqual(Object.fromEntries(requests[0]), { keyword: '助手', enabled: 'false', page: '2', pageSize: '20' })
  await listAgentPage({ keyword: '', enabled: '', page: 1, pageSize: 100 }, controller.signal)
  assert.deepEqual(Object.fromEntries(requests[1]), { page: '1', pageSize: '100' })
})

test('低推理强度只提供给标注支持推理的 OpenAI 兼容模型', () => {
  assert.equal(canLowerReasoning(undefined), false)
  assert.equal(canLowerReasoning({ providerProtocol: 'ANTHROPIC', supportReasoning: true }), false)
  assert.equal(canLowerReasoning({ providerProtocol: 'OPENAI', supportReasoning: false }), false)
  assert.equal(canLowerReasoning({ providerProtocol: 'OPENAI', supportReasoning: true }), true)
})

test('推理强度默认省略，编辑和关闭时保留其他运行时设置', () => {
  assert.equal(withReasoningEffort(runtimeOptions(null), false), null)
  assert.equal(runtimeOptions('not-json'), null)
  assert.equal(runtimeOptions('[]'), null)
  const stored = { other: { keep: true } }
  const enabled = runtimeOptions(withReasoningEffort(stored, true))
  assert.deepEqual(enabled, { ...stored, reasoningEffort: 'low' })
  assert.deepEqual(runtimeOptions(withReasoningEffort(enabled, false)), stored)
  assert.equal(withReasoningEffort({ reasoningEffort: 'low' }, false), null)
  assert.equal(enabled.reasoningEffort, 'low')
})
