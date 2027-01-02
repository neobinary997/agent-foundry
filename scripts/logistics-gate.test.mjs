import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'
import { validate } from './logistics-gate.mjs'

// Handwritten from the public v1 rules and event times.
function sample() {
  const normal = ['001', '003', '004', '005', '006', '009', '010', '011', '012'].map(number => ({
    order_id: 'SYN-' + number, classification: 'NORMAL', recommended_action: 'NO_ACTION',
    requires_human_confirmation: false, evidence_event_ids: [],
  }))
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
      requires_human_confirmation: true, evidence_event_ids: ['EV-008-02'],
      event_code: 'ADDRESS_INCOMPLETE', reason_status: 'known',
    }, ...normal],
  }
  const call = (id, tool, order_id) => ({
    snapshot_at: ['list', 'detail', 'history'].includes(tool) ? report.snapshot_at : undefined,
    id, tool, order_id, executed: true, authorized: true, read_only: true, error: false,
  })
  const calls = [
    call('0-0', 'load_skill'), call('1-0', 'list'), call('2-0', 'read_skill_resource'),
    call('3-0', 'detail', 'SYN-002'), call('3-1', 'detail', 'SYN-007'), call('3-2', 'detail', 'SYN-008'),
    call('4-0', 'history', 'SYN-007'),
  ]
  return {report, calls}
}

test('v1 report and ordered trace pass, including a parallel batch and optional history', () => {
  const input = sample()
  validate(input)
  input.report.orders[0].reason_status = 'conflict'
  input.calls.pop()
  validate(input)
})

for (const [code, mutate] of [
  ['snapshot', ({report}) => { report.snapshot_at = '2027-01-03T06:00:00Z' }],
  ['summary', ({report}) => { report.summary.duplicates = 0 }],
  ['coverage', ({report}) => { report.orders.pop() }],
  ['coverage', ({report}) => { report.orders[3] = report.orders[0] }],
  ['decision', ({report}) => { report.orders[0].recommended_action = 'NO_ACTION' }],
  ['decision', ({report}) => { report.orders[3].classification = 'TRACKING_STALE' }],
  ['evidence', ({report}) => { report.orders[0].evidence_event_ids = ['EV-002-01'] }],
  ['stale_metrics', ({report}) => { report.orders[1].stale_hours = 192 }],
  ['stale_metrics', ({report}) => { delete report.orders[1].over_threshold_hours }],
  ['unrelated_metrics', ({report}) => { report.orders[2].stale_hours = 216 }],
  ['unrelated_metrics', ({report}) => { report.orders[3].over_threshold_hours = 48 }],
  ['activation', ({calls}) => { calls.shift() }],
  ['delivery_failure', ({report}) => { report.orders[2].event_code = 'UNKNOWN' }],
  ['reason', ({report}) => { report.orders[0].reason_status = 'known' }],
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
  for (const [input, status, output] of [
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
