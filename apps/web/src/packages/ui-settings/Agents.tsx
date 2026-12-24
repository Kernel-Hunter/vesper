import { useEffect, useRef, useState } from 'react'
import { api, type OwnAgent } from '../connection/api'
import { closeSettings, currentChat, setDraft, useStore } from '../store/store'
import { Presence } from '../ui-primitives/Motion'
import { Section } from './Settings'

const WHERE = { project: 'this project', user: 'all projects', plugin: 'from a plugin' }
const CAN = [
  { id: 'read', label: 'Read only', hint: 'Reads and searches your files and the web.' },
  { id: 'edit', label: 'Edit files', hint: 'Also writes and edits files.' },
  { id: 'run', label: 'Edit and run', hint: 'Also runs commands, such as tests.' },
] as const
const PLACES = [{ id: 'user', label: 'All projects' }, { id: 'project', label: 'This project' }] as const

/** What an agent may do, in a few words. */
export function abilities(a: Pick<OwnAgent, 'tools' | 'commands'>): string {
  const edits = a.tools.includes('edit_file') || a.tools.includes('write_file'), runs = a.tools.includes('run_command')
  return [edits ? 'edits files' : '', runs ? (a.commands ? 'runs some commands' : 'runs commands') : ''].filter(Boolean).join(', ') || 'reads only'
}

function Row({ a, busy, onSwitch, onSave }: { a: OwnAgent; busy: boolean; onSwitch: () => void; onSave: (text: string) => void }) {
  const [open, setOpen] = useState(false)
  const [text, setText] = useState(a.text)
  useEffect(() => setText(a.text), [a.text])
  const use = (): void => { setDraft(old => `@${a.name} ${old}`); closeSettings() }
  return (
    <div className="mcp-row">
      <button type="button" className="mcp-main" onClick={() => setOpen(!open)} aria-expanded={open}>
        <span className={`dot ${a.on ? 'ok' : 'off'}`} />
        <strong>{a.name}</strong>
        <span className="dim">{WHERE[a.scope]}</span>
        <span className="mcp-status">{a.on ? abilities(a) : 'Off'}</span>
      </button>
      {a.on && <button type="button" className="btn sm" onClick={use} aria-label={`Use ${a.name} in the chat`}>Use</button>}
      <button type="button" className="btn sm" disabled={busy} onClick={onSwitch} aria-label={`Turn ${a.on ? 'off' : 'on'} ${a.name}`}>{a.on ? 'Turn off' : 'Turn on'}</button>
      <div className="agent-fold"><Presence fold open={open}>
        <div className="mcp-detail">
          <p className="set-desc">{a.description}</p>
          {a.commands && <p className="set-desc">Runs only <code>{a.commands.join(', ')}</code>, and commands that just read.</p>}
          {a.ignored.length > 0 && <p className="set-desc">Vesper does not use these lines of the file: {a.ignored.join(', ')}. It works with the model of the chat.</p>}
          <textarea className="mcp-config" rows={10} spellCheck={false} value={text} readOnly={a.scope === 'plugin'} onChange={e => setText(e.target.value)} aria-label={`File of ${a.name}`} />
          <p className="set-desc agent-path">{a.path}</p>
          {a.scope !== 'plugin' && (
            <div className="mcp-actions">
              <button type="button" className="btn" disabled={busy || text === a.text} onClick={() => setText(a.text)}>Reset</button>
              <button type="button" className="btn primary" disabled={busy || text === a.text} onClick={() => onSave(text)}>Save</button>
            </div>
          )}
        </div>
      </Presence></div>
    </div>
  )
}

const EMPTY = { name: '', description: '', body: '', can: 'read', scope: 'user' }

export function AgentsTab() {
  const folder = useStore(s => currentChat(s)?.cwd ?? s.server?.settings.workspace ?? '')
  const [list, setList] = useState<OwnAgent[] | null>(null)
  const [form, setForm] = useState(EMPTY)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [note, setNote] = useState('')
  const message = useRef<HTMLParagraphElement>(null)
  useEffect(() => { api.agents(folder).then(setList, e => setError((e as Error).message)) }, [folder])
  useEffect(() => { if (error) message.current?.scrollIntoView({ block: 'nearest' }) }, [error])

  const run = async (body: Parameters<typeof api.changeAgent>[1], done: string): Promise<void> => {
    setBusy(true); setError(''); setNote('')
    try {
      setList(await api.changeAgent(folder, body))
      setNote(done)
      if (body.action === 'create') setForm(EMPTY)
    } catch (e) { setError((e as Error).message) } finally { setBusy(false) }
  }
  const field = (key: keyof typeof EMPTY) => ({ value: form[key], onChange: (e: { target: { value: string } }) => setForm({ ...form, [key]: e.target.value }) })
  const ready = form.name.trim() && form.description.trim() && form.body.trim()

  return (
    <>
      <Section title="Ready to use" desc="Helpers with their own instructions and tools. Vesper hands them a task when it fits, or when you name one with @ in a message. They ask before the same steps Vesper asks for.">
        {list?.length === 0 && <p className="set-desc">None yet. Make one below, or use the ones you have: agents made for Claude Code (.claude/agents) and those of your plugins show up here.</p>}
        <div className="mcp-list">
          {list?.map(a => (
            <Row key={`${a.scope}:${a.name}`} a={a} busy={busy} onSwitch={() => void run({ action: 'switch', name: a.name, on: !a.on }, `${a.name} is ${a.on ? 'off' : 'on'}.`)}
              onSave={text => void run({ action: 'save', name: a.name, text }, `Saved ${a.name}.`)} />
          ))}
        </div>
        <div role="status">
          {note && <p className="set-desc">{note}</p>}
          {error && <p ref={message} className="mcp-error">{error}</p>}
        </div>
      </Section>
      <Section title="New agent">
        <form className="agent-form" onSubmit={e => { e.preventDefault(); if (ready) void run({ action: 'create', ...form }, 'Made. It is there from your next message.') }}>
          <label>Name<input className="input" maxLength={64} placeholder="test-writer" spellCheck={false} {...field('name')} /></label>
          <label>When to use it<input className="input" maxLength={300} placeholder="Writes missing tests after a feature is finished" {...field('description')} /></label>
          <label>What it should do<textarea className="input" rows={5} placeholder="Read the code first. Write small tests, run them, and report what they found." {...field('body')} /></label>
          <div className="agent-choice"><span id="agent-can">It may</span>
            <div className="segmented" role="group" aria-labelledby="agent-can">
              {CAN.map(c => <button type="button" key={c.id} className={form.can === c.id ? 'on' : ''} aria-pressed={form.can === c.id} onClick={() => setForm({ ...form, can: c.id })}>{c.label}</button>)}
            </div>
            <small>{CAN.find(c => c.id === form.can)?.hint}</small>
          </div>
          <div className="agent-choice"><span id="agent-place">Keep it for</span>
            <div className="segmented" role="group" aria-labelledby="agent-place">
              {PLACES.map(p => <button type="button" key={p.id} className={form.scope === p.id ? 'on' : ''} aria-pressed={form.scope === p.id} onClick={() => setForm({ ...form, scope: p.id })}>{p.label}</button>)}
            </div>
            <small className="agent-path">{form.scope === 'project' ? `${folder || 'The working folder'}: .vesper/agents` : 'Your .vesper folder: agents'}</small>
          </div>
          <div className="mcp-actions"><button type="submit" className="btn primary" disabled={busy || !ready}>Make agent</button></div>
        </form>
      </Section>
    </>
  )
}
