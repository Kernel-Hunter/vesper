import { useRef, useState } from 'react'
import { currentChat, folderName, pickFolder, refresh, renameSession, toggleSidebar, toggleTranscript, useStore } from '../store/store'
import { Icon } from '../ui-primitives/Icon'
import { SessionMenu, type Row } from './Sidebar'

/** The conversation's name. A click renames it. */
function Title({ id, title }: { id: string; title: string }) {
  const [draft, setDraft] = useState<string | null>(null)
  const left = useRef(false) // Escape and Enter also blur the field
  if (!title) return <div className="top-title" />
  if (draft === null || !id) return <h1 className="top-title">{id
    ? <button type="button" title="Rename" onClick={() => { left.current = false; setDraft(title) }}>{title}</button> : title}</h1>
  const finish = (save: boolean): void => {
    if (left.current) return
    left.current = true
    if (save && draft.trim() && draft !== title) void renameSession(id, draft)
    setDraft(null)
  }
  return <div className="top-title"><input className="input" autoFocus maxLength={80} aria-label="Conversation title" value={draft}
    onFocus={e => e.target.select()} onChange={e => setDraft(e.target.value)} onBlur={() => finish(true)}
    onKeyDown={e => { if (e.key === 'Enter' && !e.nativeEvent.isComposing) finish(true); else if (e.key === 'Escape') { e.stopPropagation(); finish(false) } }} /></div>
}

export function Topbar({ environment, onToggleEnvironment }: { environment: boolean; onToggleEnvironment: () => void }) {
  const chat = useStore(currentChat)
  const history = useStore(s => s.history)
  const streamingIds = useStore(s => s.streamingIds)
  const [menu, setMenu] = useState<{ x: number; y: number } | null>(null)
  const title = chat?.title ?? ''
  const workspace = useStore(s => currentChat(s)?.cwd ?? s.server?.settings.workspace ?? '')
  const home = useStore(s => s.server?.home ?? '')
  const connected = useStore(s => s.connected)
  const sidebar = useStore(s => s.sidebar)
  const transcript = useStore(s => s.transcript)
  const mac = /Mac/.test(navigator.userAgent)
  const where = workspace || home
  const saved = history.find(h => h.id === chat?.sessionId)
  const row: Row | null = chat?.sessionId ? {
    id: chat.sessionId, title: chat.title, updated: chat.updated, cwd: chat.cwd, project: saved?.project ?? chat.cwd, source: saved?.source ?? 'desktop',
    saved: true, working: !!saved?.working || streamingIds.includes(chat.id), needsApproval: false, pinned: !!saved?.pinned,
    archived: !!saved?.archived, unread: !!saved?.unread, completed: !!saved?.completed,
    section: saved?.section ?? '', position: saved?.position ?? 0,
  } : null
  return (
    <header className="topbar drag">
      <button type="button" className={`icon-btn sidebar-toggle${sidebar ? '' : ' closed'}`} onClick={toggleSidebar} aria-label={sidebar ? 'Hide sidebar' : 'Show sidebar'} aria-expanded={sidebar}>
        <Icon name="sidebar" size={18} />
      </button>
      <Title key={chat?.id ?? ''} id={chat?.sessionId ?? ''} title={title} />
      <div className="top-right">
        {!connected && (
          <button type="button" className="status err" onClick={() => void refresh()}><span className="pulse" />Engine offline · retry</button>
        )}
        {!environment && <button type="button" className={`status folder${workspace ? ' ok' : ''}`} onClick={() => void pickFolder()}
          title={`${where || 'Choose a working folder'}\nClick to work in another folder`}>
          <Icon name={workspace ? 'folder' : 'home'} size={14} />{workspace ? folderName(workspace) : 'Home folder'}
        </button>}
        <button type="button" className={`icon-btn sm top-icon${transcript ? ' on' : ''}`} onClick={toggleTranscript} aria-pressed={transcript}
          aria-label="Transcript view" title={`Transcript view: show thinking, commands, edits and output in full (${mac ? '⌘' : 'Ctrl+'}O)`}>
          <Icon name="list" size={17} />
        </button>
        <button type="button" className="icon-btn sm top-icon" onClick={() => window.dispatchEvent(new Event('vesper:review'))}
          aria-label="Review changes" title={`Review changes: every file this chat edited, line by line (${mac ? '⇧⌘' : 'Ctrl+Shift+'}D)`}>
          <Icon name="code" size={17} />
        </button>
        {row && <button type="button" className="icon-btn sm top-options" aria-label="Conversation options" aria-haspopup="menu" aria-expanded={!!menu}
          onClick={e => { if (menu) return setMenu(null); const r = e.currentTarget.getBoundingClientRect(); setMenu({ x: r.left - 190, y: r.bottom }) }}>•••</button>}
        <button type="button" className={`icon-btn sm env-toggle${environment ? ' on' : ''}`} onClick={onToggleEnvironment}
          aria-label={environment ? 'Hide chat details' : 'Show chat details'} aria-expanded={environment} title="Chat details: folder, changes, tasks, context">
          <Icon name="sidebar" size={17} />
        </button>
      </div>
      {menu && row && <SessionMenu key={row.id} row={row} x={menu.x} y={menu.y} sections={[]} siblings={[]} topbar onClose={() => setMenu(null)} />}
    </header>
  )
}
