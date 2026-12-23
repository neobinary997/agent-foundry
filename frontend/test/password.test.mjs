import assert from 'node:assert/strict'
import { after, test } from 'node:test'
import { createServer } from 'vite'

const server = await createServer({ configFile: false, optimizeDeps: { noDiscovery: true, include: [] }, server: { middlewareMode: true, ws: false }, appType: 'custom' })
after(() => server.close())
const { minimumPasswordLength, passwordError } = await server.ssrLoadModule('/src/utils/password.ts')

test('development passwords count Unicode code points and reject blank values', () => {
  assert.equal(minimumPasswordLength, 5)
  assert.ok(passwordError('1234'))
  assert.ok(passwordError('     '))
  assert.equal(passwordError('😀😀😀😀😀'), undefined)
  assert.equal(passwordError(' abc '), undefined)
})

test('production minimum and UTF-8 byte limit are enforced', () => {
  assert.ok(passwordError('12345678901234', 15))
  assert.equal(passwordError('123456789012345', 15), undefined)
  assert.equal(passwordError('😀'.repeat(18)), undefined)
  assert.ok(passwordError('😀'.repeat(19)))
})
