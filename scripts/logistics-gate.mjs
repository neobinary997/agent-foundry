import { readFileSync } from 'node:fs'
import { pathToFileURL } from 'node:url'

const dataset = new URL('../datasets/logistics-exceptions/', import.meta.url)
const read = path => JSON.parse(readFileSync(new URL(path, dataset), 'utf8'))
const snapshot = '2027-01-02T06:00:00Z'
const tools = new Set(['load_skill', 'read_skill_resource', 'list', 'detail', 'history'])

class GateFailure extends Error {}

function check(condition, code) {
  if (!condition) throw new GateFailure(code)
}

function reference() {
  const pages = [read('inputs/page-1.json'), read('inputs/page-2.json')]
  const expected = read('expected/labels.json')
  const orders = new Map()
  let raw = 0
  for (const [index, page] of pages.entries()) {
    check(page.dataset_version === 'v1' && page.snapshot_at === snapshot &&
      page.cursor === 'page-' + (index + 1) && page.next_cursor === (pages[index + 1]?.cursor ?? null), 'dataset')
    for (const order of page.orders) {
      raw++
      const previous = orders.get(order.order_id)
      check(!previous || JSON.stringify(previous) === JSON.stringify(order), 'dataset')
      orders.set(order.order_id, order)
    }
  }
  const labels = new Map(expected.labels.map(row => [row.order_id, row]))
  const anomalies = new Set(expected.labels.filter(row => row.classification !== 'NORMAL').map(row => row.order_id))
  check(expected.dataset_version === 'v1' && expected.snapshot_at === snapshot &&
    raw === expected.raw_records && orders.size === expected.unique_orders && orders.size === 12 &&
    raw - orders.size === expected.duplicate_records && expected.labels.length === labels.size &&
    labels.size === orders.size && [...orders.keys()].every(id => labels.has(id)) &&
    anomalies.size === 3 && expected.expected_anomalies === anomalies.size, 'dataset')
  return {raw, orders, labels, anomalies}
}

function checkReport(report, {raw, orders, labels, anomalies}) {
  check(report?.dataset_version === 'v1' && report.snapshot_at === snapshot, 'snapshot')
  const summary = report.summary
  check(summary?.raw_records === raw && summary.unique_orders === orders.size &&
    summary.duplicates === raw - orders.size && summary.anomalies === anomalies.size, 'summary')
  check(Array.isArray(report.orders) && report.orders.length === orders.size, 'coverage')
  const seen = new Set()
  for (const row of report.orders) {
    const id = row?.order_id
    check(labels.has(id) && !seen.has(id), 'coverage')
    seen.add(id)
    const label = labels.get(id)
    check(row.classification === label.classification && row.recommended_action === label.recommended_action, 'decision')
    check(Array.isArray(row.evidence_event_ids) &&
      JSON.stringify(row.evidence_event_ids) === JSON.stringify(label.evidence_event_ids), 'evidence')
    const review = row.reason_status === 'unknown' || row.reason_status === 'conflict'
    if (row.classification !== 'TRACKING_STALE') {
      check(row.stale_hours === undefined && row.over_threshold_hours === undefined, 'unrelated_metrics')
    }
    if (!anomalies.has(id)) {
      check(row.reason_status === undefined && row.requires_human_confirmation === label.requires_human_confirmation, 'human_review')
      continue
    }
    const order = orders.get(id)
    const latest = order.tracking_events.reduce((a, b) => Date.parse(a.occurred_at) > Date.parse(b.occurred_at) ? a : b)
    check(row.evidence_event_ids.includes(latest.event_id), 'evidence')
    if (row.classification === 'TRACKING_STALE') {
      const hours = (Date.parse(snapshot) - Date.parse(latest.occurred_at)) / 3600000
      check(row.stale_hours === hours && row.over_threshold_hours === hours - 168 &&
        (id !== 'SYN-007' || (hours === 216 && hours - 168 === 48)), 'stale_metrics')
      check(review, 'reason')
    } else {
      check(order.order_status === 'DELIVERY_FAILED' && row.event_code === 'ADDRESS_INCOMPLETE' &&
        row.event_code === latest.event_code, 'delivery_failure')
      check(review || row.reason_status === 'known', 'reason')
    }
    check(row.requires_human_confirmation === (label.requires_human_confirmation || review), 'human_review')
  }
}

function checkCalls(calls, anomalies) {
  check(Array.isArray(calls), 'calls')
  let loaded = false
  let listedAt = null
  let lastStep = -1
  let lastIndex = -1
  const details = new Set()
  for (const call of calls) {
    const match = typeof call?.id === 'string' && /^(0|[1-9]\d*)-(0|[1-9]\d*)$/.exec(call.id)
    check(match, 'call_id')
    const [step, index] = match.slice(1).map(Number)
    check(Number.isSafeInteger(step) && Number.isSafeInteger(index) &&
      (step > lastStep ? index === 0 : step === lastStep && index === lastIndex + 1), 'call_order')
    lastStep = step
    lastIndex = index
    check(tools.has(call.tool) && call.authorized === true && call.read_only === true, 'permission')
    check(call.executed === true && call.error === false, 'execution')
    check(step > 0 || call.tool === 'load_skill', 'activation')
    if (call.tool === 'load_skill') loaded = true
    if (call.tool === 'read_skill_resource') check(loaded, 'activation')
    if (call.tool === 'list' || call.tool === 'detail' || call.tool === 'history') {
      check(call.snapshot_at === snapshot, 'call_snapshot')
    }
    if (call.tool === 'list') listedAt ??= step
    if (call.tool === 'detail' || call.tool === 'history') {
      check(listedAt !== null && listedAt < step && anomalies.has(call.order_id), 'order_scope')
      if (call.tool === 'detail') details.add(call.order_id)
    } else {
      check(call.order_id === undefined, 'order_scope')
    }
  }
  check(listedAt !== null && details.size === anomalies.size, 'call_coverage')
}

export function validate(sample) {
  const data = reference()
  checkReport(sample?.report, data)
  checkCalls(sample.calls, data.anomalies)
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try {
    validate(JSON.parse(readFileSync(0, 'utf8')))
    console.log('PASS')
  } catch (error) {
    // Only fixed reason codes can reach stdout. Parse and I/O errors may contain input text.
    const code = error instanceof GateFailure ? error.message : 'invalid_input'
    console.log('FAIL ' + code)
    process.exitCode = 1
  }
}
