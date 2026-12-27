import assert from 'node:assert/strict'
import { after, test } from 'node:test'
import { createElement as h } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'

const server = await createServer({
  optimizeDeps: { noDiscovery: true, include: [] },
  server: { middlewareMode: true, ws: false }, appType: 'custom',
})
after(() => server.close())
const { DialogTabPanel, FieldGroup, SwitchField } = await server.ssrLoadModule('/src/components/saas-ui/form-dialog.tsx')
const { MoreActions, Pagination } = await server.ssrLoadModule('/src/components/saas-ui/list-controls.tsx')
const { Input } = await server.ssrLoadModule('/src/components/ui/input.tsx')

test('弹窗非激活页签仍保持挂载以参与表单校验', () => {
  const html = renderToStaticMarkup(h(DialogTabPanel, { id: 'guardrails', activeTab: 'basic', onReveal() {} },
    h(Input, { type: 'number', required: true, min: 1 })))
  assert.match(html, /role="tabpanel"/)
  assert.match(html, /hidden=""/)
  assert.match(html, /<input[^>]+required=""/)
})

test('高级设置默认折叠，必填字段仍挂载以参与表单校验', () => {
  const html = renderToStaticMarkup(h(FieldGroup, { title: '高级设置', summary: '超时' },
    h(Input, { type: 'number', required: true, min: 5 })))
  assert.match(html, /aria-expanded="false"/)
  assert.match(html, /<input[^>]+required=""/)
  assert.match(html, /min="5"/)
})

test('开关保留名称、选中状态及关联的帮助文本', () => {
  const html = renderToStaticMarkup(h(SwitchField, { label: '启用', hint: '应用到此厂商', checked: true, onChange() {} }))
  assert.match(html, /role="switch"/)
  assert.match(html, /aria-checked="true"/)
  assert.match(html, /aria-label="启用"/)
  const id = html.match(/aria-describedby="([^"]+)"/)?.[1]
  assert.ok(id && html.includes('id="' + id + '">应用到此厂商'))
})

test('操作菜单标明操作对象，忙碌时禁用', () => {
  const html = renderToStaticMarkup(h(MoreActions, { name: '示例模型', busy: true, disabled: true }))
  assert.match(html, /aria-haspopup="menu"/)
  assert.match(html, /aria-label="示例模型的更多操作"/)
  assert.match(html, /<button[^>]+disabled=""/)
})

test('日志分页只有前后翻页，加载时禁止重复翻页', () => {
  const html = renderToStaticMarkup(h(Pagination, { page: 2, pages: 3, total: 50, disabled: true, onPageChange() {} }))
  assert.match(html, /2 \/ 3/)
  assert.equal(html.match(/<button[^>]+disabled=""/g)?.length, 2)
  assert.doesNotMatch(html, /role="combobox"/)
})
