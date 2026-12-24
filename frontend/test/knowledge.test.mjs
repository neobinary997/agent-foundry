import assert from 'node:assert/strict'
import { after, test } from 'node:test'
import { createElement as h } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'

const server = await createServer({
  optimizeDeps: { noDiscovery: true, include: [] },
  server: { middlewareMode: true, ws: false }, appType: 'custom',
})
after(() => server.close())

const { KnowledgeDocuments } = await server.ssrLoadModule('/src/pages/KnowledgeDocuments.tsx')
const { KnowledgeSearch } = await server.ssrLoadModule('/src/pages/KnowledgeSearch.tsx')

const base = { id: 12, embeddingModelName: 'Embed', enabled: true, documentCount: 1 }
const doc = { id: 8, name: '示例.md', status: 'PROCESSING', progress: 45, chunkCount: 5, sizeBytes: 100 }
function docsHtml(document, overrides = {}) {
  return renderToStaticMarkup(h(KnowledgeDocuments, { base: { ...base, ...overrides }, docs: [document], reload() {} }))
}

test('单文档处理中保留旧版预览，禁止重复提交，失败后提示原因和重试', () => {
  const processing = docsHtml(doc)
  assert.match(processing, /处理中 45%/)
  assert.match(processing, /<button[^>]+disabled=""[^>]*>重新处理/)
  assert.doesNotMatch(processing, /<button[^>]+disabled=""[^>]*>查看分片/)
  const failure = docsHtml({ ...doc, status: 'FAILED', lastError: '文档为空', chunkCount: 0 })
  assert.match(failure, /文档为空/)
  assert.match(failure, /<button[^>]+disabled=""[^>]*>查看分片/)
  assert.match(failure, />重试</)
})

test('整库重建期间限制上传、删除、重试并保留预览', () => {
  const html = docsHtml({ ...doc, status: 'READY' }, { pendingModelId: 42 })
  assert.equal(html.match(/<button[^>]+disabled=""/g)?.length, 3)
  assert.doesNotMatch(html, /<button[^>]+disabled=""[^>]*>查看分片/)
})

test('检索测试标明目标模型、范围和临时参数，停用或无文档时给出提示', () => {
  const render = (overrides) => renderToStaticMarkup(h(KnowledgeSearch, { base: { ...base, ...overrides } }))
  const html = render({})
  assert.match(html, /Embed/)
  assert.match(html, /min="1" max="20"/)
  assert.match(html, /min="-1" max="1"/)
  assert.match(render({ enabled: false }), /请先启用知识库/)
  assert.match(render({ documentCount: 0 }), /请先上传文档/)
})
