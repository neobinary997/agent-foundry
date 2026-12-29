import assert from 'node:assert/strict'
import { after, test } from 'node:test'
import { createServer } from 'vite'

const server = await createServer({
  configFile: false,
  optimizeDeps: { noDiscovery: true, include: [] },
  server: { middlewareMode: true, ws: false },
  appType: 'custom',
})
after(() => server.close())
const { listMcpServerItems, listMcpServers, getMcpServer } = await server.ssrLoadModule('/src/api/mcp.ts')

test('管理列表只请求轻量字段，Agent 编辑和单项详情保留完整工具', async t => {
  const original = globalThis.fetch
  t.after(() => { globalThis.fetch = original })
  const controller = new AbortController()
  const calls = []
  const item = { id: 2, name: '地图', hasAuthHeaders: true, toolsCount: 1 }
  const detail = { ...item, authHeaderKeys: ['Authorization'], cachedTools: [{ name: 'search' }] }
  globalThis.fetch = async (path, options) => {
    assert.equal(options.signal, controller.signal)
    calls.push(path)
    const data = path.includes('compact=true') ? [item] : path.endsWith('/2') ? detail : [detail]
    return Response.json({ code: 'OK', data })
  }
  assert.deepEqual(await listMcpServerItems({ keyword: ' demo ', enabled: 'false', transportType: 'SSE' },
    controller.signal), [item])
  assert.deepEqual(await listMcpServers({}, controller.signal), [detail])
  assert.deepEqual(await getMcpServer(2, controller.signal), detail)
  assert.deepEqual(calls, [
    '/api/admin/mcp-servers?compact=true&keyword=demo&transportType=SSE&enabled=false',
    '/api/admin/mcp-servers',
    '/api/admin/mcp-servers/2',
  ])
})
