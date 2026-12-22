import assert from 'node:assert/strict';
import test from 'node:test';
import { channelSearch, channelSummary, selectedInstance } from '../src/channelSelection.ts';

const instances = [
  { instance_id: 'one', name: '同名', channel: 'feishu', application_id: 'app-one' },
  { instance_id: 'two', name: '同名', channel: 'feishu', application_id: 'app-two' },
];

test('missing target preserves legacy first-instance behavior', () => {
  assert.deepEqual(channelSearch({}), {});
  assert.equal(selectedInstance(instances), instances[0]);
  assert.equal(selectedInstance([]), undefined);
});

test('explicit targets match only the exact authorized ID, including after reload', () => {
  const search = channelSearch({ instance_id: 'two' });
  assert.equal(selectedInstance(instances, search.instance_id), instances[1]);
  const reloaded = [...instances].reverse().map(item => ({ ...item }));
  assert.equal(selectedInstance(reloaded, search.instance_id), reloaded[0]);
  assert.equal(selectedInstance(instances, 'other-scope'), undefined);
  assert.equal(selectedInstance(instances, '同名'), undefined);
  assert.equal(selectedInstance([], 'two'), undefined);
});

test('invalid explicit targets never fall back to the first instance', () => {
  for (const value of ['', null, undefined, ['one', 'two'], 123, {}]) {
    const search = channelSearch({ instance_id: value });
    assert.equal(typeof search.instance_id, 'string');
    assert.equal(selectedInstance(instances, search.instance_id), undefined);
  }
});

test('channel summary counts each visible instance once and links only failed or reconnecting rows', () => {
  const rows = ['connected', 'disabled', 'connecting', 'failed', 'reconnecting', 'connected']
    .map((status, index) => ({ instance_id: String(index), status, enabled: status !== 'disabled' }));
  assert.deepEqual(channelSummary(rows), {
    enabled: 5, connected: 2, disabled: 1, connecting: 1, issues: [rows[3], rows[4]],
  });
  assert.deepEqual(channelSummary([]), { enabled: 0, connected: 0, disabled: 0, connecting: 0, issues: [] });
});
