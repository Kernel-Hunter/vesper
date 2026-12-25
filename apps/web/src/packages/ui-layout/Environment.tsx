import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { api, type CheckState, type GitFile, type GitState, type Surroundings } from '../connection/api'
import {
  currentBusy, currentChat, folderName, gitAction, openSettings, setCheckCommand, setDraft, toast, useStore,
} from '../store/store'
import { Presence } from '../ui-primitives/Motion'
import { Icon, type IconName } from '../ui-primitives/Icon'
import { Switch } from '../ui-primitives/Menu'
import { FolderMenu, useMenuAt } from './FolderMenu'
import { useWorkspace } from './useAround'
import { changeStats, conversationChanges } from './changes'
import { Changes, Section } from './GitChanges'
import { deleteQuestion, parentOf, since, syncWords } from './rail'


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
        <button type="button" className="btn sm ghost" disabled={busy} title={`Merge into ${git.worktree.base || 'main folder'}`} onClick={() => act('merge')}>Merge into {git.worktree.base || 'main folder'}</button>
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
export function Environment() {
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
    <Place workspace={workspace} home={home} info={info} busy={busy} title={chat?.title ?? ''} />
    {info && <ServersLine servers={info.servers} />}
    <Changes key={workspace} folder={workspace} git={git} chatFiles={chatFiles} pull={pull} busy={busy} title={chat?.title ?? ''} uncertain={!info} />
    {tasks.length > 0 && <Tasks tasks={tasks} />}
    {!!info?.running.length && <Background chatId={chatId} running={info.running} reload={() => window.dispatchEvent(new Event('vesper:git-changed'))} />}
  </aside>
}
