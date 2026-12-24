import assert from 'node:assert/strict'
import { after, test } from 'node:test'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'

const server = await createServer({
  configFile: false, esbuild: { jsx: 'automatic' }, optimizeDeps: { noDiscovery: true, include: [] },
  server: { middlewareMode: true, ws: false }, appType: 'custom',
})
after(() => server.close())
const { Select } = await server.ssrLoadModule('/src/components/saas-ui/select.tsx')

function render(props) {
  return renderToStaticMarkup(createElement(Select, { onValueChange: () => {}, ...props }))
}

test('空字符串可表示实际选项，不能用占位提示覆盖', () => {
  for (const label of ['暂不绑定', '全部状态']) {
    const html = render({ value: '', options: [{ value: '', label }] })
    assert.ok(html.includes('>' + label + '</span>'))
    assert.doesNotMatch(html, /请选择/)
  }
})

test('没有候选项时显示占位提示并禁用，避免误选第一项', () => {
  const html = render({ value: '99', options: [], placeholder: '暂无可选模型' })
  assert.match(html, /<button[^>]+disabled=""/)
  assert.match(html, /role="combobox"/)
  assert.match(html, />暂无可选模型<\/span>/)
})

test('展示选中的名称并保留必填语义', () => {
  const options = [{ value: '1', label: '甲' }, { value: '2', label: '乙' }]
  const html = render({ value: '2', options, required: true })
  assert.match(html, /aria-required="true"/)
  assert.match(html, />乙<\/span>/)
})
