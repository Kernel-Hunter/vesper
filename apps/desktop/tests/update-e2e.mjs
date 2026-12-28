// Presses "Update and restart" in an installed Vesper and checks what is left afterwards.
//
//   node apps/desktop/tests/update-e2e.mjs <path to Vesper> [version it should be afterwards]
//
// The app is told that it is an old version (VESPER_VERSION_OVERRIDE), so it takes the newest
// release from GitHub, the same way it does on a user's computer.
import { spawn, execFileSync } from 'node:child_process'
import { existsSync, readFileSync, statSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

const [exe, want] = process.argv.slice(2)
const PORT = 9333
const windows = process.platform === 'win32'
const sleep = ms => new Promise(done => setTimeout(done, ms))
const started = Date.now()
const say = (...words) => console.log(`[${((Date.now() - started) / 1000).toFixed(0)}s]`, ...words)

function running() {
  try {
    if (windows) {
      const out = execFileSync('powershell', ['-NoProfile', '-Command', "Get-CimInstance Win32_Process | Where-Object { $_.Name -match 'vesper' } | ForEach-Object { \"$($_.ProcessId) $($_.ParentProcessId) $($_.CommandLine)\" }"], { encoding: 'utf8' })
      return out.trim().split(/\r?\n/).filter(Boolean)
    }
    return execFileSync('pgrep', ['-fl', '[V]esper|[v]esper-engine'], { encoding: 'utf8' }).trim().split('\n').filter(l => !l.includes('update-e2e'))
  } catch { return [] }
}

async function page() {
  for (let i = 0; i < 120; i++) {
    try {
      const all = await (await fetch(`http://127.0.0.1:${PORT}/json`)).json()
      const found = all.find(t => t.type === 'page' && t.url.startsWith('http://127.0.0.1'))
      if (found) return found
    } catch { /* not up yet */ }
    await sleep(1000)
  }
  throw new Error('the window never opened')
}

function evaluate(target, expression) {
  return new Promise((done, fail) => {
    const socket = new WebSocket(target.webSocketDebuggerUrl)
    socket.onopen = () => socket.send(JSON.stringify({ id: 1, method: 'Runtime.evaluate', params: { expression, awaitPromise: true, returnByValue: true } }))
    socket.onmessage = event => { const m = JSON.parse(event.data); if (m.id === 1) { socket.close(); done(m.result?.result?.value) } }
    socket.onerror = () => fail(new Error('the window went away'))
    socket.onclose = () => done(undefined)
  })
}

const before = statSync(exe)
say('starting', exe, 'written', before.mtime.toISOString())
const app = spawn(exe, [`--remote-debugging-port=${PORT}`, ...(process.platform === 'linux' ? ['--no-sandbox'] : [])],
  { env: { ...process.env, VESPER_VERSION_OVERRIDE: '0.1.0' }, stdio: ['ignore', 'pipe', 'pipe'] })
app.stdout.on('data', d => say('out', String(d).trim())); app.stderr.on('data', d => say('err', String(d).trim()))
let exited = false
app.on('exit', (code, signal) => { exited = true; say('the app ended, code', code, signal ?? '') })

const target = await page()
say('window open')
await sleep(3000)
say('state', JSON.stringify(await evaluate(target, 'window.vesperDesktop.updateState()')))
if (process.env.UPDATE_EARLY !== '1') {
  for (let i = 0; i < 90; i++) {  // it downloads by itself first, as with a user who takes their time
    const state = await evaluate(target, 'window.vesperDesktop.updateState()')
    if (state?.ready || state?.error) break
    await sleep(2000)
  }
}
say('state', JSON.stringify(await evaluate(target, 'window.vesperDesktop.updateState()')))
say('pressing Update and restart')
say('answer', JSON.stringify(await evaluate(target, 'window.vesperDesktop.installUpdate()').catch(e => String(e))))
for (let i = 0; i < 60 && !exited; i++) await sleep(1000)
if (!exited) { say('STILL OPEN', running()); process.exit(1) }

let back = []
for (let i = 0; i < 90; i++) {
  await sleep(2000)
  back = running().filter(l => !l.includes('--type=') && !/setup|win-x64|cmd\.exe|vesper-update/i.test(l))
  if (existsSync(exe) && statSync(exe).mtimeMs !== before.mtimeMs && back.length) break
  if (i % 10 === 0) say('waiting', JSON.stringify(running()))
}
const log = join(tmpdir(), 'vesper-update.log')
if (existsSync(log)) say('log\n' + readFileSync(log, 'utf8'))
await sleep(5000)
const after = existsSync(exe) ? statSync(exe) : undefined
say('file now', after?.mtime.toISOString() ?? 'GONE', 'size', before.size, '->', after?.size)
say('running', JSON.stringify(running(), null, 1))
let version = ''
if (windows && after) version = execFileSync('powershell', ['-NoProfile', '-Command', `(Get-Item '${exe}').VersionInfo.ProductVersion`], { encoding: 'utf8' }).trim()
say('version', version || '(not read)')
const ok = after && back.length > 0 && after.ctimeMs !== before.ctimeMs && (!want || !version || version.startsWith(want))
say(ok ? 'UPDATED' : 'NOT UPDATED')
process.exit(ok ? 0 : 1)
