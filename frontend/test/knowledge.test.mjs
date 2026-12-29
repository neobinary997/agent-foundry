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
const knowledge = await server.ssrLoadModule('/src/api/knowledge.ts')

const { chunkDraft, chunkSettings, changedSettings, chunkSummary, validateChunks } = await server.ssrLoadModule('/src/utils/chunking.ts')
const { ChunkingFields } = await server.ssrLoadModule('/src/components/chunking-fields.tsx')
const { PreviewResults } = await server.ssrLoadModule('/src/pages/ChunkPreviewDialog.tsx')
const { KnowledgeOptions } = await server.ssrLoadModule('/src/components/knowledge-options.tsx')
const { KnowledgeTraceDetails } = await server.ssrLoadModule('/src/components/run-detail-dialog.tsx')
const { isKnowledgeTool, toolLabel } = await server.ssrLoadModule('/src/utils/playground-messages.ts')

const base = { id: 12, embeddingModelName: 'Embed', enabled: true, documentCount: 1 }
const doc = { id: 8, name: '示例.md', status: 'PROCESSING', progress: 45, chunkCount: 5, sizeBytes: 100 }

test('文档分页与进度请求分开，预览翻页只传句柄，上传仍带原件和校验令牌', async (t) => {
  const requests = []
  const user = { id: 1, username: 'demo', role: 'ADMIN', displayName: '演示', mustChangePassword: false }
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    requests.push({ url, body: options.body })
    const data = url.endsWith('/csrf') ? { headerName: 'X-CSRF-TOKEN', token: 'demo' }
      : url.endsWith('/me') ? user : {}
    return Response.json({ code: 'OK', data })
  })
  const { setCurrentUser, clearCurrentUser } = await server.ssrLoadModule('/src/utils/auth.ts')
  const { discardCsrf } = await server.ssrLoadModule('/src/api/client.ts')
  setCurrentUser(user)
  t.after(() => { clearCurrentUser(); discardCsrf() })
  const signal = new AbortController().signal
  await knowledge.listDocuments(12, 3, signal)
  await knowledge.watchDocuments(12, [4, 8], signal)
  assert.match(requests[0].url, /documents\?page=3&pageSize=20$/)
  assert.match(requests[1].url, /documents\?watch=true&jobIds=4%2C8$/)
  const file = new File(['正文'], '示例.md')
  const config = chunkSettings(chunkDraft(), 3)
  await knowledge.previewChunks(12, file, config, 1, signal)
  await knowledge.previewChunks(12, file, config, 2, signal, 'cached')
  await knowledge.uploadDocument(12, file, 'fingerprint')
  const bodies = requests.map((request) => request.body).filter(Boolean)
  assert.equal(bodies[0].get('file').size, file.size)
  assert.equal(bodies[1].has('file'), false)
  assert.equal(bodies[1].get('previewId'), 'cached')
  assert.equal(bodies[1].get('page'), '2')
  assert.equal(bodies[2].get('file').size, file.size)
  assert.equal(bodies[2].get('previewToken'), 'fingerprint')
})
function docsHtml(document, overrides = {}) {
  return renderToStaticMarkup(h(KnowledgeDocuments, { base: { ...base, ...overrides }, docs: [document], reload() {} }))
}

test('Agent 绑定后展示检索模式及外发提示，模型不兼容时仍回显工具检索', () => {
  const render = (knowledgeMode, supportTools, knowledgeBaseIds = [7]) => renderToStaticMarkup(h(KnowledgeOptions, {
    draft: { knowledgeBaseIds, knowledgeMode, knowledgeMaxChars: '4000', knowledgeTopK: '6', knowledgeMinScore: '0.4' },
    supportTools, update() {},
  }))
  assert.doesNotMatch(render('TOOL', false, []), /检索模式|工具检索|参考资料总字符上限/)
  const auto = render('AUTO', false)
  assert.match(auto, /自动检索 · Top 6/)
  assert.match(auto, /用户的原始问题会发送给向量模型/)
  assert.match(auto, /请选择支持工具调用的对话模型/)
  const tool = render('TOOL', true)
  assert.match(tool, /工具检索 · Top 6/)
  assert.match(tool, /模型生成的查询会发送给向量模型/)
  assert.match(tool, /最多检索 3 次/)
  assert.doesNotMatch(tool, /请选择支持工具调用的对话模型/)
  const switched = render('TOOL', false)
  assert.match(switched, /工具检索 · Top 6/)
  assert.match(switched, /请选择支持工具调用的对话模型/)
})

test('运行详情兼容旧版单次自动检索，按顺序显示资料编号', () => {
  const hit = { knowledgeBaseId: 6, documentId: 7, chunkId: 8, score: 0.72345 }
  const html = renderToStaticMarkup(h(KnowledgeTraceDetails, {
    trace: { status: 'HIT', durationMs: 12, hits: [hit, { ...hit, chunkId: 9 }] },
  }))
  for (const text of ['自动检索', '命中 2 个分片', '12 ms', '资料 1', '资料 2', '相似度 0.7235']) {
    assert.ok(html.includes(text), text)
  }
})

test('工具检索按次展示状态和来源，区分未调用、未命中、失败和达到限制，不渲染原文', () => {
  const hit = { id: 4, knowledgeBaseId: 6, documentId: 7, chunkId: 8, score: 0.91, content: '测试分片内容' }
  const render = (calls) => renderToStaticMarkup(h(KnowledgeTraceDetails, {
    trace: { mode: 'TOOL', status: calls.length ? 'HIT' : 'NOT_CALLED', durationMs: 30, calls, hits: [] },
  }))
  assert.match(render([]), /未调用检索工具/)
  assert.doesNotMatch(render([]), /第 1 次|未命中/)
  assert.match(render([
    { status: 'HIT', durationMs: 15, hits: [hit] },
    { status: 'EMPTY', durationMs: 15, hits: [] },
  ]), /第 2 次 · 未命中新资料/)
  const details = render([
    { status: 'EMPTY', durationMs: 2, hits: [] },
    { status: 'HIT', durationMs: 21, hits: [hit], query: '测试查询' },
    { status: 'FAILED', durationMs: 7, hits: [] },
    { status: 'LIMIT', durationMs: 0, hits: [] },
  ])
  for (const text of ['工具检索', '第 1 次 · 未命中相关资料', '第 2 次 · 命中 1 个分片', '21 ms',
    '资料 4 · 知识库 #6 · 文档 #7 · 分片 #8', '第 3 次 · 检索失败', '第 4 次 · 达到检索限制']) {
    assert.ok(details.includes(text), text)
  }
  assert.doesNotMatch(details, /测试分片内容|测试查询|未调用检索工具/)
})

test('知识库检索工具在历史和流式消息中均识别为内置工具，不混淆同名 MCP', () => {
  for (const name of ['knowledge_search', '知识库检索']) {
    assert.equal(isKnowledgeTool(name), true)
    assert.equal(toolLabel(name, []), '知识库检索')
  }
  assert.equal(isKnowledgeTool('mcp_4__knowledge_search'), false)
  assert.equal(toolLabel('mcp_4__knowledge_search', []), 'MCP #4 / knowledge_search')
})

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
