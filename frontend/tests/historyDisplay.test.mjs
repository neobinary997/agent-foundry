import assert from 'node:assert/strict';
import test from 'node:test';
import { usageFacts } from '../src/historyDisplay.ts';

test('usage keeps observed zeros, unknown counts and exact currency amounts distinct', () => {
  assert.deepEqual(usageFacts({ input_tokens: 0, output_tokens: 15, call_count: null,
    cost: { amount: '0.000070', currency: 'USD' } }), [
    ['输入 Token', 0], ['输出 Token', 15], ['调用次数', '未知'], ['费用', '0.000070 USD'],
  ]);
  assert.deepEqual(usageFacts(null).map(([, value]) => value), ['未知', '未知', '未知', '未知']);
});
