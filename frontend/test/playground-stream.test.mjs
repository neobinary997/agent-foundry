import assert from 'node:assert/strict'
import { after, test } from 'node:test'
import { createElement as h } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'
import { attachRunTelemetry, groupMessages, isLengthTruncatedReason } from '../src/utils/playground-messages.ts'
import { INITIAL_STREAM_STATE, applyPlaygroundStreamEvent } from '../src/utils/playground-stream.ts'

const server = await createServer({
  optimizeDeps: { noDiscovery: true, include: [] },
  server: { middlewareMode: true, ws: false },
  appType: 'custom',
})
after(() => server.close())

const { PlaygroundReply } = await server.ssrLoadModule('/src/components/playground-reply.tsx')
const { McpCachedToolsList } = await server.ssrLoadModule('/src/components/mcp-tools-dialog.tsx')

test('applies multi-step SSE events with parallel tools, step_finished metrics, and compaction flag', () => {
  let state = { ...INITIAL_STREAM_STATE, streaming: true }
  state = applyPlaygroundStreamEvent(state, 'session_info', { runId: 42 })
  state = applyPlaygroundStreamEvent(state, 'step_started', { step: 1 })
  state = applyPlaygroundStreamEvent(state, 'reasoning_delta', { delta: '并行查订单与库存' })
  state = applyPlaygroundStreamEvent(state, 'tool_call_started', {
    toolCallId: 'tc_a',
    displayName: 'erp / read_order',
    argumentsJson: '{"id":"1001"}',
  })
  state = applyPlaygroundStreamEvent(state, 'tool_call_started', {
    toolCallId: 'tc_b',
    displayName: 'erp / read_stock',
    argumentsJson: '{"sku":"A1"}',
  })
  state = applyPlaygroundStreamEvent(state, 'tool_call_finished', {
    toolCallId: 'tc_a',
    isError: false,
    durationMs: 45,
    preview: '{"status":"paid"}',
  })
  state = applyPlaygroundStreamEvent(state, 'tool_call_finished', {
    toolCallId: 'tc_b',
    isError: true,
    durationMs: 12,
    preview: '重复调用已跳过',
  })
  state = applyPlaygroundStreamEvent(state, 'step_finished', {
    step: 1,
    finishReason: 'tool_calls',
    promptTokens: 320,
    completionTokens: 48,
    cachedPromptTokens: 240,
    durationMs: 180,
    toolCallsCount: 2,
    contextCompacted: false,
  })

  assert.equal(state.runId, 42)
  assert.equal(state.contextCompacted, false)
  assert.equal(state.steps.length, 1)
  assert.deepEqual(
    state.steps[0].tools.map((t) => [t.toolCallId, t.status, t.durationMs]),
    [
      ['tc_a', 'success', 45],
      ['tc_b', 'error', 12],
    ],
  )
  assert.deepEqual(state.steps[0].metrics, {
    finishReason: 'tool_calls',
    promptTokens: 320,
    completionTokens: 48,
    cachedPromptTokens: 240,
    durationMs: 180,
    toolCallsCount: 2,
    contextCompacted: false,
  })

  state = applyPlaygroundStreamEvent(state, 'step_started', { step: 2 })
  state = applyPlaygroundStreamEvent(state, 'text_delta', { delta: '订单 1001 已支付。' })
  state = applyPlaygroundStreamEvent(state, 'step_finished', {
    step: 2,
    finishReason: 'length',
    promptTokens: 510,
    completionTokens: 256,
    durationMs: 420,
    toolCallsCount: 0,
    contextCompacted: true,
  })
  state = applyPlaygroundStreamEvent(state, 'run_completed', {
    runId: 42,
    finalText: '订单 1001 已支付。\n\n（注：回复已达到单次最大输出长度限制，内容可能不完整。）',
    steps: 2,
    promptTokens: 830,
    completionTokens: 304,
    cachedPromptTokens: 540,
  })

  assert.equal(state.streaming, false)
  assert.equal(state.contextCompacted, true)
  assert.equal(state.steps.length, 2)
  assert.equal(state.steps[1].metrics?.contextCompacted, true)
  assert.equal(isLengthTruncatedReason(state.steps[1].metrics?.finishReason), true)
  assert.deepEqual(state.metrics, {
    runId: 42,
    steps: 2,
    promptTokens: 830,
    completionTokens: 304,
    cachedPromptTokens: 540,
  })
})

test('run_failed stops streaming and records safe error message', () => {
  let state = { ...INITIAL_STREAM_STATE, streaming: true }
  state = applyPlaygroundStreamEvent(state, 'step_started', { step: 1 })
  state = applyPlaygroundStreamEvent(state, 'run_failed', {
    runId: 99,
    errorCode: 'LLM_ERROR',
    userMessage: '模型输出达到最大长度限制，工具调用参数被截断',
  })

  assert.equal(state.streaming, false)
  assert.equal(state.error, '模型输出达到最大长度限制，工具调用参数被截断')
})

test('isLengthTruncatedReason matches OpenAI length and Anthropic max_tokens case-insensitively', () => {
  assert.equal(isLengthTruncatedReason('length'), true)
  assert.equal(isLengthTruncatedReason('MAX_TOKENS'), true)
  assert.equal(isLengthTruncatedReason('stop'), false)
  assert.equal(isLengthTruncatedReason(null), false)
  assert.equal(isLengthTruncatedReason(undefined), false)
})

test('PlaygroundReply renders compaction, length truncation badges, and per-step telemetry', () => {
  const html = renderToStaticMarkup(
    h(PlaygroundReply, {
      agentName: '订单助手',
      bindings: [],
      runId: 42,
      streaming: false,
      steps: [
        {
          step: 1,
          reasoning: '',
          text: '',
          tools: [],
          metrics: {
            finishReason: 'tool_calls',
            promptTokens: 320,
            completionTokens: 48,
            cachedPromptTokens: 240,
            durationMs: 180,
            toolCallsCount: 2,
            contextCompacted: false,
          },
        },
        {
          step: 2,
          reasoning: '',
          text: '最终答复',
          tools: [],
          metrics: {
            finishReason: 'length',
            promptTokens: 510,
            completionTokens: 256,
            durationMs: 420,
            toolCallsCount: 0,
            contextCompacted: true,
          },
        },
      ],
    }),
  )

  assert.match(html, /已压缩上下文/)
  assert.match(html, /已达输出上限/)
  assert.match(html, /第 1 步/)
  assert.match(html, /180 ms/)
  assert.match(html, /Tokens 320\/48/)
  assert.match(html, /缓存命中 75%/)
  assert.match(html, /第 2 步/)
  assert.match(html, /上下文已折叠/)
})

test('McpCachedToolsList renders read-only badge only for tools with readOnlyHint true', () => {
  const html = renderToStaticMarkup(
    h(McpCachedToolsList, {
      tools: [
        { name: 'get_order', description: '查询订单', inputSchema: { type: 'object' }, readOnlyHint: true },
        { name: 'cancel_order', description: '取消订单', inputSchema: { type: 'object' }, readOnlyHint: false },
        { name: 'legacy_tool', description: '旧工具', inputSchema: { type: 'object' } },
      ],
    }),
  )

  assert.match(html, /get_order/)
  assert.match(html, /cancel_order/)
  assert.match(html, /legacy_tool/)
  const badgeMatches = html.match(/>只读</g) ?? []
  assert.equal(badgeMatches.length, 1)
})

test('attachRunTelemetry preserves step metrics, badges, and tool durations after reloading DB messages', () => {
  const turns = groupMessages([
    {
      id: 1,
      runId: 42,
      role: 'USER',
      senderId: null,
      senderName: null,
      content: '查订单',
      reasoningContent: null,
      toolCalls: [],
      toolCallId: null,
      toolName: null,
      isToolError: false,
      createdAt: '2026-12-27T00:00:00Z',
    },
    {
      id: 2,
      runId: 42,
      role: 'ASSISTANT',
      senderId: null,
      senderName: null,
      content: '',
      reasoningContent: null,
      toolCalls: [{ id: 'tc_a', name: 'mcp_2__read_order', argumentsJson: '{"id":"1"}' }],
      toolCallId: null,
      toolName: null,
      isToolError: false,
      createdAt: '2026-12-27T00:00:01Z',
    },
    {
      id: 3,
      runId: 42,
      role: 'TOOL',
      senderId: null,
      senderName: null,
      content: '{"ok":true}',
      reasoningContent: null,
      toolCalls: [],
      toolCallId: 'tc_a',
      toolName: 'mcp_2__read_order',
      isToolError: false,
      createdAt: '2026-12-27T00:00:02Z',
    },
    {
      id: 4,
      runId: 42,
      role: 'ASSISTANT',
      senderId: null,
      senderName: null,
      content: '截断正文\n\n（注：回复已达到单次最大输出长度限制，内容可能不完整。）',
      reasoningContent: null,
      toolCalls: [],
      toolCallId: null,
      toolName: null,
      isToolError: false,
      createdAt: '2026-12-27T00:00:03Z',
    },
  ])

  const liveSteps = [
    {
      step: 1,
      reasoning: '',
      text: '',
      tools: [
        { toolCallId: 'tc_a', displayName: 'mcp / read_order', argumentsJson: '{"id":"1"}', status: 'success', durationMs: 88 },
      ],
      metrics: {
        finishReason: 'tool_calls',
        promptTokens: 320,
        completionTokens: 48,
        durationMs: 180,
        toolCallsCount: 1,
        contextCompacted: false,
      },
    },
    {
      step: 2,
      reasoning: '',
      text: '截断正文',
      tools: [],
      metrics: {
        finishReason: 'length',
        promptTokens: 510,
        completionTokens: 256,
        durationMs: 420,
        toolCallsCount: 0,
        contextCompacted: true,
      },
    },
  ]

  const enriched = attachRunTelemetry(turns, { 42: liveSteps })
  assert.equal(enriched.length, 1)
  assert.equal(enriched[0].steps[0].tools[0].durationMs, 88)
  assert.equal(enriched[0].steps[0].metrics?.durationMs, 180)
  assert.equal(enriched[0].steps[1].metrics?.finishReason, 'length')
  assert.equal(enriched[0].steps[1].metrics?.contextCompacted, true)

  const html = renderToStaticMarkup(
    h(PlaygroundReply, {
      agentName: '订单助手',
      bindings: [],
      runId: enriched[0].runId,
      steps: enriched[0].steps,
      streaming: false,
    }),
  )
  assert.match(html, /已压缩上下文/)
  assert.match(html, /已达输出上限/)
  assert.match(html, /第 1 步/)
  assert.match(html, /第 2 步/)
  assert.match(html, /上下文已折叠/)
  assert.match(html, /88 ms/)
})

test('PlaygroundReply does not auto-reopen thinking panel on subsequent streaming steps after tools appeared', () => {
  const step1Html = renderToStaticMarkup(
    h(PlaygroundReply, {
      agentName: '美食助手',
      bindings: [],
      runId: 70,
      streaming: true,
      steps: [{ step: 1, reasoning: '先查二七塔坐标', text: '', tools: [] }],
    }),
  )
  assert.match(step1Html, /data-open=""/)
  assert.match(step1Html, /思考中…/)

  const step2Html = renderToStaticMarkup(
    h(PlaygroundReply, {
      agentName: '美食助手',
      bindings: [],
      runId: 70,
      streaming: true,
      steps: [
        {
          step: 1,
          reasoning: '先查二七塔坐标',
          text: '',
          tools: [
            {
              toolCallId: 'tc_1',
              displayName: 'maps / search',
              argumentsJson: '{}',
              status: 'success',
            },
          ],
        },
        { step: 2, reasoning: '再搜附近美食', text: '', tools: [] },
      ],
    }),
  )
  assert.match(step2Html, /data-closed=""[^>]*class="af-pg-thought"/)
  assert.match(step2Html, /思考中…/)
})

test('只展示已收到的会话排队耗时和自动检索阶段', () => {
  let state = applyPlaygroundStreamEvent(INITIAL_STREAM_STATE, 'run_started', { runId: 10, queueMs: 480 })
  assert.equal(state.queueMs, 480)
  state = applyPlaygroundStreamEvent(state, 'retrieval_started', {})
  assert.equal(state.retrieving, true)
  state = applyPlaygroundStreamEvent(state, 'step_started', { step: 1 })
  assert.equal(state.retrieving, false)
  assert.equal(state.queueMs, 480)
})

test('skill summaries identify the version in both streamed and restored tool cards', () => {
  for (const tool of [
    { displayName: '加载技能', preview: '已加载技能 weekly-report v2' },
    { displayName: 'load_skill', result: '已加载技能 weekly-report v2' },
    { displayName: 'read_skill_resource', result: '已读取 weekly-report v2 · references/guide.md' },
  ]) {
    const html = renderToStaticMarkup(h(PlaygroundReply, {
      agentName: '助手', bindings: [], runId: 1, streaming: false,
      steps: [{ text: '', reasoning: '', tools: [{ ...tool, toolCallId: 'a', argumentsJson: '{}', status: 'success' }] }],
    }))
    assert.match(html, /weekly-report v2/)
    assert.doesNotMatch(html, /load_skill|read_skill_resource/)
  }
})
