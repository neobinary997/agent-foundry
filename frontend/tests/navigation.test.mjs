import assert from 'node:assert/strict';
import test from 'node:test';
import { agentSearch, historySearch, runSearch, selectHistory, selectRun, modelSearch, resolvePage, visiblePages } from '../src/navigation.ts';

const accounts = ['admin', 'developer', 'tester', 'user', 'auditor'];

for (const account of accounts) {
  test(`${account} sees only delivered sidebar entries`, () => {
    const pages = visiblePages(account);
    const paths = account === 'admin'
      ? ['/', '/agents', '/models', '/channel-instances', '/channels', '/sessions', '/runs', '/audit']
      : account === 'developer' ? ['/', '/agents', '/sessions', '/runs'] : account === 'auditor' ? ['/', '/audit'] : account === 'user' ? ['/', '/sessions', '/runs'] : ['/'];
    assert.deepEqual(pages.map(page => page.path), paths);
    assert.equal(pages[0].title, '工作台');
    if (account === 'admin') {
      assert.equal(pages[3].title, '渠道实例');
      assert.equal(pages[4].title, '员工映射');
      assert.equal(pages[3].group, '渠道管理');
    }
  });

  test(`${account} can only open authorized management pages`, () => {
    for (const debug of [true, false]) {
      assert.equal(resolvePage('/models', account, debug)?.title, account === 'admin' ? '模型管理' : undefined);
      assert.equal(resolvePage('/agents', account, debug)?.title,
        ['admin', 'developer'].includes(account) ? 'Agent 管理' : undefined);
    }
  });

  test(`${account} can resolve personal and account pages`, () => {
    assert.equal(resolvePage('/', account, true)?.title, '工作台');
    assert.equal(resolvePage('/account', account, true)?.title, '我的账号');
    assert.equal(resolvePage('/accounts', account, true)?.title, '切换账号');
    assert.equal(resolvePage('/accounts', account, false), undefined);
    assert.equal(resolvePage('/account', account, false)?.title, '我的账号');
  });

  test(`${account} resolves the legacy channels address according to access`, () => {
    const page = resolvePage('/channels', account, true);
    if (account === 'admin') {
      assert.equal(page?.title, '员工映射');
      assert.equal(page?.group, '渠道管理');
    } else {
      assert.equal(page, undefined);
    }
    for (const devLogin of [true, false]) {
      const instances = resolvePage('/channel-instances', account, devLogin);
      assert.equal(instances?.title, account === 'admin' ? '渠道实例' : undefined);
    }
    assert.equal(resolvePage('/unknown', account, true), undefined);
  });
}

test('management links keep exact versions and reject incomplete or invalid selections', () => {
  assert.deepEqual(agentSearch({}), {});
  assert.deepEqual(modelSearch({}), {});
  assert.deepEqual(agentSearch({ agent_id: 'a', version: 3 }), { agent_id: 'a', version: 3 });
  assert.deepEqual(modelSearch({ resource_id: 'm', revision: 1 }), { resource_id: 'm', revision: 1 });
  for (const value of [undefined, -1, 0, 1.5, 'latest', Number.MAX_SAFE_INTEGER + 1]) {
    assert.deepEqual(agentSearch({ agent_id: 'a', version: value }), { agent_id: 'a', version: 0 });
    assert.deepEqual(modelSearch({ resource_id: 'm', revision: value }), { resource_id: 'm', revision: 0 });
  }
});

test('granted accounts can access the debug workspace', () => {
  for (const account of ['tester', 'user', 'auditor']) {
    assert.equal(resolvePage('/agents', account, false, true)?.title, 'Agent 试调');
    assert.ok(visiblePages(account, true).some(page => page.path === '/agents'));
    assert.equal(resolvePage('/agents', account, false, false), undefined);
  }
});

test('audit is restricted to administrators and auditors', () => {
  for (const account of accounts) {
    assert.equal(resolvePage('/audit', account, true)?.title, ['admin', 'auditor'].includes(account) ? '审计日志' : undefined);
  }
});

test('history access and stable execution links', () => {
  for (const account of accounts) {
    const allowed = ['admin', 'developer', 'user'].includes(account);
    assert.equal(!!resolvePage('/sessions', account, false), allowed);
    assert.equal(!!resolvePage('/runs', account, false, false, true), account !== 'auditor');
  }
  assert.deepEqual(historySearch({}), {});
  assert.deepEqual(historySearch({ session_id: 's', run_id: 'r' }), { session_id: 's', run_id: 'r' });
  assert.deepEqual(historySearch({ run_id: 'r' }), { session_id: '', run_id: 'r' });
  assert.deepEqual(historySearch({ session_id: 3 }), { session_id: '' });
});

test('history selections never fall back when an ID is supplied', () => {
  const sessions = [{ session_id: 'new' }, { session_id: 'old' }];
  const runs = [{ run_id: 'first' }, { run_id: 'last' }];
  assert.equal(selectHistory(sessions)?.session_id, 'new');
  assert.equal(selectHistory(sessions, 'old')?.session_id, 'old');
  assert.equal(selectHistory(sessions, 'foreign'), undefined);
  assert.equal(selectRun(runs)?.run_id, 'last');
  assert.equal(selectRun(runs, 'first')?.run_id, 'first');
  assert.equal(selectRun(runs, 'foreign'), undefined);
});

test('a request lookup targets only the supplied request, even with stale session links', () => {
  assert.deepEqual(runSearch({ request_id: 'abc', session_id: 's', run_id: 'r' }), { request_id: 'abc' });
  assert.deepEqual(runSearch({ request_id: 123 }), { request_id: '' });
});
