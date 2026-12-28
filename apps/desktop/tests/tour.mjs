// Uses the packaged app the way a person does, with a scripted model, and takes pictures.
//
//   node apps/desktop/tests/tour.mjs <path to Vesper> <folder for the pictures>
import { spawn, execFileSync } from 'node:child_process'
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { createServer } from 'node:http'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

const [exe, pictures] = process.argv.slice(2)
const sleep = ms => new Promise(done => setTimeout(done, ms))
mkdirSync(pictures, { recursive: true })
const home = mkdtempSync(join(tmpdir(), 'vesper tour '))
const project = join(home, 'my project')
mkdirSync(join(project, 'src'), { recursive: true })
writeFileSync(join(project, 'src', 'calc.py'), 'def add(a, b):\n    return a - b\n')
writeFileSync(join(project, 'notes é.txt'), 'one\ntwo\n')
const git = (...args) => execFileSync('git', args, { cwd: project, encoding: 'utf8' })
git('init', '-q', '-b', 'main'); git('config', 'user.name', 'Tour'); git('config', 'user.email', 'tour@example.com'); git('config', 'core.autocrlf', 'false')
git('add', '-A'); git('commit', '-qm', 'one')
mkdirSync(join(home, '.vesper'))
writeFileSync(join(home, '.vesper', 'config.json'), JSON.stringify({ provider: 'lmstudio', model: 'scripted', agent_mode: 'ask', workspace: project, trusted: [project], fallback: { enabled: false }, auto_update: false }))

// ---- the model
const tool = (name, args) => ({ name, args })
const SCRIPTS = {
  'fix the bug': [
    tool('update_tasks', { tasks: '[>] Read the code\n[ ] Fix it\n[ ] Run it' }), tool('read_file', { path: 'src/calc.py' }),
    tool('edit_file', { path: 'src/calc.py', old_string: 'return a - b', new_string: 'return a + b' }),
    tool('run_command', { command: 'python -c "import sys; sys.path.insert(0, \'src\'); import calc; print(\'sum\', calc.add(2, 3))"' }),
    tool('update_tasks', { tasks: '[x] Read the code\n[x] Fix it\n[x] Run it' }), 'The bug is fixed: `add` subtracted.'],
  'two at once': [[tool('edit_file', { path: 'notes é.txt', old_string: 'one', new_string: 'uno' }), tool('edit_file', { path: 'notes é.txt', old_string: 'two', new_string: 'dos' })], 'Both lines are changed.'],
  'read only': [tool('run_command', { command: 'git status 2>&1' }), tool('grep', { pattern: 'def add' }), 'Nothing asked, nothing changed.'],
}
const model = createServer((req, res) => {
  if (req.method === 'GET') { res.setHeader('content-type', 'application/json'); res.end(JSON.stringify({ object: 'list', data: [{ id: 'scripted', object: 'model', context_length: 32768 }] })); return }
  let body = ''
  req.on('data', d => { body += d }).on('end', () => {
    const { messages, stream } = JSON.parse(body)
    const text = m => typeof m.content === 'string' ? m.content : (m.content ?? []).map(p => p.text ?? '').join(' ')
    const last = messages.map(m => m.role).lastIndexOf('user')
    const script = Object.entries(SCRIPTS).find(([k]) => text(messages[last]).toLowerCase().includes(k))?.[1] ?? ['A short title']
    const step = script[Math.min(messages.slice(last + 1).filter(m => m.role === 'assistant').length, script.length - 1)]
    const message = typeof step === 'string' ? { role: 'assistant', content: step }
      : { role: 'assistant', content: null, tool_calls: [step].flat().map((call, index) => ({ index, id: `call_${Date.now()}_${index}`, type: 'function', function: { name: call.name, arguments: JSON.stringify(call.args) } })) }
    const finish = typeof step === 'string' ? 'stop' : 'tool_calls', usage = { prompt_tokens: 900, completion_tokens: 20, total_tokens: 920 }
    if (!stream) { res.setHeader('content-type', 'application/json'); res.end(JSON.stringify({ id: 'c', object: 'chat.completion', created: 1, model: 'scripted', choices: [{ index: 0, message, finish_reason: finish }], usage })); return }
    res.setHeader('content-type', 'text/event-stream')
    for (const choice of [{ index: 0, delta: message, finish_reason: null }, { index: 0, delta: {}, finish_reason: finish }]) res.write(`data: ${JSON.stringify({ id: 'c', object: 'chat.completion.chunk', created: 1, model: 'scripted', choices: [choice] })}\n\n`)
    res.end(`data: ${JSON.stringify({ id: 'c', object: 'chat.completion.chunk', created: 1, model: 'scripted', choices: [], usage })}\n\ndata: [DONE]\n\n`)
  })
}).listen(1234, '127.0.0.1')

// ---- a message from the makers of Vesper
const messages = join(home, 'announcements.json')
writeFileSync(messages, JSON.stringify({ messages: [
  { id: 'later', title: 'Not for this version', text: 'Nobody sees this.', from: '99.0.0', until: '2999-01-01' },
  { id: 'hand', title: 'Install the next version by hand', text: 'Updates do not work in this version. Your chats and settings stay.', url: 'https://github.com/Kernel-Hunter/vesper/releases/latest', link: 'Download', until: '2999-01-01' }] }))

// ---- the app
const app = spawn(exe, ['--remote-debugging-port=9334', ...(process.platform === 'linux' ? ['--no-sandbox'] : [])],
  { env: { ...process.env, VESPER_HOME: join(home, '.vesper'), VESPER_ANNOUNCEMENTS_FILE: messages }, stdio: 'ignore' })
let target
for (let i = 0; i < 90 && !target; i++) {
  await sleep(1000)
  target = await fetch('http://127.0.0.1:9334/json').then(r => r.json()).then(all => all.find(t => t.type === 'page' && t.url.startsWith('http://127.0.0.1'))).catch(() => undefined)
}
if (!target) { console.log('FAIL the window never opened'); process.exit(1) }
const socket = new WebSocket(target.webSocketDebuggerUrl)
await new Promise(done => { socket.onopen = done })
const waiting = new Map(), problems = []
let ids = 0
socket.onmessage = event => {
  const m = JSON.parse(event.data)
  if (m.id) { waiting.get(m.id)?.(m.result); waiting.delete(m.id) }
  if (m.method === 'Runtime.exceptionThrown') problems.push(m.params.exceptionDetails.exception?.description ?? m.params.exceptionDetails.text)
  if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') problems.push(m.params.args.map(a => a.value ?? a.description).join(' '))
}
const cdp = (method, params = {}) => new Promise(done => { waiting.set(++ids, done); socket.send(JSON.stringify({ id: ids, method, params })) })
const js = async expression => (await cdp('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true }))?.result?.value
await cdp('Runtime.enable')
const picture = async name => writeFileSync(join(pictures, `${name}.png`), Buffer.from((await cdp('Page.captureScreenshot', { format: 'png' })).data, 'base64'))
const button = label => `[...document.querySelectorAll('button,[role=menuitem],[role=tab]')].find(b => (b.getAttribute('aria-label') || '').startsWith(${JSON.stringify(label)}) || b.textContent.trim().startsWith(${JSON.stringify(label)}))`
const click = label => js(`(() => { const b = ${button(label)}; b?.click(); return !!b })()`)
const until = async (expression, seconds = 25) => { for (let i = 0; i < seconds * 4; i++) { if (await js(`!!(${expression})`)) return true; await sleep(250) } return false }
const says = text => `document.body.innerText.includes(${JSON.stringify(text)})`
let failed = 0
let before = Date.now()
const check = (name, ok, more = '') => {
  if (!ok) failed++
  console.log(ok ? 'ok  ' : 'FAIL', name, `(${((Date.now() - before) / 1000).toFixed(1)} s)`, ok ? '' : more)
  before = Date.now()
}
const send = async text => { await js(`document.querySelector('textarea,[contenteditable=true]').focus()`); await cdp('Input.insertText', { text }); await sleep(300)
  for (const type of ['keyDown', 'keyUp']) await cdp('Input.dispatchKeyEvent', { type, key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13, ...(type === 'keyDown' ? { text: '\r' } : {}) }) }
const calc = () => readFileSync(join(project, 'src', 'calc.py'), 'utf8')

await sleep(2500)
if (!(await js('!!document.querySelector(".environment")'))) await click('Show chat details')  // a small screen starts without it
await sleep(600)
await picture('1-start')
check('start screen names the project', await until(says('my project')))
check('a message for this version shows', await until(says('Install the next version by hand')) && !(await js(says('Not for this version'))))
await picture('1-message')
await click('Close')
check('and goes when it is closed', await until(`!${says('Install the next version by hand')}`))
await send('fix the bug')
check('an edit asks first', await until(button('Always allow edits')))
check('nothing changed before Allow', calc().includes('a - b'))
await picture('2-edit')
await click('Allow')
check('the command asks', await until(says('Run a command')))
await picture('3-command')
await click('Allow')
check('the answer arrives', await until(says('The bug is fixed')))
check('the file is changed, line ends kept', calc() === 'def add(a, b):\n    return a + b\n', JSON.stringify(calc()))
check('the command ran', await until(says('exit code 0'), 5), await js('document.querySelector("main")?.innerText.slice(-600)'))
check('the panel shows the change', await until(`document.querySelector('.environment')?.innerText.includes('calc.py')`))
check('the tasks are done', await until(`document.querySelector('.environment')?.innerText.includes('3 of 3')`))
await sleep(500); await picture('4-done')
check('review opens', await click('Review changes') && await until(says('def add')))
await sleep(600); await picture('5-review')
await cdp('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 }); await sleep(600)
await js(`[...document.querySelectorAll('button')].find(b => b.textContent.trim() === 'Undo')?.click()`); await sleep(1500)
if (calc().includes('a + b')) { await js(`[...document.querySelectorAll('[role=dialog] button, [role=alertdialog] button')].find(b => /undo/i.test(b.textContent))?.click()`); await sleep(1500) }
check('undo puts the file back', calc() === 'def add(a, b):\n    return a - b\n', JSON.stringify(calc()))
await picture('6-undone')
await send('fix the bug')
for (let i = 0; i < 40 && !(await js(`document.body.innerText.split('The bug is fixed').length > 2`)); i++) { await click('Allow'); await sleep(500) }
check('commit form opens', await until(`${button('Commit…')}?.disabled === false`) && await click('Commit…') && await until('document.querySelector(".rail-commit textarea")'))
await sleep(500); await picture('7-commit')
await js(`[...document.querySelectorAll('.rail-commit button')].find(b => /^Commit \\d/.test(b.textContent.trim()))?.click()`)
await sleep(4000)
check('the commit is made', git('log', '--oneline').trim().split('\n').length === 2, git('status', '--short'))
await send('two at once')
check('the first of two edits asks', await until(button('Always allow edits')))
await click('Allow')
check('then the second asks too', await until(`${button('Always allow edits')} && document.querySelector('.approval.waiting').innerText.includes('dos')`), await js('document.querySelector("main")?.innerText.slice(-500)'))
await picture('8-second')
await click('Allow')
check('and both are made', await until(says('Both lines are changed')) && readFileSync(join(project, 'notes é.txt'), 'utf8') === 'uno\ndos\n')
await send('read only')
check('reading asks nothing', await until(says('Nothing asked, nothing changed'), 15), await js('document.querySelector("main")?.innerText.slice(-500)'))
await picture('8-read')
await click('Settings'); await sleep(1200)
for (const tab of ['Models and keys', 'Agent', 'Plugins', 'Your agents', 'Tools (MCP)', 'Schedules', 'Appearance']) {
  check(`settings, ${tab}`, await js(`(() => { const b = [...document.querySelectorAll('[role=dialog] button')].find(b => b.textContent.trim() === ${JSON.stringify(tab)}); b?.click(); return !!b })()`)); await sleep(700)
  await picture(`9-${tab.replace(/\W+/g, '-').toLowerCase()}`)
}
check('no errors in the window', problems.length === 0, problems.join('\n'))
await cdp('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 }); await sleep(500)
const closed = new Promise(done => app.on('exit', () => done(true)))
await js('window.close()').catch(() => {})
if (process.platform !== 'darwin') check('closing the window ends the app', await Promise.race([closed, sleep(20_000)]))
await sleep(1500)
const left = () => { try { return process.platform === 'win32' ? execFileSync('tasklist', ['/FI', 'IMAGENAME eq vesper-engine.exe', '/NH'], { encoding: 'utf8' }).includes('vesper-engine') : execFileSync('pgrep', ['-f', 'vesper-engine --engine'], { encoding: 'utf8' }).trim() !== '' } catch { return false } }
if (process.platform !== 'darwin') check('no engine is left behind', !left())
model.close(); app.kill()
rmSync(home, { recursive: true, force: true, maxRetries: 3 })
console.log(failed ? `${failed} FAILED` : 'ALL OK')
process.exit(failed ? 1 : 0)
