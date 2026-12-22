import assert from 'node:assert/strict';
import test from 'node:test';
import { resolvePage, visiblePages } from '../src/navigation.ts';

const accounts = ['admin', 'developer', 'tester', 'user', 'auditor'];

for (const account of accounts) {
  test(`${account} sees only delivered sidebar entries`, () => {
    const pages = visiblePages(account);
    assert.deepEqual(pages.map(page => page.path), account === 'admin' ? ['/', '/channel-instances', '/channels'] : ['/']);
    assert.equal(pages[0].title, '工作台');
    if (account === 'admin') {
      assert.equal(pages[1].title, '渠道实例');
      assert.equal(pages[2].title, '员工映射');
      assert.equal(pages[1].group, '渠道管理');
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
