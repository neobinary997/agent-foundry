import assert from 'node:assert/strict'
import { after, test } from 'node:test'
import { createServer } from 'vite'
import {
  appendLiveTurn, EMPTY_HISTORY, mergeHistory, visibleTurns,
} from '../src/utils/playground-messages.ts'
import {
  applyPlaygroundStreamEvent, confirmedOutcome, createStreamBatch, INITIAL_STREAM_STATE,
} from '../src/utils/playground-stream.ts'

const server = await createServer({
  configFile: false,
  optimizeDeps: { noDiscovery: true, include: [] },
  server: { middlewareMode: true, ws: false },
  appType: 'custom',
})
after(() => server.close())
const api = await server.ssrLoadModule('/src/api/playground.ts')
const client = await server.ssrLoadModule('/src/api/client.ts')
const auth = await server.ssrLoadModule('/src/utils/auth.ts')

const message = (id, runId, role, content, extra = {}) => ({ id, runId, role, content, toolCalls: [], ...extra })
const page = (items, hasMore = false, reset = false) => ({ items, hasMore, reset })

test('history prepends complete turns and merges a tool result arriving after the cursor', () => {
  const first = message(5, 20, 'USER', '查订单')
  const call = message(6, 20, 'ASSISTANT', '', { toolCalls: [{ id: 'tc', name: 'mcp_1__lookup', argumentsJson: '{}' }] })
  const history = mergeHistory(EMPTY_HISTORY, page([first, call], true), 'initial')
  const older = mergeHistory(history, page([message(1, 19, 'USER', '你好'), message(2, 19, 'ASSISTANT', '你好')]), 'older')
  assert.equal(older.hasOlder, false)
  assert.equal(older.turns[1], history.turns[0])
  const result = message(7, 20, 'TOOL', '已支付', { toolCallId: 'tc' })
  const latest = mergeHistory(older, page([result, message(8, 20, 'ASSISTANT', '完成')]), 'newer')
  assert.equal(latest.turns[0], older.turns[0])
  assert.equal(latest.turns[1].steps[0].tools[0].result, '已支付')
  assert.equal(latest.turns[1].steps[1].text, '完成')
  assert.equal(mergeHistory(latest, page([result]), 'newer').rows.length, 6)
})

test('stale history cannot hide an optimistic answer or duplicate a subsequent run', () => {
  const live = { id: -21, runId: 21, prompt: '问题', steps: [{ text: '完整回答', reasoning: '', tools: [], metrics: { durationMs: 7 } }] }
  const history = appendLiveTurn(EMPTY_HISTORY, live)
  const stale = mergeHistory(history, page([message(10, 21, 'USER', '问题')]), 'initial')
  assert.equal(visibleTurns(stale)[0].steps[0].text, '完整回答')
  const later = appendLiveTurn(stale, { ...live, runId: 22, id: -22 })
  const fresh = mergeHistory(later, page([
    message(11, 21, 'ASSISTANT', '完整回答'),
    message(12, 22, 'USER', '问题'),
    message(13, 22, 'ASSISTANT', '完整回答'),
  ]), 'newer')
  assert.deepEqual(visibleTurns(fresh).map(turn => turn.runId), [21, 22])
  assert.equal(fresh.turns[0].steps[0].metrics.durationMs, 7)
  assert.equal(fresh.pending.length, 0)
  const cleared = mergeHistory(later, page([], false, true), 'older')
  assert.deepEqual(visibleTurns(cleared), [])
  const reset = mergeHistory(later, page([
    message(12, 22, 'USER', '问题'),
    message(13, 22, 'ASSISTANT', '完整回答'),
  ], false, true), 'newer')
  assert.deepEqual(visibleTurns(reset).map(turn => turn.runId), [22])
  assert.equal(reset.turns[0].steps[0].metrics.durationMs, 7)
})

test('SSE immediately delivers the first delta and flushes merged deltas before control frames', (t) => {
  const original = { request: globalThis.requestAnimationFrame, cancel: globalThis.cancelAnimationFrame }
  globalThis.requestAnimationFrame = () => 1
  globalThis.cancelAnimationFrame = () => {}
  t.after(() => {
    globalThis.requestAnimationFrame = original.request
    globalThis.cancelAnimationFrame = original.cancel
  })
  const emitted = []
  const batch = createStreamBatch(event => emitted.push(event))
  const push = (name, delta) => batch.push({ name, data: { delta } })
  push('text_delta', '一')
  assert.equal(emitted.length, 1)
  push('text_delta', '二')
  push('text_delta', '三')
  push('reasoning_delta', '思考')
  push('step_finished')
  assert.deepEqual(emitted.map(event => [event.name, event.data.delta]), [
    ['text_delta', '一'], ['text_delta', '二三'], ['reasoning_delta', '思考'], ['step_finished', undefined],
  ])
  batch.flush()
  assert.equal(emitted.length, 4)
})

test('a first message adopts the server session before the terminal event', async (t) => {
  const original = globalThis.fetch
  t.after(() => {
    globalThis.fetch = original
    client.discardCsrf()
    auth.clearCurrentUser()
  })
  auth.setCurrentUser({ id: 1, role: 'ADMIN', mustChangePassword: false })
  const calls = []
  globalThis.fetch = async (path, options) => {
    calls.push(path)
    if (path === '/api/auth/csrf') return Response.json({ code: 'OK', data: { headerName: 'X-CSRF-TOKEN', token: 'test' } })
    if (path === '/api/auth/me') return Response.json({ code: 'OK', data: auth.getAuthState().user })
    assert.deepEqual(JSON.parse(options.body), { agentId: 1, message: '你好' })
    return new Response('event: session_info\ndata: {"runId":12,"sessionKey":"PLAYGROUND:1:key"}\n\n',
      { headers: { 'Content-Type': 'text/event-stream' } })
  }
  const response = await client.apiStream('/api/playground/chat/stream', {
    method: 'POST', body: { agentId: 1, message: '你好', sessionKey: undefined },
  })
  const data = JSON.parse((await response.text()).split('data: ')[1])
  const state = applyPlaygroundStreamEvent({ ...INITIAL_STREAM_STATE, streaming: true }, 'session_info', data)
  const terminal = applyPlaygroundStreamEvent(state, 'run_completed', { runId: 12, finalText: '你好' })
  assert.equal(terminal.sessionKey, 'PLAYGROUND:1:key')
  assert.equal(terminal.streaming, false)
  assert.deepEqual(calls, ['/api/auth/csrf', '/api/auth/me', '/api/playground/chat/stream'])
})

test('history cursor requests stay local on a failed refresh and retain the previous answer', async (t) => {
  const original = globalThis.fetch
  t.after(() => { globalThis.fetch = original })
  const calls = []
  globalThis.fetch = async path => {
    calls.push(path)
    return calls.length < 3 ? Response.json({ code: 'OK', data: page([message(10, 1, 'USER', '问题')]) })
      : Response.json({ code: 'UPSTREAM_ERROR', message: '刷新失败' }, { status: 503 })
  }
  const key = 'PLAYGROUND:1:key'
  const initial = mergeHistory(EMPTY_HISTORY, await api.listPlaygroundMessages(key, {}), 'initial')
  await api.listPlaygroundMessages(key, { beforeId: 10 })
  await assert.rejects(api.listPlaygroundMessages(key, { afterId: 10 }), /刷新失败/)
  assert.equal(initial.turns[0].prompt, '问题')
  assert.deepEqual(calls.map(path => path.split('?')[1]), ['limit=20', 'limit=20&beforeId=10', 'limit=20&afterId=10'])
})

test('a stop request waits for a persisted terminal state before unlocking the composer', () => {
  for (const status of ['QUEUED', 'RUNNING', 'UNKNOWN']) assert.equal(confirmedOutcome({ run: { status }, messages: [] }), null)
  const stopped = confirmedOutcome({ run: { status: 'FAILED', errorMessage: '运行已取消' }, messages: [] })(INITIAL_STREAM_STATE)
  assert.equal(stopped.confirming, false)
  assert.equal(stopped.error, '运行已取消')
  const completed = confirmedOutcome({
    run: { status: 'COMPLETED', id: 20, stepsCount: 1, promptTokens: 2, completionTokens: 5 },
    messages: [],
  })(INITIAL_STREAM_STATE)
  assert.equal(completed.error, null)
  assert.equal(completed.metrics.runId, 20)
})

test('a disconnect after a partial delta recovers the full persisted reply and clears pending on sync', () => {
  let state = { ...INITIAL_STREAM_STATE, streaming: true, runId: 22 }
  state = applyPlaygroundStreamEvent(state, 'step_started', { step: 1 })
  state = applyPlaygroundStreamEvent(state, 'text_delta', { delta: '半' })
  state = applyPlaygroundStreamEvent(state, 'step_finished', { step: 1, durationMs: 12 })
  const messages = [message(10, 22, 'USER', '问题'), message(11, 22, 'ASSISTANT', '半截之外')]
  const confirmed = confirmedOutcome({
    run: { id: 22, status: 'COMPLETED', stepsCount: 1, promptTokens: 3, completionTokens: 4 },
    messages,
  })({ ...state, streaming: false, confirming: true, error: '流式连接已中断' })
  assert.equal(confirmed.error, null)
  assert.equal(confirmed.steps[0].text, '半截之外')
  const previous = mergeHistory(EMPTY_HISTORY, page([message(9, 21, 'USER', '上轮')]), 'initial')
  const optimistic = appendLiveTurn(previous, {
    id: -22, runId: 22, prompt: '问题', steps: confirmed.steps, error: confirmed.error,
  })
  const synced = mergeHistory(optimistic, page(messages), 'newer')
  assert.equal(synced.pending.length, 0)
  assert.deepEqual(visibleTurns(synced).filter(turn => turn.runId === 22).map(turn => turn.steps[0].text), ['半截之外'])
  assert.equal(synced.turns.at(-1).steps[0].metrics.durationMs, 12)
})
