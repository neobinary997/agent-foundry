import {readFileSync} from 'node:fs'

// One dedicated run.metrics JSONL file per run. Never echo unparsed lines.
function summarize(rows) {
  const all = kind => rows.filter(row => row.kind === kind)
  const one = kind => all(kind).length === 1 ? all(kind)[0] : null
  if (new Set(rows.map(row => row.run)).size !== 1 || !one('dispatch')) throw Error()
  const result = one('result')
  const attempts = all('attempt')
  const returned = attempts.filter(a => a.outcome === 'RETURNED')
  const steps = all('step')
  const batches = all('batch')
  const sum = (items, value) => items.reduce((n, item) => n + value(item), 0)
  const us = items => sum(items, item => item.us)
  const parts = {}
  for (const attempt of attempts) {
    for (const [key, value] of Object.entries(attempt.estimate)) {
      if (!/^(system|catalog|schema|framing|current|history|references|result-?\d+)$/.test(key)) throw Error()
      parts[key] = (parts[key] ?? 0) + value
    }
  }
  const measured = returned.filter(a => a.reported?.input != null)
  const calls = all('tool')
  const planned = [...all('initial'), ...returned].flatMap(row =>
    row.slots.map((slot, index) => {
      const order = calls.findIndex(c => c.step === row.step && c.index === index)
      const call = calls[order]
      return {id: row.step + '-' + index, slot, completion: order < 0 ? null : order + 1,
        invoked: call?.invoked ?? null, blocked: call?.blocked ?? null, error: call?.error ?? null}
    }))
  const delta = (key, field, source, accessor) => result == null ? null :
    result[key] - sum(source, item => item[accessor][field])
  return {
    run: rows[0].run, completed: one('dispatch').succeeded, steps: result?.step ?? null,
    attempts: attempts.length, retries: attempts.filter(a => a.attempt > 1).length,
    measurementFailures: all('measurement_failed').length,
    phaseUs: {dispatch: one('dispatch').us, queue: one('queue')?.us ?? null,
      preIncludingInitial: one('pre') ? one('pre').elapsedMs * 1000 : null, modelIncludingAdmission: us(attempts),
      backoff: us(all('backoff')), batchesAfterInitial: us(batches.filter(b => b.step > 0))},
    platform: result ? {input: result.input, output: result.output, read: result.read, calls: result.calls} : null,
    runMinusReturns: [delta('input', 'promptTokens', returned, 'normalized'),
      delta('output', 'completionTokens', returned, 'normalized')],
    runMinusFinishedSteps: [delta('input', 'promptTokens', steps, 'usage'),
      delta('output', 'completionTokens', steps, 'usage')],
    knownPeakInput: measured.length ? Math.max(...measured.map(a => a.normalized.promptTokens)) : null,
    missingByAttempt: Object.fromEntries(['input', 'output', 'cacheRead', 'cacheWrite'].map(key =>
      [key, attempts.filter(a => a.reported?.[key] == null).length])),
    estimatedAllAttempts: Object.fromEntries(Object.entries(parts).sort((a, b) => b[1] - a[1])),
    planned
  }
}

for (const file of process.argv.slice(2)) {
  try {
    const rows = readFileSync(file, 'utf8').trim().split(/\r?\n/).map(line => JSON.parse(line))
    console.log(JSON.stringify(summarize(rows)))
  } catch {
    console.error('Expected one run per metrics JSONL with a terminal dispatch event')
    process.exitCode = 1
  }
}
