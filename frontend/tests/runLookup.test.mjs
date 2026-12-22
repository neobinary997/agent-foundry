import assert from 'node:assert/strict';
import test from 'node:test';
import createClient from 'openapi-fetch';
import { loadExecution } from '../src/runLookup.ts';

test('a terminal event arriving during lookup refreshes the failure details', async t => {
  const pending = { run: { run_id: 'run', status: 'RUNNING' }, failure_stage: null };
  const failed = { run: { run_id: 'run', status: 'FAILED' }, failure_stage: 'engine' };
  const pages = [pending, { events: [{ kind: 'FAILED' }], next_after: null }, failed];
  t.mock.method(globalThis, 'fetch', async () => Response.json(pages.shift()));
  const { execution, events } = await loadExecution(createClient({ baseUrl: 'http://127.0.0.1' }), 'original', new AbortController().signal, () => {});
  assert.equal(execution.run.status, events.at(-1).kind);
  assert.equal(execution.failure_stage, 'engine');
});
