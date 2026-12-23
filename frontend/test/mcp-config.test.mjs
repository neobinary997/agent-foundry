import assert from 'node:assert/strict'
import test from 'node:test'
import { EMPTY_DRAFT, changeConfig, changeForm, resolveAuthHeaders } from '../src/utils/mcp-config.ts'

const url = 'https://mcp.example.com/mcp?key=TEST_ONLY'
const sample = JSON.stringify({ mcpServers: { maps: { url, headers: { 'X-Test': 'sample' } } } })

test('pasting a vendor example updates the form without reformatting the JSON', () => {
  const draft = changeConfig(EMPTY_DRAFT, sample)
  assert.equal(draft.configJson, sample)
  assert.equal(draft.name, 'maps')
  assert.equal(draft.endpointUrl, url)
  assert.equal(draft.transportType, 'STREAMABLE_HTTP')
  assert.deepEqual(draft.headerRows, [{ id: 0, key: 'X-Test', value: 'sample' }])
})

test('form edits round-trip through a renamed server and keep the original envelope', () => {
  const draft = changeForm({
    ...changeConfig(EMPTY_DRAFT, sample), name: '地图', transportType: 'SSE',
    endpointUrl: 'https://example.com/custom', description: '测试', headerRows: [],
    timeoutSeconds: '45', enabled: false,
  })
  assert.deepEqual(JSON.parse(draft.configJson), {
    mcpServers: { 地图: { url: draft.endpointUrl, type: 'sse', description: '测试', timeoutSeconds: 45, enabled: false } },
  })
  assert.deepEqual(changeConfig(EMPTY_DRAFT, draft.configJson), draft)
})

test('manual input creates a single mcpServers configuration', () => {
  const draft = changeForm({ ...EMPTY_DRAFT, name: 'maps', endpointUrl: url })
  assert.deepEqual(JSON.parse(draft.configJson), { mcpServers: { maps: { url, type: 'http' } } })
})

test('invalid JSON and unsupported configs keep the last valid fields without leaking input in errors', () => {
  const previous = changeConfig(EMPTY_DRAFT, sample)
  for (const raw of ['{"name":private-value', '[]', '{"mcpServers":{}}',
    '{"mcpServers":{"a":{},"b":{}}}', '{"command":"npx"}',
    '{"url":"file:///tmp/data"}', '{"url":"https://example.com","headers":{"X":1}}',
    '{"url":"https://example.com","timeoutSeconds":0}', '{"url":"https://example.com","type":"stdio"}']) {
    const bad = changeConfig(previous, raw)
    assert.ok(bad.configError)
    assert.doesNotMatch(bad.configError, /private-value/)
    assert.equal(bad.configJson, raw)
    assert.equal(bad.name, previous.name)
    assert.equal(bad.endpointUrl, previous.endpointUrl)
    assert.equal(bad.headerRows, previous.headerRows)
    assert.equal(changeForm({ ...bad, name: 'new' }).configJson, raw)
    assert.deepEqual(changeConfig(bad, sample), previous)
  }
})

test('pasting another service removes stale headers, infers SSE and respects explicit transport', () => {
  const previous = changeConfig(EMPTY_DRAFT, sample)
  const next = changeConfig(previous, '{"url":"https://example.com/sse?x=1"}')
  assert.equal(next.transportType, 'SSE')
  assert.deepEqual(next.headerRows, [])
  assert.equal(next.name, '')
  const manual = changeForm({ ...next, name: 'events', transportType: 'STREAMABLE_HTTP' })
  assert.equal(changeConfig(next, manual.configJson).transportType, 'STREAMABLE_HTTP')
  assert.equal(changeConfig(previous, ''), EMPTY_DRAFT)
})

test('editing rows preserves header aliases, trims keys and removes deleted entries', () => {
  const draft = changeConfig(EMPTY_DRAFT, JSON.stringify({ url, authHeaders: { 'X-Test': 'sample' } }))
  const row = { id: 1, key: ' Authorization ', value: 'Bearer TEST_ONLY' }
  const updated = changeForm({ ...draft, headerRows: [...draft.headerRows, row] })
  const headers = { 'X-Test': 'sample', Authorization: row.value }
  assert.deepEqual(JSON.parse(updated.configJson).authHeaders, headers)
  assert.deepEqual(resolveAuthHeaders(updated).headers, headers)
  const last = changeForm({ ...updated, headerRows: [row] })
  assert.deepEqual(JSON.parse(last.configJson).authHeaders, { Authorization: row.value })
  const empty = changeForm({ ...last, headerRows: [{ id: 2, key: '', value: '' }] })
  assert.deepEqual(resolveAuthHeaders(empty), {})
  assert.equal('authHeaders' in JSON.parse(empty.configJson), false)
})

test('incomplete or duplicate rows pause JSON sync until corrected', () => {
  const draft = changeConfig(EMPTY_DRAFT, sample)
  for (const [key, value, field] of [['', 'sample', 'key'], ['Bad Key', 'sample', 'key'],
    ['X-Other', ' ', 'value'], [' x-test ', 'sample', 'key']]) {
    const invalid = changeForm({ ...draft, headerRows: [...draft.headerRows, { id: 1, key, value }] })
    const { error, headers } = resolveAuthHeaders(invalid)
    assert.equal(error.index, 1)
    assert.equal(error.field, field)
    assert.equal(headers, undefined)
    assert.equal(invalid.configJson, sample)
    const valid = changeForm({ ...invalid, headerRows: [{ id: 1, key: 'X-Test', value: 'changed' }] })
    assert.equal(resolveAuthHeaders(valid).error, undefined)
    assert.deepEqual(JSON.parse(valid.configJson).mcpServers.maps.headers, { 'X-Test': 'changed' })
  }
})

test('clearing saved headers ignores pending replacements, including incomplete rows', () => {
  for (const value of ['sample', '']) {
    const draft = { ...EMPTY_DRAFT, headerRows: [{ id: 1, key: 'X-Test', value }], clearAuthHeaders: true }
    assert.deepEqual(resolveAuthHeaders(draft), {})
  }
})

test('JSON header values can be completed in the form, but line breaks cannot enter inputs', () => {
  const draft = changeConfig(EMPTY_DRAFT, JSON.stringify({ url, headers: { Authorization: '' } }))
  assert.equal(resolveAuthHeaders(draft).error.field, 'value')
  const invalid = changeConfig(draft, JSON.stringify({ url, headers: { 'X-Test': 'private-value\nnext' } }))
  assert.ok(invalid.configError)
  assert.doesNotMatch(invalid.configError, /private-value/)
  assert.deepEqual(invalid.headerRows, draft.headerRows)
})

test('server aliases preserve custom metadata and disabled state across form edits', () => {
  const raw = JSON.stringify({ servers: { maps: { serverUrl: url, disabled: true, extra: 123 } } })
  const draft = changeConfig(EMPTY_DRAFT, raw)
  assert.equal(draft.enabled, false)
  const next = changeForm({ ...draft, enabled: true })
  assert.deepEqual(JSON.parse(next.configJson).servers.maps, { serverUrl: url, disabled: false, extra: 123, type: 'http' })
})

test('masked rows submit only edited values and explicit removals', () => {
  const saved = ['Authorization', 'X-Old', 'X-Remove']
  const rows = saved.map((key, id) => ({ id, key, savedKey: key, value: '' }))
  const resolve = headerRows => resolveAuthHeaders({ ...EMPTY_DRAFT, headerRows }, saved)
  assert.deepEqual(resolve(rows), {})
  assert.deepEqual(resolve([rows[0], { ...rows[1], value: 'updated' }, { id: 3, key: 'X-New', value: 'new' }]), {
    headerChanges: { 'X-Old': 'updated', 'X-New': 'new', 'X-Remove': null },
  })
  assert.deepEqual(resolve([]), {
    headerChanges: { Authorization: null, 'X-Old': null, 'X-Remove': null },
  })
  assert.deepEqual(resolveAuthHeaders({ ...EMPTY_DRAFT, headerRows: rows, clearAuthHeaders: true }, saved), {})
})

test('renaming a saved header requires a replacement value and never transfers the hidden one', () => {
  const row = { id: 0, savedKey: 'X-Old', key: 'X-New', value: '' }
  const resolve = changes => resolveAuthHeaders({ ...EMPTY_DRAFT, headerRows: [{ ...row, ...changes }] }, ['X-Old'])
  assert.equal(resolve({}).error.field, 'value')
  assert.equal(resolve({ key: '' }).error.field, 'key')
  assert.deepEqual(resolve({ key: 'x-old' }), {})
  assert.deepEqual(resolve({ value: 'new' }), { headerChanges: { 'X-Old': null, 'X-New': 'new' } })
})
