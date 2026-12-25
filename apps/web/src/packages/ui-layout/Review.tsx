import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api, type ChangedFile, type Checkpoint } from '../connection/api'
import { currentBusy, currentChat, noteUndone, setDraft, toast, useStore } from '../store/store'
import { Icon } from '../ui-primitives/Icon'
import { diffBlocks, diffRows } from '../ui-conversation/diffStats'

const baseName = (path: string): string => path.split(/[\\/]/).pop() || path
const clock = (ms: number): string => (ms > 1e11 ? new Date(ms).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '')

/** The turns that changed files, newest first, each with a way back to before it. */
function Timeline({ chatId, sessionId, busy, onRestored }: {
  chatId: string; sessionId?: string; busy: boolean; onRestored: () => void
}) {
  const [items, setItems] = useState<Checkpoint[] | null>(null)
  const [error, setError] = useState('')
  const [confirm, setConfirm] = useState('')
  const load = useCallback((): void => {
    api.checkpoints(chatId, sessionId).then(list => { setItems(list); setError('') },
      e => { setItems([]); setError(e instanceof Error ? e.message : 'Could not load the checkpoints.') })
  }, [chatId, sessionId])
  useEffect(load, [busy, load]) // on opening, also during an answer, and again when it ends
  const restore = async (turn: string): Promise<void> => {
    setConfirm('')
    try {
      const { restored: paths, note, undone } = await api.restoreCheckpoint(chatId, turn, sessionId)
      window.dispatchEvent(new Event('vesper:git-changed'))
      noteUndone(chatId, undone)
      toast(`Put back ${paths.length} ${paths.length === 1 ? 'file' : 'files'}${note ? `. ${note}` : ''}`)
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Could not put the files back.', 'error')
    }
    load()
    onRestored()
  }
  if (items === null) return <div className="review-empty">Loading…</div>
  if (!items.length) return <div className="review-empty">{error || 'No checkpoints: nothing this conversation changed is left to put back.'}</div>
  return <ol className="timeline">
    {items.map((c, i) => {
      const later = new Set(items.slice(0, i + 1).flatMap(x => x.files.map(f => f.path))).size
      return <li key={c.turn} className="tl-item">
        <div className="tl-head">
          <span className="tl-time">{clock(c.time)}</span>
          <span className="tl-text" title={c.text}>{c.text.split('\n')[0] || 'An earlier message'}</span>
          {confirm === c.turn ? <span className="review-confirm">Put {later} {later === 1 ? 'file' : 'files'} back as before this message?
            <button type="button" onClick={() => void restore(c.turn)}>Yes</button>
            <button type="button" onClick={() => setConfirm('')}>No</button>
          </span> : <button type="button" className="review-revert" disabled={busy} onClick={() => setConfirm(c.turn)}
            title={busy ? 'Wait for Vesper to finish' : 'Put every file back as it was before this message; the conversation stays'}>
            <Icon name="undo" size={14} />Restore to before this
          </button>}
        </div>
        <ul className="tl-files">
          {c.files.map(f => <li key={f.path} title={f.path}>
            <span className={`review-status ${f.status}`}>{f.status === 'added' ? 'A' : f.status === 'deleted' ? 'D' : 'M'}</span>
            <span className="review-name">{baseName(f.path)}</span>
            <small><span className="stat-add">+{f.add}</span> <span className="stat-del">−{f.del}</span></small>
          </li>)}
        </ul>
      </li>
    })}
  </ol>
}

/** Git names a file from its repository, a chat by its full path. */
export const samePath = (a: string, b: string): boolean => {
  const [x, y] = [a, b].map(p => p.replaceAll('\\', '/')) as [string, string]
  return x === y || x.endsWith(`/${y}`) || y.endsWith(`/${x}`)
}

/** Where the pane opens: on what this chat changed, or on everything git has not in a commit yet. */
export interface ReviewAt { view?: 'chat' | 'git'; path?: string }

/** Changes to read, comment on and take back: the chat's own, compared with what each file held before the chat
 *  touched it, and every uncommitted one, whoever made it. */
export function Review({ at, onClose }: { at: ReviewAt; onClose: () => void }) {
  const chat = useStore(currentChat)
  const busy = useStore(currentBusy)
  const [files, setFiles] = useState<ChangedFile[] | null>(null)
  const [selected, setSelected] = useState(at.path ?? '')
  const [comment, setComment] = useState<{ row: number; text: string } | null>(null)
  const [confirm, setConfirm] = useState(false)
  const [error, setError] = useState('')
  const inGit = useStore(s => !!s.around?.git.repo)
  const inCopy = useStore(s => !!s.around?.git.repo && !!s.around.git.worktree)
  const [view, setView] = useState<'chat' | 'git' | 'timeline'>(at.view ?? 'chat')
  const turn = useRef(0)
  const chosen = useRef(!!at.view) // until a view is chosen, one with something to show wins
  const chatId = chat?.id
  const folder = useStore(s => currentChat(s)?.cwd ?? s.server?.settings.workspace ?? '')
  const sessionId = chat?.sessionId

  const load = useCallback((): void => {
    const mine = ++turn.current // the other view may answer later than this one
    const got = view === 'git' ? api.gitDiff(folder) : (chatId ? api.changes(chatId, sessionId) : Promise.resolve([])).then(list => ({ files: list, failed: false }))
    got.then(({ files: list, failed }) => {
      if (mine !== turn.current) return
      if (view === 'chat' && !list.length && inGit && !chosen.current) { chosen.current = true; setView('git'); return }
      chosen.current = true
      setFiles(list)
      setError(failed ? 'Git could not list the changes of this repository in time.' : '')
    },
      e => { if (mine === turn.current) { setFiles([]); setError(e instanceof Error ? e.message : 'Could not load the changes.') } })
  }, [chatId, sessionId, view, folder, inGit])

  useEffect(load, [busy, load]) // on opening, also during an answer, and again when it ends
  useEffect(() => {
    const onKey = (e: KeyboardEvent): void => { if (e.key === 'Escape') { e.stopPropagation(); onClose() } }
    window.addEventListener('keydown', onKey, true)
    return () => window.removeEventListener('keydown', onKey, true)
  }, [onClose])

  const file = files?.find(f => f.path === selected) ?? files?.find(f => !!selected && samePath(f.path, selected)) ?? (view === 'git' && selected ? undefined : files?.[0]) // never another file than the one asked for
  const rows = useMemo(() => (file ? diffRows(file.diff) : []), [file])
  const blocks = useMemo(() => (file ? diffBlocks(file.diff) : []), [file])
  const [reverting, setReverting] = useState(false)
  useEffect(() => { setComment(null); setConfirm(false) }, [file?.path])
  const show = (next: 'chat' | 'git' | 'timeline'): void => {
    if (next === view) return
    chosen.current = true
    if (next !== 'timeline') setFiles(null)
    setView(next)
  }
  const totals = (files ?? []).reduce((t, f) => ({ add: t.add + f.add, del: t.del + f.del }), { add: 0, del: 0 })

  const addComment = (): void => {
    if (!file || !comment?.text.trim()) return
    const row = rows[comment.row]
    const line = row?.now ?? row?.old
    const prefix = folder.replace(/[\\/]+$/, '') + '/'
    const shown = folder && file.path.startsWith(prefix) ? file.path.slice(prefix.length) : file.path
    const note = `In ${shown}${line ? ` at line ${line}` : ''}: ${comment.text.trim()}`
    setDraft(old => (old.trim() ? `${old.trimEnd()}\n${note}` : note))
    setComment(null)
    toast('Added to your message')
    window.dispatchEvent(new Event('vesper:focus-composer'))
  }

  const revert = async (block?: string): Promise<void> => {
    if (!file || !chatId || reverting) return
    setConfirm(false)
    setComment(null)
    setReverting(true)
    try {
      const { note, undone } = await api.revertFile(chatId, file.path, sessionId, block)
      noteUndone(chatId, undone)
      window.dispatchEvent(new Event('vesper:git-changed'))
      toast(`Reverted ${block === undefined ? '' : 'one block of '}${baseName(file.path)}${note ? `. ${note}` : ''}`)
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Could not revert the file.', 'error')
    }
    setReverting(false)
    load()
  }

  return (
    <div className="review-backdrop" onMouseDown={e => { if (e.target === e.currentTarget) onClose() }}>
      <section className="review" role="dialog" aria-modal="true" aria-label="Review changes">
        <div className="review-head">
          <strong>Review changes</strong>
          <span className="review-tabs" role="tablist">
            <button type="button" role="tab" aria-selected={view === 'chat'} onClick={() => show('chat')}>This chat</button>
            {inGit && <button type="button" role="tab" aria-selected={view === 'git'} onClick={() => show('git')}>{inCopy ? 'All changes' : 'Uncommitted'}</button>}
            <button type="button" role="tab" aria-selected={view === 'timeline'} onClick={() => show('timeline')}>Timeline</button>
          </span>
          {view !== 'timeline' && files && files.length > 0 && <span className="review-stat">
            {files.length} {files.length === 1 ? 'file' : 'files'} · <span className="stat-add">+{totals.add}</span> <span className="stat-del">−{totals.del}</span>
          </span>}
          <span className="review-spacer" />
          <button type="button" className="icon-btn sm" onClick={load} aria-label="Refresh" title="Refresh"><Icon name="retry" size={15} /></button>
          <button type="button" className="icon-btn sm" onClick={onClose} aria-label="Close review"><Icon name="close" size={15} /></button>
        </div>
        {view === 'timeline' ? (chatId ? <Timeline chatId={chatId} sessionId={sessionId} busy={busy} onRestored={load} />
          : <div className="review-empty">No checkpoints yet.</div>)
          : files === null ? <div className="review-empty">Loading…</div>
          : !files.length ? <div className="review-empty">{error || (view === 'git' ? (inCopy ? 'Nothing differs from the branch this copy started on.' : 'Everything is committed.') : 'No changes: every file is as it was before this conversation.')}</div>
          : <div className="review-body">
            <ul className="review-files">
              {files.map(f => <li key={f.path}>
                <button type="button" className={`review-file${f === file ? ' on' : ''}`} title={f.path} onClick={() => setSelected(f.path)}>
                  <span className={`review-status ${f.status}`}>{f.status === 'added' ? 'A' : f.status === 'deleted' ? 'D' : 'M'}</span>
                  <span className="review-name">{baseName(f.path)}</span>
                  <small><span className="stat-add">+{f.add}</span> <span className="stat-del">−{f.del}</span></small>
                </button>
              </li>)}
            </ul>
            {!file && <div className="review-empty">{baseName(selected)} has no change here any more.</div>}
            {file && <div className="review-diff">
              <div className="review-file-head">
                <code title={file.path}>{file.path}</code>
                {view === 'git' ? null : confirm ? <span className="review-confirm">Restore the file as it was before this chat?
                  <button type="button" onClick={() => void revert()}>Yes</button>
                  <button type="button" onClick={() => setConfirm(false)}>No</button>
                </span> : <button type="button" className="review-revert" disabled={busy} onClick={() => setConfirm(true)}
                  title={busy ? 'Wait for Vesper to finish' : 'Undo every change this chat made to the file'}>
                  <Icon name="undo" size={14} />Revert file
                </button>}
              </div>
              {file.binary ? <div className="review-empty">Binary file: no text diff.</div>
                : !rows.length ? <div className="review-empty">{file.status === 'deleted' ? 'Empty file deleted.' : 'No text changes.'}</div>
                : <div className="review-lines" role="group" aria-label={`Lines of ${baseName(file.path)}`}>
                  {rows.map((r, i) => { const block = r.kind === 'hunk' ? blocks[rows.slice(0, i).filter(x => x.kind === 'hunk').length] : ''; return <div key={i}>
                    <div className={`rl ${r.kind}`}>
                      <span className="rl-num">{r.old ?? ''}</span>
                      <span className="rl-num">{r.now ?? ''}</span>
                      <span className="rl-sign">{r.kind === 'add' ? '+' : r.kind === 'del' ? '−' : ''}</span>
                      <span className="rl-text">{r.text || ' '}</span>
                      {r.kind === 'hunk' && block && view === 'chat' && <button type="button" className="rl-revert" disabled={busy || reverting} onClick={() => void revert(block)}
                        aria-label={`Revert the block at line ${r.text.match(/\+(\d+)/)?.[1] ?? ''}`}
                        title={busy ? 'Wait for Vesper to finish' : 'Put these lines back as they were, and keep the other changes'}>
                        <Icon name="undo" size={12} />Revert block
                      </button>}
                      {r.kind !== 'hunk' && <button type="button" className="rl-add" aria-label="Comment on this line"
                        onClick={() => setComment({ row: i, text: '' })}>+</button>}
                    </div>
                    {comment?.row === i && <div className="rl-comment">
                      <textarea autoFocus rows={2} value={comment.text} placeholder="What should Vesper change here?"
                        onChange={e => setComment({ row: i, text: e.target.value })}
                        onKeyDown={e => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); addComment() } }} />
                      <div>
                        <button type="button" onClick={() => setComment(null)}>Cancel</button>
                        <button type="button" className="primary" disabled={!comment.text.trim()} onClick={addComment}>Add to message</button>
                      </div>
                    </div>}
                  </div> })}
                </div>}
            </div>}
          </div>}
      </section>
    </div>
  )
}
