// What the updater decides. Run after `npm run build`.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import install from '../dist/install.js'

const { failedUpdate, listedFile, newer, windowsFiles, windowsInstall } = install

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

test('the release file is found under its new name and, in older releases, its old one', () => {
  const now = `${'a'.repeat(64)}  Vesper-0.64.0-mac-arm64.zip\n${'B'.repeat(64)} *Vesper-0.64.0-windows-x64.exe\n`
  assert.deepEqual(listedFile(now, windowsFiles('0.64.0')), { name: 'Vesper-0.64.0-windows-x64.exe', sum: 'b'.repeat(64) })
  const before = `${'c'.repeat(64)}  Vesper-0.63.0-win-x64.exe\r\n`
  assert.deepEqual(listedFile(before, windowsFiles('0.63.0')), { name: 'Vesper-0.63.0-win-x64.exe', sum: 'c'.repeat(64) })
  assert.equal(listedFile('x', windowsFiles('0.64.0')), null)
})

test('versions before 0.64.0 do not find the Windows installer, so they stop instead of trying for ever', () => {
  const line = `${'a'.repeat(64)}  ${windowsFiles('0.64.0')[0]}`
  assert.equal(line.trim().endsWith('Vesper-0.64.0-win-x64.exe'), false)  // how 0.63.0 looks for it
})
