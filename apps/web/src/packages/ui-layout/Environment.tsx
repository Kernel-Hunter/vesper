import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { api, type CheckState, type GitFile, type GitState, type PullRequest, type Surroundings } from '../connection/api'
import {
  currentBusy, currentChat, folderName, gitAction, openSettings, setCheckCommand, setDraft, toast, useStore,
} from '../store/store'
import { Presence } from '../ui-primitives/Motion'
import { Icon, type IconName } from '../ui-primitives/Icon'
import { Switch } from '../ui-primitives/Menu'
import { FolderMenu, useMenuAt } from './FolderMenu'
import { useWorkspace } from './useAround'
import { changeStats, conversationChanges } from './changes'
import { checkWords, deleteQuestion, newPullUrl, parentOf, since, splitPath, suggestMessage, syncWords } from './rail'

const SHOWN_FILES = 5
const review = (): void => { window.dispatchEvent(new Event('vesper:review')) }

function Section({ title, meta, children }: { title: string; meta?: ReactNode; children: ReactNode }) {
  return <section className="rail-section" aria-label={title}>
    <header><h2>{title}</h2>{meta && <span className="rail-meta">{meta}</span>}</header>
    {children}
  </section>
}

/** One fact with its value. With children it opens to show them. */
function Fact({ icon, label, value, onClick, children, title }: {
  icon: IconName; label: string; value: ReactNode; onClick?: (e: React.MouseEvent<HTMLButtonElement>) => void; children?: ReactNode; title?: string
}) {
  const [open, setOpen] = useState(false)
  return <>
    <button type="button" className="rail-row" title={title} aria-expanded={children ? open : undefined}
      onClick={e => { if (children) setOpen(!open); else onClick?.(e) }}>
      <Icon name={icon} size={16} /><span className="rail-label">{label}</span><span className="rail-value">{value}</span>
    </button>
    {children && <Presence fold open={open}><div className="rail-open">{children}</div></Presence>}
  </>
}

function Lines({ add, del }: { add: number | null; del: number | null }) {
  if (add === null || del === null) return <small className="rail-muted">binary</small>
  return <small className="rail-lines">{add > 0 && <span className="stat-add">+{add.toLocaleString()}</span>} {del > 0 && <span className="stat-del">−{del.toLocaleString()}</span>}</small>
}

function Checks({ workspace }: { workspace: string }) {
  const [check, setCheck] = useState<CheckState | null>(null)
  const [draft, setText] = useState<string | null>(null)
  useEffect(() => {
    let live = true
    const load = (): void => { api.check(workspace).then(c => { if (live) { setCheck(c); setText(null) } }, () => { if (live) setCheck(null) }) }
    load()
    window.addEventListener('vesper:check-changed', load)
    return () => { live = false; window.removeEventListener('vesper:check-changed', load) }
  }, [workspace])
  if (!check) return null
  const text = draft ?? (check.command || check.suggestion)
  return <Fact icon="check" label="Checks" value={check.command ? <code>{check.command}</code> : 'Off'}>
    <form onSubmit={e => { e.preventDefault(); void setCheckCommand(text.trim() || 'off') }}>
      <p>Runs after Vesper edits files. What fails goes back to it, up to three times.</p>
      <input className="input" value={text} aria-label="Check command" maxLength={500} placeholder="npm test" spellCheck={false}
        onChange={e => setText(e.target.value)} />
      <div className="rail-actions">
        <button type="submit" className="btn sm ghost" disabled={!text.trim() || text.trim() === check.command}>{check.command ? 'Save' : 'Turn on'}</button>
        {check.command && <button type="button" className="btn sm ghost" onClick={() => void setCheckCommand('off')}>Turn off</button>}
      </div>
    </form>
  </Fact>
}

function Place({ workspace, home, info, busy: answering, title }: { workspace: string; home: string; info: Surroundings | null; busy: boolean; title: string }) {
  const menu = useMenuAt()
  const [doing, setDoing] = useState(false) // a copy or a merge takes a moment: no second click meanwhile
  const busy = answering || doing
  const act = (...args: Parameters<typeof gitAction>): void => { setDoing(true); void gitAction(...args).finally(() => setDoing(false)) }
  const git = info?.git.repo ? info.git as GitState : null
  // Asked here and not in a system dialog: that takes the keyboard from the app the user is typing in, and Enter would delete.
  const [deleting, setDeleting] = useState('') // the branch of the copy the user is asked about
  return <Section title="Environment">
    <button type="button" className="rail-row" title={workspace} {...menu.button}>
      <Icon name="folder" size={16} />
      <span className="rail-label">{folderName(git?.worktree?.main || workspace) || 'Choose a folder'}
        <small>{info && !info.exists ? 'does not exist any more' : git?.worktree ? 'separate copy' : parentOf(workspace, home)}</small></span>
    </button>
    <FolderMenu workspace={workspace} at={menu.at} onClose={menu.close} />
    {git && <div className="rail-row still" title={git.repo ?? ''}>
      <Icon name="branch" size={16} /><span className="rail-label">{git.branch || `Detached at ${git.head}`}</span>
      <span className="rail-value">{syncWords(git)}</span>
    </div>}
    {git && (git.worktree && deleting === git.worktree.branch ? <div key="delete" className="rail-open flat" role="alertdialog" aria-label="Delete the copy">
      <p>{deleteQuestion(git.worktree)}</p>
      <div className="rail-actions">
        <button type="button" className="btn sm ghost danger" disabled={busy} onClick={() => { setDeleting(''); act('discard') }}>Delete it</button>
        <button type="button" className="btn sm ghost" autoFocus onClick={() => setDeleting('')}>Keep it</button>
      </div>
    </div> : git.worktree ? <div className="rail-open flat">
      <p>A separate copy, started from {git.worktree.base || 'HEAD'}. The main folder and other chats stay as they are.</p>
      <div className="rail-actions">
        <button type="button" className="btn sm ghost" disabled={busy} onClick={() => act('merge')}>Merge into {git.worktree.base || 'main folder'}</button>
        <button type="button" className="btn sm ghost danger" disabled={busy} onClick={() => setDeleting(git.worktree!.branch)}>Delete copy…</button>
      </div>
    </div> : <Switch on={false} disabled={busy} label="Work in a separate copy" title="A worktree on its own branch. Merge it back when the work is done."
      onChange={() => act('worktree', title)} />)}
    {git && <Switch on={git.auto} disabled={busy} label="Commit every answer" title="Commits the files Vesper changed after each answer. Undo takes the commit back."
      onChange={on => act(on ? 'auto_on' : 'auto_off')} />}
    {info && <Fact icon="doc" label="Instructions" value={info.instructions.length || 'None'}>
      {info.instructions.length ? <ul className="rail-list">{info.instructions.map(f => <li key={f.path} title={f.path}><span>{f.name}</span><small>{f.scope === 'you' ? 'every project' : 'this project'}</small></li>)}</ul>
        : <><p>An AGENTS.md tells Vesper how this project works.</p><div className="rail-actions">
          <button type="button" className="btn sm ghost" onClick={() => { setDraft('Look at this project and write an AGENTS.md that tells a coding agent how to work in it.'); window.dispatchEvent(new Event('vesper:focus-composer')) }}>Write one</button></div></>}
    </Fact>}
    {info && <Fact icon="star" label="Memory" value={info.notes.length || 'Empty'}>
      {info.notes.length ? <ul className="rail-list notes">{info.notes.map((n, i) => <li key={i}><span>{n.text}</span></li>)}</ul>
        : <p>Tell Vesper to remember something, and the note is kept here for later chats.</p>}
    </Fact>}
    <Checks workspace={workspace} />
  </Section>
}

/** The tool servers in one line: how many work, or what waits for the user. */
function ServersLine({ servers }: { servers: Surroundings['servers'] }) {
  const count = (status: string): number => servers.filter(s => s.status === status).length
  const failed = count('failed'), waiting = count('needs approval')
  return <section className="rail-section"><button type="button" className="rail-head" onClick={() => openSettings('tools')}>
    <h2>Tool servers</h2><Icon name="chevron" size={13} />
    <span className="rail-value">{!servers.length ? 'None' : failed ? <span className="tone-err">{failed} failed</span> : waiting ? <span className="tone-wait">{waiting} to approve</span> : `${count('ready')} of ${servers.length} ready`}</span>
  </button></section>
}

function Changes({ git, chatFiles, pull, busy, title, uncertain }: {
  git: GitState | null; chatFiles: GitFile[]; pull: PullRequest | null; busy: boolean; title: string; uncertain: boolean
}) {
  const [all, setAll] = useState(false)
  const [message, setMessage] = useState<string | null>(null)
  const [working, setWorking] = useState(false)
  const files = git ? git.changes.files : chatFiles
  const count = git ? git.changes.count : files.length
  const add = git ? git.changes.add : files.reduce((n, f) => n + (f.add ?? 0), 0)
  const del = git ? git.changes.del : files.reduce((n, f) => n + (f.del ?? 0), 0)
  const shown = all ? files : files.slice(0, SHOWN_FILES)
  const act = async (action: 'commit' | 'push', text?: string): Promise<void> => {
    setWorking(true)
    if (await gitAction(action, text)) setMessage(null)
    setWorking(false)
  }
  const pushable = !!git?.remote && !!git.branch && (!git.upstream || git.ahead > 0) && !git.worktree
  const open = git && !pull ? newPullUrl(git) : ''
  const state = pull && checkWords(pull)
  const commit = !!git?.changes.uncommitted && <button type="button" className="btn sm ghost" disabled={busy || !!git.blocked}
    onClick={() => setMessage(suggestMessage(files, title))}>Commit…</button>
  const push = pushable && <button type="button" className="btn sm ghost" disabled={busy || working} title={`Send ${git!.branch} to ${git!.web || 'origin'}`} onClick={() => void act('push')}>{working ? 'Pushing…' : 'Push'}</button>
  return <Section title="Changes">
    {(count > 0 || pushable || open) && <div className="rail-row still rail-totals">
      {count > 0 && <button type="button" className="rail-review" title="Review changes" onClick={review}><Icon name="diff" size={16} /><Lines add={add} del={del} /></button>}
      {message === null && <span className="rail-next">{commit}{push}{open && <a className="btn sm ghost" href={open} target="_blank" rel="noreferrer">Open pull request</a>}</span>}
    </div>}
    {pull && state && <a className="rail-row rail-pull" href={pull.url} target="_blank" rel="noreferrer" title={pull.title}>
      <Icon name="branch" size={16} /><span className="rail-label">#{pull.number} {pull.title}</span><span className={`rail-value tone-${state.tone}`}>{state.text}</span></a>}
    {files.length ? <ul className="rail-files">{shown.map(f => {
      const [name, folder] = splitPath(f.path)
      return <li key={f.path}><button type="button" className="rail-row" title={`${f.path}\nReview changes`} onClick={review}>
        <span className={`rail-status ${f.status}`} role="img" aria-label={f.status}>{f.status[0]!.toUpperCase()}</span>
        <span className="rail-label">{name}{folder && <small>{folder}</small>}</span><Lines add={f.add} del={f.del} /></button></li>
    })}</ul> : <p className="rail-empty">{uncertain ? 'Reading the folder…' : git?.changes.failed ? 'Git could not list the changes of this repository in time.' : git ? 'Nothing has changed since the last commit.' : 'No file edits in this chat yet.'}</p>}
    {count > SHOWN_FILES && <button type="button" className="rail-more" onClick={() => setAll(!all)}>
      {all ? 'Show fewer' : `Show ${Math.min(count, files.length) - SHOWN_FILES} more`}</button>}
    {all && count > files.length && <p className="rail-empty">{count - files.length} more are not listed.</p>}
    {!!git?.changes.uncommitted && git.blocked && <p className="rail-empty">Cannot commit now: {git.blocked}.</p>}
    {message !== null ? <form className="rail-commit" onSubmit={e => { e.preventDefault(); void act('commit', message) }}>
      <textarea className="input" autoFocus rows={3} maxLength={5000} aria-label="Commit message" value={message} onChange={e => setMessage(e.target.value)}
        onKeyDown={e => { if (e.key === 'Escape') { e.stopPropagation(); setMessage(null) } else if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); if (message.trim()) void act('commit', message) } }} />
      <div className="rail-actions">
        <button type="submit" className="btn sm primary" disabled={!message.trim() || working || busy}>{working ? 'Committing…' : `Commit ${git?.changes.uncommitted ?? ''} file${git?.changes.uncommitted === 1 ? '' : 's'}`}</button>
        <button type="button" className="btn sm ghost" onClick={() => setMessage(null)}>Cancel</button>
      </div>
    </form> : null}
  </Section>
}

function Tasks({ tasks }: { tasks: { text: string; status: string }[] }) {
  return <Section title="Tasks" meta={`${tasks.filter(t => t.status === 'done').length} of ${tasks.length}`}>
    <ul className="rail-tasks">{tasks.map((t, i) => <li key={i} className={t.status}>
      <span className="rail-mark" role="img" aria-label={t.status === 'done' ? 'Done' : t.status === 'active' ? 'In progress' : 'To do'}>{t.status === 'done' && <Icon name="check" size={11} />}</span><span>{t.text}</span></li>)}</ul>
  </Section>
}

function Background({ chatId, running, reload }: { chatId: string; running: Surroundings['running']; reload: () => void }) {
  return <Section title="Background tasks">
    {running.map(j => <div key={j.number} className="rail-row still" title={j.command}><Icon name="terminal" size={16} /><span className="rail-label">{j.command}</span>
      <span className="rail-value">{since(j.seconds)}</span>
      <button type="button" className="rail-stop" aria-label={`Stop ${j.command}`} title="Stop" onClick={() => { api.stopJob(chatId, j.number).then(reload, () => { toast('That command had already ended.'); reload() }) }}><span className="stop-square" /></button></div>)}
  </Section>
}

/** What this chat works on and with: its folder, its changes and its tasks. */
export function Environment({ onClose }: { onClose: () => void }) {
  const chat = useStore(currentChat)
  const busy = useStore(currentBusy)
  const home = useStore(s => s.server?.home ?? '')
  const workspace = useWorkspace()
  const chatId = chat?.id ?? ''
  const info = useStore(s => s.around)
  const pull = useStore(s => s.pull)
  const chatFiles = useMemo((): GitFile[] => {
    const stats = changeStats(chat?.messages ?? [])
    return conversationChanges(chat?.messages ?? []).map(([path]) => ({ path, status: 'modified' as const, add: stats.get(path)?.add ?? 0, del: stats.get(path)?.del ?? 0 }))
  }, [chat?.messages])
  const tasks = useMemo(() => [...(chat?.messages ?? [])].reverse().find(m => m.tasks?.length)?.tasks ?? [], [chat?.messages])
  const git = info?.git.repo ? info.git as GitState : null
  return <aside className="environment" aria-label="Chat details">
    <div className="env-header drag"><button type="button" className="icon-btn sm" onClick={onClose} aria-label="Hide chat details"><Icon name="close" size={16} /></button></div>
    <Place workspace={workspace} home={home} info={info} busy={busy} title={chat?.title ?? ''} />
    {info && <ServersLine servers={info.servers} />}
    <Changes key={`${chatId} ${workspace}`} git={git} chatFiles={chatFiles} pull={pull} busy={busy} title={chat?.title ?? ''} uncertain={!info} />
    {tasks.length > 0 && <Tasks tasks={tasks} />}
    {!!info?.running.length && <Background chatId={chatId} running={info.running} reload={() => window.dispatchEvent(new Event('vesper:git-changed'))} />}
  </aside>
}
