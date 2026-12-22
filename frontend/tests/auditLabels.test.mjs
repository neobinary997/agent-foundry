import assert from 'node:assert/strict';
import test from 'node:test';
import { actionLabel, reasonLabel } from '../src/auditLabels.ts';

test('audit labels translate known codes and retain unknown codes', () => {
  assert.equal(actionLabel('session.runs'), '查看会话执行记录');
  assert.equal(actionLabel('run.lookup'), '查询执行');
  assert.equal(reasonLabel('permission_denied'), '权限不足');
  assert.equal(actionLabel('future.action'), 'future.action');
  assert.equal(reasonLabel('future_reason'), 'future_reason');
});
