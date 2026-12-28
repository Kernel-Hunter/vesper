// What the updater decides. Run after `npm run build`.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import install from '../dist/install.js'

const { failedUpdate, newer, windowsInstall } = install

test('versions compare by number', () => {
  assert.equal(newer('0.64.0', '0.9.0'), true)
  assert.equal(newer('v0.64.0', '0.64.0'), false)
  assert.equal(newer('0.63.9', '0.64.0'), false)
})

test('an update that did not go in place is remembered', () => {
  assert.equal(failedUpdate('{"to":"0.64.0"}', '0.63.0'), '0.64.0')
  assert.equal(failedUpdate('{"to":"0.64.0"}', '0.64.0'), '')  // it worked
  assert.equal(failedUpdate('{"to":"0.64.0"}', '0.65.0'), '')
  for (const broken of ['', 'null', '{}', '{"to":7}', '{"to":"x"}']) assert.equal(failedUpdate(broken, '0.1.0'), '')
})

test('the Windows installer starts without a pipe and starts Vesper again only when asked', () => {
  const quit = windowsInstall('C:\\Users\\A & B\\setup.exe', false)
  assert.equal(quit.env.VESPER_SETUP, 'C:\\Users\\A & B\\setup.exe')
  assert.ok(!quit.args.join(' ').includes('|') && !quit.args.join(' ').includes('A & B'))
  assert.ok(!quit.args.join(' ').includes('--force-run') && windowsInstall('x', true).args.join(' ').includes('--force-run'))
})
