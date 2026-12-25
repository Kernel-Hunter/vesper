import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import { api, type GitFile, type GitState, type PullRequest } from '../connection/api'
import { gitAction, gitChat, toast } from '../store/store'
import { Icon } from '../ui-primitives/Icon'
import { Presence } from '../ui-primitives/Motion'
import { canOpenPull, checkWords, newPullUrl, splitPath, suggestBranch, suggestMessage } from './rail'

const SHOWN_FILES = 5

export function Section({ title, meta, children }: { title: string; meta?: ReactNode; children: ReactNode }) {
  return <section className="rail-section" aria-label={title}>
    <header><h2>{title}</h2>{meta && <span className="rail-meta">{meta}</span>}</header>
    {children}
  </section>
}

function Lines({ add, del }: { add: number | null; del: number | null }) {
  if (add === null || del === null) return <small className="rail-muted">binary</small>
  return <small className="rail-lines">{add > 0 && <span className="stat-add">+{add.toLocaleString()}</span>} {del > 0 && <span className="stat-del">−{del.toLocaleString()}</span>}</small>
}

const files = (n: number): string => `${n} file${n === 1 ? '' : 's'}`

/** Asks the small model for the words of a commit or a pull request. What the user typed meanwhile (`now`) wins. */
function WriteIt({ folder, kind, chosen, now, disabled, onText }: {
  folder: string; kind: 'commit' | 'pull'; chosen?: string[]; now: string; disabled: boolean; onText: (title: string, body: string) => void
}) {
  const [writing, setWriting] = useState(false)
  const here = useRef(true)
  const text = useRef(now)
  text.current = now
  useEffect(() => { here.current = true; return () => { here.current = false } }, [])
  const write = async (): Promise<void> => {
    const before = now
    setWriting(true)
    try {
      const { title, body } = await api.gitMessage(folder, kind, chosen)
      if (here.current && text.current === before) onText(title, body)
    } catch (e) { if (here.current) toast(e instanceof Error ? e.message : 'The model did not answer.', 'error') }
    if (here.current) setWriting(false)
  }
  return <button type="button" className="rail-write" disabled={disabled || writing} onClick={() => void write()}
    title="Your small model reads the changes and writes this. You can edit it."><Icon name="spark" size={13} />{writing ? 'Writing…' : 'Write it for me'}</button>
}

const Close = ({ working, onClick }: { working: boolean; onClick: () => void }): ReactNode =>
  <button type="button" className="icon-btn sm" aria-label="Cancel" title="Cancel (Esc)" disabled={working} onClick={onClick}><Icon name="close" size={14} /></button>

const sendKeys = (send: () => void, cancel: () => void) => (e: KeyboardEvent): void => {
  if (e.key === 'Escape') { e.stopPropagation(); cancel() } else if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); send() }
}

/** The changes beside a chat, and the way from them to a commit, a branch and a pull request. */
export function Changes({ folder, git, chatFiles, pull, busy, title, uncertain }: {
  folder: string; git: GitState | null; chatFiles: GitFile[]; pull: PullRequest | null; busy: boolean; title: string; uncertain: boolean
}) {
  const [all, setAll] = useState(false)
  const [form, setForm] = useState<'commit' | 'pull' | null>(null)
  const [message, setMessage] = useState('')
  const [left, setLeft] = useState<Set<string>>(new Set()) // files the user took out of the commit
  const [branch, setBranch] = useState<string | null>(null) // the name of a new branch, while one is asked for
  const [body, setBody] = useState('')
  const [draft, setDraft] = useState(false)
  const [working, setWorking] = useState('')
  const listed = git ? git.changes.files : chatFiles
  const count = git ? git.changes.count : listed.length
  const add = git ? git.changes.add : listed.reduce((n, f) => n + (f.add ?? 0), 0)
  const del = git ? git.changes.del : listed.reduce((n, f) => n + (f.del ?? 0), 0)
  const open = listed.filter(f => !f.committed)
  const taken = open.filter(f => !left.has(f.path)).map(f => f.path)
  const uncommitted = git?.changes.uncommitted ?? 0
  const cut = !!git && count > listed.length // more than 300: the others are committed too, unless files are taken out
  const sent = cut && !left.size ? undefined : taken // only what the form shows: a file may appear meanwhile
  const number = sent ? sent.length : uncommitted
  const choosing = form === 'commit'
  const shown = all || choosing ? listed : listed.slice(0, SHOWN_FILES)
  const close = (): void => { setForm(null); setBranch(null); setLeft(new Set()) }
  const pushable = !!git?.remote && !!git.branch && (!git.upstream || git.ahead > 0) && !git.worktree
  const off = busy || !!working
  const byChat = chatFiles.map(f => f.path)

  /** Takes a file out of the commit or puts it back; a message nobody touched keeps naming the right files. */
  const take = (path: string): void => {
    const next = new Set(left)
    if (!next.delete(path)) next.add(path)
    const words = (out: Set<string>): string => suggestMessage(open.filter(f => !out.has(f.path)), title, byChat)
    if (message === words(left) || !message) setMessage(words(next))
    setLeft(next)
  }
  const commit = async (push: boolean): Promise<void> => {
    if (off || !message.trim() || !number || (branch !== null && !branch.trim())) return
    setWorking('Committing…')
    const more = { folder }
    const chat = gitChat() // the user may open another chat before the last step
    const branched = branch === null || await gitAction('branch', branch, more, chat)
    if (branched) setBranch(null) // it is there now, also if the commit is refused
    if (branched && await gitAction('commit', message, { ...more, files: sent }, chat)) {
      if (push) { setWorking('Pushing…'); await gitAction('push', undefined, more, chat) }
      close()
    }
    setWorking('')
  }
  const send = async (): Promise<void> => {
    if (off || !message.trim()) return
    setWorking('Opening…')
    if (await gitAction('pull', message, { folder, body, draft })) close()
    setWorking('')
  }
  const review = (path?: string): void => { window.dispatchEvent(new CustomEvent('vesper:review', { detail: { view: git ? 'git' : 'chat', path } })) }
  const state = pull && checkWords(pull)
  const web = git && !pull ? newPullUrl(git) : ''

  return <Section title="Changes">
    {(count > 0 || pushable || (git && !pull && canOpenPull(git))) && <div className="rail-row still rail-totals">
      {count > 0 && <button type="button" className="rail-review" title="Review changes" onClick={() => review()}><Icon name="diff" size={16} /><Lines add={add} del={del} /></button>}
      {form === null && <span className="rail-next">
        {uncommitted > 0 && <button type="button" className="btn sm ghost" disabled={off || !!git?.blocked}
          onClick={() => {
            const secret = open.filter(f => f.secret).map(f => f.path)
            setLeft(new Set(secret))
            setMessage(suggestMessage(open.filter(f => !f.secret), title, byChat))
            setForm('commit')
          }}>Commit…</button>}
        {pushable && <button type="button" className="btn sm ghost" disabled={off} title={`Send ${git!.branch} to ${git!.web || 'origin'}`}
          onClick={() => { setWorking('Pushing…'); void gitAction('push', undefined, { folder }).finally(() => setWorking('')) }}>{working || 'Push'}</button>}
        {git && !pull && canOpenPull(git) && <button type="button" className="btn sm ghost" disabled={off}
          onClick={() => { setMessage(git.own === 1 && git.subject ? git.subject : suggestMessage([], title)); setBody(''); setForm('pull') }}>Pull request…</button>}
      </span>}
    </div>}
    {pull && state && <a className="rail-row rail-pull" href={pull.url} target="_blank" rel="noreferrer" title={pull.title}>
      <Icon name="branch" size={16} /><span className="rail-label">#{pull.number} {pull.title}</span><span className={`rail-value tone-${state.tone}`}>{state.text}</span></a>}
    <Presence fold open={choosing && !!git}><form className="rail-commit" aria-label="Commit" onSubmit={e => { e.preventDefault(); void commit(false) }}
      onKeyDown={sendKeys(() => void commit(false), close)}>
      <div className="rail-form-head"><label htmlFor="commit-message">Message</label>
        <WriteIt folder={folder} kind="commit" chosen={sent} now={message} disabled={off || !number} onText={(t, b) => setMessage(b ? `${t}\n\n${b}` : t)} />
        <Close working={!!working} onClick={close} /></div>
      <textarea id="commit-message" className="input" autoFocus rows={3} maxLength={5000} value={message} onChange={e => setMessage(e.target.value)} />
      {git?.worktree ? null : branch === null ? <p className="rail-branch">On <code>{git?.branch}</code>
        <button type="button" onClick={() => setBranch(suggestBranch(message.split('\n')[0]!) || suggestBranch(title))}>New branch…</button></p>
        : <p className="rail-branch"><label htmlFor="commit-branch">New branch</label>
          <input id="commit-branch" className="input" autoFocus value={branch} maxLength={200} spellCheck={false} placeholder="fix-the-login" onChange={e => setBranch(e.target.value)} />
          <button type="button" onClick={() => setBranch(null)}>Stay on {git?.branch}</button></p>}
      <div className="rail-actions">
        <button type="submit" className="btn sm primary" disabled={!message.trim() || !number || off || branch?.trim() === ''}>{working || `Commit ${files(number)}`}</button>
        {git?.remote && !git.worktree && <button type="button" className="btn sm ghost" disabled={!message.trim() || !number || off || branch?.trim() === ''} onClick={() => void commit(true)}>Commit and push</button>}
      </div>
    </form></Presence>
    <Presence fold open={form === 'pull' && !!git}><form className="rail-commit" aria-label="Pull request" onSubmit={e => { e.preventDefault(); void send() }}
      onKeyDown={sendKeys(() => void send(), close)}>
      <div className="rail-form-head"><label htmlFor="pull-title">Title</label>
        <WriteIt folder={folder} kind="pull" now={`${message}\n${body}`} disabled={off} onText={(t, b) => { setMessage(t); setBody(b) }} />
        <Close working={!!working} onClick={close} /></div>
      <input id="pull-title" className="input" autoFocus maxLength={250} value={message} onChange={e => setMessage(e.target.value)} />
      <label htmlFor="pull-body">Description</label>
      <textarea id="pull-body" className="input" rows={6} maxLength={60000} value={body} onChange={e => setBody(e.target.value)} />
      <label className="rail-check"><input type="checkbox" checked={draft} onChange={e => setDraft(e.target.checked)} />Open as a draft</label>
      <p>{git?.own} commit{git?.own === 1 ? '' : 's'} from <code>{git?.branch}</code> into <code>{git?.default_branch}</code>.
        {uncommitted > 0 && ` ${files(uncommitted)} not committed yet will not be in it.`}</p>
      <div className="rail-actions">
        <button type="submit" className="btn sm primary" disabled={!message.trim() || off}>{working || 'Open pull request'}</button>
        {web && <a className="btn sm ghost" href={web} target="_blank" rel="noreferrer">On GitHub</a>}
      </div>
    </form></Presence>
    {listed.length ? <ul className="rail-files">{shown.map(f => {
      const [name, place] = splitPath(f.path)
      return <li key={f.path}>{choosing && !f.committed && <input type="checkbox" className="rail-pick" aria-label={`Commit ${f.path}`} title={f.secret ? 'This file looks like it holds secrets' : undefined} checked={!left.has(f.path)} disabled={!!working}
        onChange={() => take(f.path)} />}
        <button type="button" className="rail-row" title={`${f.path}\nReview changes`} onClick={() => review(f.path)}>
          <span className={`rail-status ${f.status}`} role="img" aria-label={f.status}>{f.status[0]!.toUpperCase()}</span>
          <span className="rail-label">{name}{place && <small>{place}</small>}</span><Lines add={f.add} del={f.del} /></button></li>
    })}</ul> : <p className="rail-empty">{uncertain ? 'Reading the folder…' : git?.changes.failed ? 'Git could not list the changes of this repository in time.' : git ? 'Nothing has changed since the last commit.' : 'No file edits in this chat yet.'}</p>}
    {count > SHOWN_FILES && !choosing && <button type="button" className="rail-more" onClick={() => setAll(!all)}>
      {all ? 'Show fewer' : `Show ${Math.min(count, listed.length) - SHOWN_FILES} more`}</button>}
    {(all || choosing) && count > listed.length && <p className="rail-empty">{count - listed.length} more are not listed.</p>}
    {uncommitted > 0 && git?.blocked && <p className="rail-empty">Cannot commit now: {git.blocked}.</p>}
  </Section>
}
