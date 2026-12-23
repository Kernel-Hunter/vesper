import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { api, type CheckState, type GitFile, type GitState, type PullRequest, type Surroundings } from '../connection/api'
import {
  compactChat, currentBusy, currentChat, folderName, gitAction, isDesktop, openFolderIn, openSettings, pickFolder, setCheckCommand, setDraft, toast, useStore,
} from '../store/store'
import { Presence } from '../ui-primitives/Motion'
import { Icon, type IconName } from '../ui-primitives/Icon'
import { Menu, Switch } from '../ui-primitives/Menu'
import { formatCost } from '../ui-model-selection/catalog'
import { percent, tokenCount } from './context'
import { changeStats, conversationChanges } from './changes'
import { checkWords, deleteQuestion, newPullUrl, parentOf, since, splitPath, suggestMessage, syncWords } from './rail'

const SHOWN_FILES = 8
const review = (): void => { window.dispatchEvent(new Event('vesper:review')) }

function Card({ title, meta, children }: { title: string; meta?: ReactNode; children: ReactNode }) {
  return <section className="rail-card" aria-label={title}>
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
      <Icon name={icon} size={15} /><span className="rail-label">{label}</span><span className="rail-value">{value}</span>
      <Icon name="chevron" size={12} className={children && !open ? 'turned' : children ? '' : 'turned'} />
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

function EnvironmentCard({ workspace, home, info, busy: answering, title }: { workspace: string; home: string; info: Surroundings | null; busy: boolean; title: string }) {
  const [menu, setMenu] = useState<{ x: number; y: number } | null>(null)
  const closeMenu = useCallback(() => setMenu(null), [])
  const [doing, setDoing] = useState(false) // a copy or a merge takes a moment: no second click meanwhile
  const busy = answering || doing
  const act = (...args: Parameters<typeof gitAction>): void => { setDoing(true); void gitAction(...args).finally(() => setDoing(false)) }
  const mac = /Mac/.test(navigator.userAgent)
  const git = info?.git.repo ? info.git as GitState : null
  // Asked here and not in a system dialog: that takes the keyboard from the app the user is typing in, and Enter would delete.
  const [deleting, setDeleting] = useState('') // the branch of the copy the user is asked about
  const ready = info?.servers.filter(s => s.status === 'ready').length ?? 0
  const failed = info?.servers.filter(s => s.status === 'failed').length ?? 0
  const waiting = info?.servers.filter(s => s.status === 'needs approval').length ?? 0
  return <Card title="Environment">
    <button type="button" className="rail-row rail-folder" title={workspace} aria-haspopup="menu"
      onClick={e => { const r = e.currentTarget.getBoundingClientRect(); setMenu({ x: r.left, y: r.bottom + 4 }) }}>
      <Icon name="folder" size={15} />
      <span className="rail-label"><strong>{folderName(git?.worktree?.main || workspace) || 'Choose a folder'}</strong>
        <small>{info && !info.exists ? 'This folder does not exist any more' : git?.worktree ? 'Separate copy of the folder' : parentOf(workspace, home)}</small></span>
      <Icon name="chevron" size={12} />
    </button>
    {menu && <Menu label="Folder" x={menu.x} y={menu.y} onClose={closeMenu} sections={[{ items: [
      { label: 'Work in another folder…', onSelect: () => void pickFolder() },
      ...(isDesktop() ? [
        { label: mac ? 'Show in Finder' : 'Show in the file manager', onSelect: () => void openFolderIn(workspace, 'finder') },
        { label: 'Open in VS Code', onSelect: () => void openFolderIn(workspace, 'vscode') }] : []),
      { label: 'Copy path', onSelect: () => { void navigator.clipboard.writeText(workspace).then(() => toast('Path copied'), () => toast('Could not copy the path.', 'error')) } },
    ] }]} />}
    {git && <div className="rail-row still" title={git.repo ?? ''}>
      <Icon name="branch" size={15} /><span className="rail-label">{git.branch || `Detached at ${git.head}`}</span>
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
    <div className="rail-rule" />
    <Checks workspace={workspace} />
    {info && <Fact icon="doc" label="Instructions" value={info.instructions.length || 'None'}>
      {info.instructions.length ? <ul className="rail-list">{info.instructions.map(f => <li key={f.path} title={f.path}><span>{f.name}</span><small>{f.scope === 'you' ? 'every project' : 'this project'}</small></li>)}</ul>
        : <><p>An AGENTS.md tells Vesper how this project works.</p><div className="rail-actions">
          <button type="button" className="btn sm ghost" onClick={() => { setDraft('Look at this project and write an AGENTS.md that tells a coding agent how to work in it.'); window.dispatchEvent(new Event('vesper:focus-composer')) }}>Write one</button></div></>}
    </Fact>}
    {info && <Fact icon="star" label="Memory" value={info.notes.length || 'Empty'}>
      {info.notes.length ? <ul className="rail-list notes">{info.notes.map((n, i) => <li key={i}><span>{n.text}</span></li>)}</ul>
        : <p>Tell Vesper to remember something, and the note is kept here for later chats.</p>}
    </Fact>}
    {info && <Fact icon="plug" label="Tool servers" onClick={() => openSettings('tools')}
      value={!info.servers.length ? 'None' : failed ? <span className="tone-err">{failed} failed</span> : waiting ? <span className="tone-wait">{waiting} to approve</span> : `${ready} of ${info.servers.length} ready`} />}
  </Card>
}

function ChangesCard({ git, chatFiles, pull, busy, title, uncertain }: {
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
  return <Card title="Changes" meta={count > 0 && <Lines add={add} del={del} />}>
    {pull && state && <a className="rail-row rail-pull" href={pull.url} target="_blank" rel="noreferrer" title={pull.title}>
      <Icon name="branch" size={15} /><span className="rail-label">#{pull.number} {pull.title}</span><span className={`rail-value tone-${state.tone}`}>{state.text}</span></a>}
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
    </form> : (count > 0 || pushable || open) && <div className="rail-actions">
      {count > 0 && <button type="button" className="btn sm ghost" onClick={review}>Review</button>}
      {!!git?.changes.uncommitted && <button type="button" className="btn sm ghost" disabled={busy || !!git.blocked}
        onClick={() => setMessage(suggestMessage(files, title))}>Commit…</button>}
      {pushable && <button type="button" className="btn sm ghost" disabled={busy || working} title={`Send ${git.branch} to ${git.web || 'origin'}`} onClick={() => void act('push')}>{working ? 'Pushing…' : 'Push'}</button>}
      {open && <a className="btn sm ghost" href={open} target="_blank" rel="noreferrer">Open pull request</a>}
    </div>}
  </Card>
}

function TasksCard({ chatId, tasks, running, reload }: { chatId: string; tasks: { text: string; status: string }[]; running: Surroundings['running']; reload: () => void }) {
  if (!tasks.length && !running.length) return null
  const done = tasks.filter(t => t.status === 'done').length
  return <Card title="Tasks" meta={tasks.length > 0 && `${done} of ${tasks.length}`}>
    {tasks.length > 0 && <ul className="rail-tasks">{tasks.map((t, i) => <li key={i} className={t.status}>
      <span className="rail-mark" role="img" aria-label={t.status === 'done' ? 'Done' : t.status === 'active' ? 'In progress' : 'To do'}>{t.status === 'done' && <Icon name="check" size={11} />}</span><span>{t.text}</span></li>)}</ul>}
    {running.map(j => <div key={j.number} className="rail-row still" title={j.command}><Icon name="terminal" size={15} /><span className="rail-label"><code>{j.command}</code></span>
      <span className="rail-value">{since(j.seconds)}</span>
      <button type="button" className="rail-stop" onClick={() => { api.stopJob(chatId, j.number).then(reload, () => { toast('That command had already ended.'); reload() }) }}>Stop</button></div>)}
  </Card>
}

function ContextCard({ busy }: { busy: boolean }) {
  const chat = useStore(currentChat)
  const [details, setDetails] = useState(() => { try { return localStorage.getItem('vesper.contextDetails') === '1' } catch { return false } })
  const toggle = (): void => { setDetails(!details); try { localStorage.setItem('vesper.contextDetails', details ? '0' : '1') } catch { /* storage is optional */ } }
  const cost = useMemo(() => {
    const costs = (chat?.messages ?? []).map(m => m.usage?.cost).filter((c): c is number => typeof c === 'number')
    return costs.length ? costs.reduce((a, b) => a + b, 0) : null
  }, [chat?.messages])
  const report = chat?.contextReport
  const usage = chat?.lastUsage
  if (!report) return null
  const share = Math.min(100, report.used / Math.max(1, report.window) * 100)
  const parts = ([['Instructions', report.breakdown.instructions], ['Tools', report.breakdown.tools], ['Conversation', report.breakdown.conversation],
    ['Tool results', report.breakdown.tool_results], ['Summary', report.breakdown.summary]] as [string, number][]).filter(([, n]) => n > 0)
  return <Card title="Context" meta={percent(report.used, report.window)}>
    <button type="button" className="rail-context" aria-expanded={details} onClick={toggle} title="Estimated from the text; the provider may count a little differently">
      <span className={`context-meter${share > 85 ? ' full' : ''}`} role="progressbar" aria-label="Context used" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(share)}><span style={{ width: `${share}%` }} /></span>
      <span className="context-line"><span>~{tokenCount(report.used)} of {tokenCount(report.window)}{report.window_source === 'assumed' ? ' (assumed)' : ''}</span>
        {cost !== null && <span title="This chat at list prices">{formatCost(cost)}</span>}<Icon name="chevron" size={12} className={details ? '' : 'turned'} /></span>
    </button>
    <Presence fold open={details}>
      <dl className="context-list">{parts.map(([label, n]) => <div key={label}><dt>{label}</dt><dd>~{tokenCount(n)}</dd></div>)}
        <div><dt>Until older turns are summarized</dt><dd>~{tokenCount(Math.max(0, report.history_budget - report.history))}</dd></div></dl>
      {usage && <dl className="context-list ruled"><div><dt>Last answer, in</dt><dd>{usage.estimated ? '~' : ''}{tokenCount(usage.input)}</dd></div>
        {!!usage.cached && <div><dt>of it from the cache</dt><dd>{tokenCount(usage.cached)}</dd></div>}
        <div><dt>Last answer, out</dt><dd>{usage.estimated ? '~' : ''}{tokenCount(usage.output)}</dd></div></dl>}
      <div className="rail-actions"><button type="button" className="btn sm ghost" disabled={busy} onClick={() => void compactChat()}>Summarize older turns</button></div>
    </Presence>
  </Card>
}

/** What this chat works on and with: its folder, its changes, its tasks and how full its context is. */
export function Environment({ onClose }: { onClose: () => void }) {
  const chat = useStore(currentChat)
  const busy = useStore(currentBusy)
  const home = useStore(s => s.server?.home ?? '')
  const connected = useStore(s => s.connected)
  const workspace = useStore(s => currentChat(s)?.cwd ?? s.server?.settings.workspace ?? '') || home
  const chatId = chat?.id ?? ''
  const [info, setInfo] = useState<Surroundings | null>(null)
  const [pull, setPull] = useState<PullRequest | null>(null)
  const turn = useRef(0)
  const load = useCallback(async (): Promise<void> => {
    if (!workspace) return
    const mine = ++turn.current
    try { const got = await api.surroundings(workspace, chatId); if (mine === turn.current) setInfo(got) } catch { /* the engine is starting or away: keep what is known */ }
  }, [workspace, chatId])
  const place = useRef(workspace)
  place.current = workspace
  const loadPull = useCallback((): void => {
    const show = (p: PullRequest | null): void => { if (place.current === workspace) setPull(p) } // a slow answer may be about the folder before
    api.pullRequest(workspace).then(show, () => show(null))
  }, [workspace])
  useEffect(() => { setInfo(null); setPull(null) }, [workspace])
  useEffect(() => { setInfo(i => i && { ...i, running: [] }) }, [chatId]) // commands belong to their chat, and so do their numbers
  useEffect(() => {
    if (!connected) return
    void load()
    loadPull()
    // Commands and other programs change files too: look again while an answer runs, and when the window comes back.
    let timer: ReturnType<typeof setTimeout> | undefined
    let live = true
    const tick = (): void => { timer = setTimeout(() => { void (document.hidden ? Promise.resolve() : load()).then(() => { if (live) tick() }) }, busy ? 4000 : 20000) }
    tick()
    const back = (): void => { void load(); loadPull() }
    window.addEventListener('focus', back)
    window.addEventListener('vesper:git-changed', back)
    return () => { live = false; clearTimeout(timer); window.removeEventListener('focus', back); window.removeEventListener('vesper:git-changed', back) }
  }, [load, loadPull, busy, connected])
  const chatFiles = useMemo((): GitFile[] => {
    const stats = changeStats(chat?.messages ?? [])
    return conversationChanges(chat?.messages ?? []).map(([path]) => ({ path, status: 'modified' as const, add: stats.get(path)?.add ?? 0, del: stats.get(path)?.del ?? 0 }))
  }, [chat?.messages])
  const tasks = useMemo(() => [...(chat?.messages ?? [])].reverse().find(m => m.tasks?.length)?.tasks ?? [], [chat?.messages])
  const git = info?.git.repo ? info.git as GitState : null
  return <aside className="environment" aria-label="Chat details">
    <div className="env-header drag"><button type="button" className="icon-btn sm" onClick={onClose} aria-label="Hide chat details"><Icon name="close" size={15} /></button></div>
    <EnvironmentCard workspace={workspace} home={home} info={info} busy={busy} title={chat?.title ?? ''} />
    <ChangesCard key={`${chatId} ${workspace}`} git={git} chatFiles={chatFiles} pull={pull} busy={busy} title={chat?.title ?? ''} uncertain={!info} />
    <TasksCard chatId={chatId} tasks={tasks} running={info?.running ?? []} reload={() => void load()} />
    <ContextCard busy={busy} />
  </aside>
}
