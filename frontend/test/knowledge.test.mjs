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

const { chunkDraft, chunkSettings, changedSettings, chunkSummary, validateChunks } = await server.ssrLoadModule('/src/utils/chunking.ts')
const { ChunkingFields } = await server.ssrLoadModule('/src/components/chunking-fields.tsx')
const { PreviewResults } = await server.ssrLoadModule('/src/pages/ChunkPreviewDialog.tsx')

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

test('新库默认递归，旧库固定长度回显，按策略剔除不适用的专属参数', () => {
  const initial = chunkDraft()
  assert.deepEqual(chunkSettings(initial, 3), {
    embeddingModelId: 3, chunkSize: 800, chunkOverlap: 100,
    chunkStrategy: 'RECURSIVE', chunkConfig: { separatorPreset: 'DEFAULT' },
  })
  const legacy = { embeddingModelId: 3, chunkSize: 750, chunkOverlap: 80 }
  assert.deepEqual(chunkSettings(chunkDraft(legacy), 3), { ...legacy, chunkStrategy: 'FIXED', chunkConfig: {} })
  const markdown = { ...initial, chunkStrategy: 'MARKDOWN' }
  const settings = chunkSettings(markdown, 3)
  assert.deepEqual(settings.chunkConfig, { headingLevel: 6 })
  assert.equal(changedSettings({ ...settings, chunkConfig: {} }, settings), false)
  assert.equal(changedSettings(settings, chunkSettings({ ...markdown, chunkConfig: { headingLevel: 2 } }, 3)), true)
  assert.equal(changedSettings(settings, chunkSettings(initial, 3)), true)
  assert.equal(changedSettings(settings, chunkSettings(markdown, 4)), true)
  assert.deepEqual(chunkSettings({ ...initial, chunkStrategy: 'FIXED' }, 3).chunkConfig, {})
  assert.match(chunkSummary(settings), /Markdown 结构切分 · 最深 H6/)
})

test('显示所选策略的专属参数，重叠量必须小于模型允许的有效长度', () => {
  const draft = chunkDraft()
  const render = (chunkStrategy) => renderToStaticMarkup(h(ChunkingFields, {
    draft: { ...draft, chunkStrategy }, update() {}, maxInputTokens: 128,
  }))
  assert.match(render('RECURSIVE'), /分隔符预设/)
  assert.doesNotMatch(render('RECURSIVE'), /标题层级/)
  assert.match(render('MARKDOWN'), /标题层级/)
  assert.doesNotMatch(render('MARKDOWN'), /分隔符预设/)
  assert.doesNotMatch(render('FIXED'), /标题层级|分隔符预设/)
  assert.match(render('FIXED'), /每片最多取 128 字符/)
  assert.equal(validateChunks(draft, 128), '')
  assert.match(validateChunks(draft, 100), /有效分片长度/)
  for (const chunkSize of ['', '0', '99', '5001', '3.14', 'NaN']) {
    assert.ok(validateChunks({ ...draft, chunkSize }))
  }
  for (const chunkOverlap of ['', '-1', '1.2', '800', '801']) {
    assert.ok(validateChunks({ ...draft, chunkOverlap }))
  }
})

test('预览展示全量长度分布、原文出处及当前页序号，不渲染原文 HTML 或提交令牌', () => {
  const html = renderToStaticMarkup(h(PreviewResults, {
    data: {
      items: [{ chunkIndex: 10, charCount: 32, location: '手册 / 入门', content: '<b>正文</b>' }],
      total: 11, page: 2, pageSize: 10, minLength: 32, maxLength: 499, averageLength: 300.4,
      effectiveSize: 500, previewToken: 'not-public',
      distribution: [{ label: '1–200', count: 3 }, { label: '201–500', count: 8 }],
    }, onPageChange() {},
  }))
  for (const label of ['分片总数', '11', '300.4', '499', '1–200', '3 片', '8 片', '2 / 2', '有效上限 500', '第 11 片', '手册 / 入门', '32 字符', '&lt;b&gt;正文&lt;/b&gt;']) {
    assert.ok(html.includes(label), label)
  }
  assert.doesNotMatch(html, /<b>正文|not-public/)
})
