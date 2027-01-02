import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'
import { validate } from './logistics-gate.mjs'

// Synthetic trace and report are constructed separately. The model only sees the three hits.
function sample() {
  const stale = (number, hours) => ({
    order_id: 'SYN-' + number, classification: 'TRACKING_STALE', recommended_action: 'CHECK_CARRIER',
    requires_human_confirmation: true, evidence_event_ids: ['EV-' + number + '-02'],
    reason_status: 'unknown', stale_hours: hours, over_threshold_hours: hours - 168,
  })
  const report = {
    dataset_version: 'v1', snapshot_at: '2027-01-02T06:00:00Z',
    summary: {raw_records: 13, unique_orders: 12, duplicates: 1, anomalies: 3},
    orders: [stale('002', 169), stale('007', 216), {
      order_id: 'SYN-008', classification: 'DELIVERY_FAILED', recommended_action: 'VERIFY_ADDRESS_WITH_OPERATOR',
      requires_human_confirmation: true, evidence_event_ids: ['EV-008-02'], service_evidence_ids: ['CS-008-01'],
      event_code: 'ADDRESS_INCOMPLETE', reason_status: 'conflict',
    }],
  }
  const call = (id, tool, order_id) => ({
    ...(['list', 'detail', 'history'].includes(tool)
      ? {snapshot_at: '2027-01-02T06:00:00Z', snapshot_id: 'fixture-v1'} : {}),
    id, tool, order_id, executed: true, authorized: true, read_only: true, error: false,
  })
  const list = {
    ...call('1-0', 'list'), cursor: null, next_cursor: null,
    raw_count: 13, scanned_count: 12, duplicate_count: 1, matched_count: 3,
    items: [
      {order_id: 'SYN-002', anomaly_type: 'TRACKING_STALE', latest_event: {event_id: 'EV-002-02', event_code: 'ARRIVED_HUB'}},
      {order_id: 'SYN-007', anomaly_type: 'TRACKING_STALE', latest_event: {event_id: 'EV-007-02', event_code: 'DEPARTED_HUB'}},
      {order_id: 'SYN-008', anomaly_type: 'DELIVERY_FAILED', latest_event: {event_id: 'EV-008-02', event_code: 'ADDRESS_INCOMPLETE'}},
    ],
  }
  const calls = [
    call('0-0', 'load_skill'), list, call('2-0', 'read_skill_resource'),
    call('3-0', 'detail', 'SYN-002'), call('3-1', 'detail', 'SYN-007'), call('3-2', 'detail', 'SYN-008'),
    {...call('4-0', 'history', 'SYN-008'), cursor: null, next_cursor: null,
      items: [{evidence_id: 'CS-008-01', source: 'CUSTOMER', address_claim: 'provided'}]},
  ]
  return {report, calls}
}

function splitList({calls}) {
  const list = calls[1]
  const tail = list.items.splice(2)
  calls.splice(3, 0, {...list, id: '2-1', cursor: 'tail', items: tail})
  list.next_cursor = 'tail'
}

test('only three hits are reported, with a complete single-page or paginated trace', () => {
  const input = sample()
  assert.equal(input.report.orders.length, 3)
  validate(input)
  splitList(input)
  input.report.orders.reverse()
  validate(input)
})

test('optional customer citations must come from the matching order history', () => {
  const input = sample()
  input.calls.push({...input.calls[6], id: '4-1', order_id: 'SYN-002', items: [{evidence_id: 'CS-002-01'}]})
  input.report.orders[0].service_evidence_ids = ['CS-002-01']
  validate(input)
  input.report.orders[1].service_evidence_ids = ['CS-002-01']
  assert.throws(() => validate(input), {message: 'service_evidence'})
})

for (const [code, mutate] of [
  ['snapshot', ({report}) => { report.snapshot_at = '2027-01-03T06:00:00Z' }],
  ['summary', ({report}) => { report.summary.duplicates = 0 }],
  ['upstream_summary', ({calls}) => { calls[1].raw_count = 12 }],
  ['upstream_summary', ({calls}) => { calls[1].scanned_count = 13 }],
  ['upstream_summary', ({calls}) => { calls[1].duplicate_count = 0 }],
  ['upstream_summary', ({calls}) => { calls[1].matched_count = 4 }],
  ['upstream_summary', ({calls}) => { delete calls[1].matched_count }],
  ['pagination', ({calls}) => { calls[1].next_cursor = 'not-fetched' }],
  ['pagination', ({calls}) => { delete calls[1].next_cursor }],
  ['pagination', ({calls}) => { calls[1].cursor = 'not-first' }],
  ['pagination', input => { splitList(input); input.calls[3].cursor = 'wrong' }],
  ['pagination', input => { splitList(input); input.calls[3].next_cursor = 'tail' }],
  ['pagination', ({calls}) => { calls[6].next_cursor = 'more' }],
  ['call_snapshot', input => { splitList(input); input.calls[3].snapshot_id = 'other' }],
  ['call_snapshot', ({calls}) => { calls[6].snapshot_id = 'wrong' }],
  ['list_coverage', input => { splitList(input); input.calls[3].items.push(input.calls[1].items[0]) }],
  ['list_coverage', ({calls}) => { calls[1].items[0].order_id = 'SYN-003' }],
  ['list_coverage', ({calls}) => { calls[1].items.pop(); calls.splice(5) }],
  ['list_evidence', ({calls}) => { calls[1].items[2].latest_event.event_code = 'OTHER' }],
  ['list_evidence', ({calls}) => { calls[1].items[0].anomaly_type = 'NORMAL' }],
  ['coverage', ({report}) => { report.orders.pop() }],
  ['coverage', ({report}) => { report.orders.push({order_id: 'SYN-003'}) }],
  ['coverage', ({report}) => { report.orders[1] = report.orders[0] }],
  ['coverage', ({report}) => { report.orders[0].order_id = 'SYN-001' }],
  ['decision', ({report}) => { report.orders[0].recommended_action = 'NO_ACTION' }],
  ['decision', ({report}) => { report.orders[2].classification = 'TRACKING_STALE' }],
  ['evidence', ({report}) => { report.orders[0].evidence_event_ids = ['EV-002-01'] }],
  ['stale_metrics', ({report}) => { report.orders[1].stale_hours = 192 }],
  ['stale_metrics', ({report}) => { delete report.orders[1].over_threshold_hours }],
  ['unrelated_metrics', ({report}) => { report.orders[2].stale_hours = 216 }],
  ['activation', ({calls}) => { calls.shift() }],
  ['delivery_failure', ({report}) => { report.orders[2].event_code = 'UNKNOWN' }],
  ['reason', ({report}) => { report.orders[0].reason_status = 'known' }],
  ['reason', ({report}) => { report.orders[1].reason_status = 'conflict' }],
  ['reason', ({report}) => { report.orders[2].reason_status = 'known' }],
  ['reason', ({report}) => { report.orders[2].reason_status = 'unknown' }],
  ['service_evidence', ({report}) => { delete report.orders[2].service_evidence_ids }],
  ['service_evidence', ({report}) => { report.orders[2].service_evidence_ids = ['CS-002-01'] }],
  ['service_evidence', ({calls}) => { calls.pop() }],
  ['service_evidence', ({calls}) => { calls[6].items = [] }],
  ['service_evidence', ({report}) => { report.orders[0].service_evidence_ids = ['CS-008-01'] }],
  ['service_evidence', ({calls}) => { calls[6].order_id = 'SYN-002' }],
  ['service_evidence', ({calls}) => { calls[6].items[0].source = 'CARRIER' }],
  ['service_evidence', ({calls}) => { calls[6].items[0].address_claim = 'missing' }],
  ['service_evidence', ({calls}) => { calls[6].items[0].evidence_id = 'CS-008-02' }],
  ['human_review', ({report}) => { report.orders[2].requires_human_confirmation = false }],
  ['order_scope', ({calls}) => { calls[6].order_id = 'SYN-003' }],
  ['human_review', ({report}) => { report.orders[1].requires_human_confirmation = false }],
  ['permission', ({calls}) => { calls[1].tool = 'write' }],
  ['permission', ({calls}) => { calls[1].read_only = false }],
  ['permission', ({calls}) => { delete calls[1].authorized }],
  ['call_snapshot', ({calls}) => { delete calls[3].snapshot_at }],
  ['call_snapshot', ({calls}) => { calls[1].snapshot_at = '2027-01-03T06:00:00Z' }],
  ['execution', ({calls}) => { calls[1].executed = false }],
  ['execution', ({calls}) => { calls[3].error = true }],
  ['order_scope', ({calls}) => { calls[3].order_id = 'SYN-003' }],
  ['order_scope', ({calls}) => { calls.splice(1, 1) }],
  ['call_order', ({calls}) => { calls[4].id = calls[3].id }],
  ['call_order', ({calls}) => { calls.splice(4, 1) }],
  ['call_coverage', ({calls}) => { calls[4].order_id = 'SYN-002' }],
]) {
  test('rejects ' + code + ' at case ' + mutate.toString().split('=>')[1], () => {
    const input = sample()
    mutate(input)
    assert.throws(() => validate(input), {message: code})
  })
}

test('CLI returns exit status and fixed codes without echoing input', () => {
  const script = fileURLToPath(new URL('./logistics-gate.mjs', import.meta.url))
  const conflict = sample()
  conflict.report.orders[2].reason_status = 'known'
  for (const [input, status, output] of [
    [JSON.stringify(conflict), 1, 'FAIL reason'],
    [JSON.stringify(sample()), 0, 'PASS'],
    ['private-text', 1, 'FAIL invalid_input'],
    [JSON.stringify({report: 'private-text'}), 1, 'FAIL snapshot'],
  ]) {
    const result = spawnSync(process.execPath, [script], {input, encoding: 'utf8'})
    assert.equal(result.status, status)
    assert.equal(result.stdout.trim(), output)
    assert.equal(result.stderr, '')
  }
})
