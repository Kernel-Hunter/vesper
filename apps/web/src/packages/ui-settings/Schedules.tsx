import { useEffect, useRef, useState, type FormEvent } from 'react'
import { api, type Schedule, type ScheduleFields, type ScheduleState } from '../connection/api'
import { askFolder, canPickFolder, closeSettings, currentChat, openSession, useStore } from '../store/store'
import { ago } from '../ui-layout/sessions'
import { Presence } from '../ui-primitives/Motion'
import { Section } from './Settings'
import { nextRun, taskName, whenLabel, whenParts, whenText, type WhenKind } from './when'

const TIMES: { id: WhenKind; label: string }[] = [
  { id: 'daily', label: 'Every day' }, { id: 'weekdays', label: 'Weekdays' }, { id: 'weekends', label: 'Weekends' },
  { id: 'hour', label: 'Every hour' }, { id: 'custom', label: 'Other…' },
]
const MODES = [
  { id: 'ask', label: 'Read and report', hint: 'Edits, and commands no rule of yours allows, are refused: nobody is there to approve them.' },
  { id: 'auto-edit', label: 'Edit files', hint: 'Changes files in the folder. Commands that would ask are refused.' },
  { id: 'yolo', label: 'Full access', hint: 'Edits and runs commands without asking. Only for work you would trust it with while you are away.' },
  { id: 'plan', label: 'Plan', hint: 'Reads and writes a plan. Changes nothing.' },
]

function Form({ from, folder, busy, onSave, onCancel }: {
  from: Schedule | null; folder: string; busy: boolean; onSave: (name: string, fields: ScheduleFields) => void; onCancel: () => void
}) {
  const [name, setName] = useState(from?.name ?? '')
  const [prompt, setPrompt] = useState(from?.prompt ?? '')
  const [place, setPlace] = useState(from?.folder ?? folder)
  const [when, setWhen] = useState(() => whenParts(from?.when ?? 'weekdays 09:00'))
  const [mode, setMode] = useState(from?.mode ?? 'ask')
  const first = useRef<HTMLInputElement & HTMLTextAreaElement>(null)
  useEffect(() => first.current?.focus(), [])
  const id = from ? from.name : taskName(name, when.time)
  const ready = !!id && !!prompt.trim() && !!place.trim() && !!whenText(when)
  const save = (e: FormEvent): void => {
    e.preventDefault()
    if (ready) onSave(id, { prompt, folder: place, when: whenText(when), mode })
  }
  return (
    <form className="sched-form" onSubmit={save}>
      {!from && <label>Name<input ref={first} className="input" value={name} maxLength={60} onChange={e => setName(e.target.value)} placeholder="morning-report" /></label>}
      <label>What to do
        <textarea ref={from ? first : undefined} className="input" rows={3} value={prompt} maxLength={20_000} onChange={e => setPrompt(e.target.value)}
          placeholder="Summarize yesterday's commits and list the tests that fail" /></label>
      <div className="sched-line">
        <label>When
          <select className="input" value={when.kind} onChange={e => setWhen({ ...when, kind: e.target.value as WhenKind, custom: whenText(when) })}>
            {TIMES.map(t => <option key={t.id} value={t.id}>{t.label}</option>)}
          </select></label>
        {when.kind === 'custom'
          ? <label className="grow">Days and time, or an interval<input className="input" value={when.custom} onChange={e => setWhen({ ...when, custom: e.target.value })} placeholder="mon,thu 10:00 or every 30m" /></label>
          : when.kind !== 'hour' && <label>At<input className="input" type="time" required value={when.time} onChange={e => { if (e.target.value) setWhen({ ...when, time: e.target.value }) }} /></label>}
        <label>It may
          <select className="input" value={mode} onChange={e => setMode(e.target.value)}>
            {MODES.filter(m => m.id !== 'plan' || from?.mode === 'plan').map(m => <option key={m.id} value={m.id}>{m.label}</option>)}
          </select></label>
      </div>
      <p className={`set-desc${mode === 'yolo' ? ' sched-warn' : ''}`}>{MODES.find(m => m.id === mode)?.hint}</p>
      <label>Folder
        <span className="sched-folder">
          <input className="input mono" value={place} onChange={e => setPlace(e.target.value)} spellCheck={false} />
          {canPickFolder() && <button type="button" className="btn" onClick={() => void askFolder().then(p => { if (p) setPlace(p) })}>Choose…</button>}
        </span></label>
      <div className="mcp-actions">
        <button type="button" className="btn" onClick={onCancel}>Cancel</button>
        <button type="submit" className="btn primary" disabled={busy || !ready}>{from ? 'Save' : 'Add schedule'}</button>
      </div>
    </form>
  )
}

function Row({ s, busy, now, act, onSave }: {
  s: Schedule; busy: boolean; now: number; act: (action: 'run' | 'pause' | 'resume' | 'remove') => void; onSave: (fields: ScheduleFields) => Promise<boolean>
}) {
  const [open, setOpen] = useState(false)
  const [editing, setEditing] = useState(false)
  const [sure, setSure] = useState(false)
  const failed = !!s.result && !s.result.ok
  return (
    <div className="mcp-row sched-row">
      <button type="button" className="mcp-main" onClick={() => { setOpen(!open); setSure(false) }} aria-expanded={open}>
        <span className={`dot ${s.running ? 'busy' : failed ? 'bad' : s.paused ? 'off' : 'ok'}`} />
        <strong>{s.name}</strong>
        <span className="dim">{whenLabel(s.when)}</span>
        <span className="mcp-status">{s.running ? 'Running…' : s.paused ? 'Paused' : s.next_at ? nextRun(s.next_at, now) : s.next}</span>
      </button>
      <button type="button" className="btn sm" disabled={busy || s.running} onClick={() => act('run')} aria-label={`Run ${s.name} now`}>Run now</button>
      <button type="button" className="btn sm" disabled={busy} onClick={() => act(s.paused ? 'resume' : 'pause')} aria-label={`${s.paused ? 'Continue' : 'Pause'} ${s.name}`}>{s.paused ? 'Continue' : 'Pause'}</button>
      <Presence open={open} fold>
        <div className="mcp-detail">
          {editing
            ? <Form from={s} folder={s.folder} busy={busy} onCancel={() => setEditing(false)} onSave={(_, fields) => void onSave(fields).then(ok => { if (ok) setEditing(false) })} />
            : <>
              <p className="sched-prompt">{s.prompt}</p>
              <p className="set-desc">{MODES.find(m => m.id === s.mode)?.label ?? s.mode} in <code>{s.folder}</code></p>
              {s.result && <p className={failed ? 'mcp-error' : 'set-desc'}>
                Last run {ago(s.result.at * 1000, now) === 'now' ? 'just now' : `${ago(s.result.at * 1000, now)} ago`}{failed ? `, failed: ${s.result.error || 'unknown error'}` : s.result.text ? `: ${s.result.text}` : ''}</p>}
              <div className="mcp-actions">
                {s.result?.session && <button type="button" className="btn sm" onClick={() => { closeSettings(); void openSession(s.result!.session!) }}>Open the last run</button>}
                <button type="button" className="btn sm" onClick={() => setEditing(true)}>Edit</button>
                <button type="button" className={`btn sm${sure ? ' danger' : ''}`} disabled={busy} onClick={() => (sure ? act('remove') : setSure(true))} onBlur={() => setSure(false)}>{sure ? 'Delete it?' : 'Delete'}</button>
              </div>
            </>}
        </div>
      </Presence>
    </div>
  )
}

export function SchedulesTab() {
  const [state, setState] = useState<ScheduleState | null>(null)
  const [adding, setAdding] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [note, setNote] = useState('')
  const [now, setNow] = useState(Date.now)
  const folder = useStore(s => currentChat(s)?.cwd || s.server?.settings.workspace || s.server?.home || '')

  useEffect(() => { // a run ends, or the terminal changes the list, while this is open
    let live = true
    const load = (): void => { api.schedules().then(s => { if (live) { setState(s); setNow(Date.now()) } }, e => { if (live) setError((e as Error).message) }) }
    load()
    const t = setInterval(load, 4000)
    return () => { live = false; clearInterval(t) }
  }, [])

  const run = async (action: string, name: string, fields: Partial<ScheduleFields> = {}): Promise<boolean> => {
    setBusy(true); setError(''); setNote('')
    try {
      const next = await api.changeSchedule(action, name, fields)
      setState(next); setNow(Date.now()); setNote(next.note ?? '')
      return true
    } catch (e) { setError((e as Error).message); return false } finally { setBusy(false) }
  }

  if (!state) return error ? <p className="mcp-error">{error}</p> : null
  return (
    <Section title="Tasks at set times" desc="Vesper does a task by itself at the times you choose and saves each run as a chat. A run missed while the computer sleeps starts when it wakes.">
      <div className="mcp-list">
        {state.schedules.map(s => <Row key={s.name} s={s} busy={busy} now={now} act={a => void run(a, s.name)} onSave={fields => run('change', s.name, fields)} />)}
      </div>
      {!state.schedules.length && !adding && <p className="set-desc">Nothing is scheduled yet.</p>}
      <div role="status">
        {error && <p className="mcp-error">{error}</p>}
        {note && <p className="set-desc sched-note">{note}</p>}
        {!note && !!state.schedules.length && !state.background && <p className="set-desc sched-note">These run while Vesper is open.</p>}
      </div>
      <Presence open={adding} fold>
        <Form from={null} folder={folder} busy={busy} onCancel={() => setAdding(false)} onSave={(name, fields) => void run('add', name, fields).then(ok => { if (ok) setAdding(false) })} />
      </Presence>
      {!adding && <button type="button" className="btn sched-new" onClick={() => { setError(''); setAdding(true) }}>New schedule</button>}
    </Section>
  )
}
