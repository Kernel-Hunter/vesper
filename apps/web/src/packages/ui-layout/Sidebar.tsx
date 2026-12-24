import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { api, type SavedSession } from '../connection/api'
import {
  currentChat, deleteSession, exportSession, folderName, forkSession, isDesktop, newChat, openFolderIn, openLabs, openSession, openSessionWindow, openSettings,
  openFolder, renameSession, selectChat, toggleTranscript, updateSidebar, useStore,
} from '../store/store'
import { Presence, useGlide } from '../ui-primitives/Motion'
import { Icon } from '../ui-primitives/Icon'
import { Menu } from '../ui-primitives/Menu'
import { Wordmark } from '../ui-primitives/Logo'
import { ago, DEFAULT_VIEW, groupRows, readView, type Row, type View } from './sessions'

export type { Row } from './sessions'

const GROUP_START = 6 // rows shown per group before "Show more"

function ChatRow({ row, active, menu, onMenu }: { row: Row; active: boolean; /** Its options are open. */ menu: boolean; onMenu: (row: Row | null, x: number, y: number) => void }) {
  const [editing, setEditing] = useState(false)
  const [title, setTitle] = useState(row.title)
  const done = (): void => { setEditing(false); if (title.trim() && title.trim() !== row.title) void renameSession(row.id, title) }
  if (editing) return (
    <form className="chat-row editing" onSubmit={e => { e.preventDefault(); done() }}>
      <input className="input" value={title} autoFocus maxLength={80} aria-label="Conversation title"
        onChange={e => setTitle(e.target.value)} onBlur={done}
        onKeyDown={e => { if (e.key === 'Escape') { e.stopPropagation(); setTitle(row.title); setEditing(false) } }} />
    </form>
  )
  const state = row.needsApproval ? 'Waiting for your answer' : row.working ? 'Working' : row.unread ? 'Unread' : row.completed ? 'Completed' : ''
  const kind = row.needsApproval ? 'asks' : row.working ? 'working' : row.unread ? 'unread' : row.completed ? 'completed' : ''
  return (
    <div data-glide={row.id} className={`chat-row${active ? ' active' : ''}${row.unread ? ' unread' : ''}`}
      onContextMenu={e => { if (row.saved) { e.preventDefault(); onMenu(row, e.clientX, e.clientY) } }}>
      <button type="button" className="chat-title" aria-current={active || undefined}
        title={[row.title, row.cwd, row.source !== 'desktop' && 'Started in the terminal'].filter(Boolean).join('\n')}
        onClick={() => { if (row.saved) void openSession(row.id); else selectChat(row.id) }}
        onDoubleClick={() => { if (row.saved) { setTitle(row.title); setEditing(true) } }}>
        <span className={`chat-state ${kind}`} role={state ? 'img' : undefined} aria-label={state || undefined}>{kind === 'completed' && <Icon name="check" size={12} />}</span>
        <span className="saved-title">{row.title || 'Untitled'}</span>
        <span className="chat-age">{row.source !== 'desktop' && <Icon name="terminal" size={12} />}{ago(row.updated, Date.now())}</span>
      </button>
      {row.saved && <div className="chat-tools">
        <button type="button" className="icon-btn sm" title={row.archived ? 'Unarchive' : 'Archive'} aria-label={`${row.archived ? 'Unarchive' : 'Archive'} ${row.title || 'conversation'}`}
          onClick={() => void updateSidebar(row.id, { archived: !row.archived })}><Icon name={row.archived ? 'undo' : 'archive'} size={14} /></button>
        <button type="button" className="icon-btn sm chat-menu-button" aria-label={`Options for ${row.title || 'conversation'}`}
          aria-haspopup="menu" aria-expanded={menu} onClick={e => { const r = e.currentTarget.getBoundingClientRect(); onMenu(menu ? null : row, r.right, r.bottom) }}><Icon name="more" size={15} /></button></div>}
    </div>
  )
}

export function SessionMenu({ row, x, y, sections, siblings, onClose, topbar = false }: {
  row: Row; x: number; y: number; sections: string[]; siblings: Row[]; onClose: () => void; topbar?: boolean
}) {
  const ref = useRef<HTMLDivElement>(null)
  const [moving, setMoving] = useState(false)
  const [opening, setOpening] = useState(false)
  const [exporting, setExporting] = useState(false)
  const transcript = useStore(s => s.transcript)
  const [section, setSection] = useState(row.section)
  const [renaming, setRenaming] = useState(false)
  const [title, setTitle] = useState(row.title)
  const [confirm, setConfirm] = useState(false)
  const close = useRef(onClose)
  close.current = onClose // a new function each time the list refreshes: running this again took the focus out of the name field
  useEffect(() => {
    ref.current?.querySelector('button')?.focus()
    const outside = (e: PointerEvent): void => {
      const t = e.target as Element
      if (!ref.current?.contains(t) && !t.closest?.('[aria-haspopup="menu"][aria-expanded="true"]')) close.current() // its own button closes it
    }
    const key = (e: KeyboardEvent): void => { if (e.key === 'Escape') { e.stopPropagation(); close.current() } }
    window.addEventListener('pointerdown', outside)
    window.addEventListener('keydown', key)
    return () => { window.removeEventListener('pointerdown', outside); window.removeEventListener('keydown', key) }
  }, [])
  const action = (fn: () => void): void => { fn(); onClose() }
  const index = siblings.findIndex(r => r.id === row.id)
  const move = (delta: number): void => {
    const rows = siblings.filter(r => r.saved)
    const i = rows.findIndex(r => r.id === row.id), j = i + delta
    if (i < 0 || j < 0 || j >= rows.length) return
    ;[rows[i], rows[j]] = [rows[j]!, rows[i]!]
    void Promise.all(rows.map((r, n) => updateSidebar(r.id, { position: n + 1 })))
  }
  const left = Math.max(8, Math.min(x, window.innerWidth - 225))
  const top = Math.max(8, Math.min(y, window.innerHeight - 405))
  return createPortal(<div ref={ref} className="session-menu" role="menu" aria-label="Conversation options" style={{ left, top }}>
    {opening ? <>
      <button role="menuitem" onClick={() => setOpening(false)}>‹ Back</button>
      <button role="menuitem" disabled={row.working} title={row.working ? 'Wait for the conversation to finish' : ''}
        onClick={() => action(() => { void openSessionWindow(row.id) })}>New window</button>
      <button role="menuitem" disabled={!row.cwd} onClick={() => action(() => { void openFolderIn(row.cwd, 'vscode') })}>VS Code</button>
      <button role="menuitem" disabled={!row.cwd} onClick={() => action(() => { void openFolderIn(row.cwd, 'finder') })}>{/Mac/.test(navigator.userAgent) ? 'Finder' : 'File manager'}</button>
    </> : exporting ? <>
      <button role="menuitem" onClick={() => setExporting(false)}>‹ Back</button>
      <button role="menuitem" onClick={() => action(() => { void exportSession(row.id, 'md') })}>Markdown</button>
      <button role="menuitem" onClick={() => action(() => { void exportSession(row.id, 'html') })}>Web page (HTML)</button>
    </> : renaming ? <form className="menu-form" onSubmit={e => { e.preventDefault(); if (title.trim()) action(() => { void renameSession(row.id, title) }) }}>
      <label>Rename<input className="input" autoFocus value={title} maxLength={80} onChange={e => setTitle(e.target.value)} /></label>
      <button type="submit">Save</button><button type="button" onClick={() => setRenaming(false)}>Cancel</button>
    </form> : moving ? <form className="menu-form" onSubmit={e => { e.preventDefault(); action(() => { void updateSidebar(row.id, { section: section.trim(), position: 0 }) }) }}>
      <label>Move to section<input className="input" autoFocus list="vesper-sections" value={section} maxLength={80}
        placeholder="Folder default" onChange={e => setSection(e.target.value)} /></label>
      <datalist id="vesper-sections">{sections.map(s => <option key={s} value={s} />)}</datalist>
      <button type="submit">Move</button><button type="button" onClick={() => setMoving(false)}>Cancel</button>
    </form> : confirm ? <div className="menu-form"><span>Delete this conversation permanently?</span>
      <button type="button" className="danger-on" onClick={() => action(() => { void deleteSession(row.id) })}>Delete permanently</button>
      <button type="button" onClick={() => setConfirm(false)}>Cancel</button></div> : <>
      {isDesktop() && <button role="menuitem" onClick={() => setOpening(true)}>Open in ›</button>}
      {!topbar && <>
        <button role="menuitem" onClick={() => action(() => { void updateSidebar(row.id, { pinned: !row.pinned, position: 0 }) })}>{row.pinned ? 'Unpin' : 'Pin'}</button>
        <button role="menuitem" onClick={() => action(() => { void updateSidebar(row.id, { unread: !row.unread }) })}>Mark as {row.unread ? 'read' : 'unread'}</button>
        <button role="menuitem" onClick={() => action(() => { void updateSidebar(row.id, { completed: !row.completed }) })}>Mark as {row.completed ? 'incomplete' : 'completed'}</button>
      </>}
      <button role="menuitem" onClick={() => setRenaming(true)}>Rename</button>
      <button role="menuitem" disabled={row.working} title={row.working ? 'Wait for this conversation to finish' : 'Fork the conversation history (same folder)'}
        onClick={() => action(() => { void forkSession(row.id) })}>Fork</button>
      <button role="menuitem" disabled={!row.saved} title={row.saved ? 'Save as a Markdown or HTML file' : 'Nothing saved yet'}
        onClick={() => setExporting(true)}>Export ›</button>
      {topbar ? <>
        <button role="menuitem" onClick={() => action(toggleTranscript)}>Transcript view {transcript ? '✓' : ''}</button>
        <button role="menuitem" onClick={() => action(() => openSettings('appearance'))}>Appearance</button>
      </> : <>
        {siblings.length > 1 && <><button role="menuitem" disabled={index <= 0} onClick={() => action(() => move(-1))}>Move up</button>
        <button role="menuitem" disabled={index < 0 || index >= siblings.length - 1} onClick={() => action(() => move(1))}>Move down</button></>}
        <button role="menuitem" onClick={() => setMoving(true)}>Move to section</button>
      </>}
      <button role="menuitem" onClick={() => action(() => { void updateSidebar(row.id, { archived: !row.archived }) })}>{row.archived ? 'Unarchive' : 'Archive'}</button>
      <button role="menuitem" className="danger-on" disabled={row.working} title={row.working ? 'Stop this conversation before deleting it' : ''} onClick={() => setConfirm(true)}>Delete</button>
    </>}
  </div>, document.body)
}

export function Sidebar() {
  const history = useStore(s => s.history)
  const loaded = useStore(s => s.historyLoaded)
  const open = useStore(currentChat)
  const chats = useStore(s => s.chats)
  const streamingIds = useStore(s => s.streamingIds)
  const workspace = useStore(s => currentChat(s)?.cwd ?? s.server?.settings.workspace ?? '')
  const project = history.find(h => h.cwd === workspace)?.project ?? workspace
  const serverFolder = useStore(s => s.server?.settings.workspace ?? '')
  const [query, setQuery] = useState('')
  const [search, setSearch] = useState<{ query: string; rows: SavedSession[]; error: boolean } | null>(null)
  useEffect(() => {
    const q = query.trim()
    if (!q) return
    let cancelled = false
    const timer = setTimeout(() => {
      void api.sessions(q).then(rows => { if (!cancelled) setSearch({ query: q, rows, error: false }) },
        () => { if (!cancelled) setSearch({ query: q, rows: [], error: true }) })
    }, 250)
    return () => { cancelled = true; clearTimeout(timer) }
  }, [query])
  const [view, setView] = useState<View>(() => { try { return readView(localStorage.getItem('vesper.sidebar.view')) } catch { return DEFAULT_VIEW } })
  const change = (next: Partial<View>): void => {
    const now = { ...view, ...next }
    setView(now)
    setMenu(null)
    try { localStorage.setItem('vesper.sidebar.view', JSON.stringify(now)) } catch { /* private mode */ }
  }
  const [filter, setFilter] = useState<{ x: number; y: number } | null>(null)
  const closeFilter = useCallback(() => setFilter(null), [])
  const [opened, setOpened] = useState<string[]>([]) // groups that show all their rows
  const [, tick] = useState(0)
  useEffect(() => { const t = setInterval(() => tick(n => n + 1), 60_000); return () => clearInterval(t) }, []) // ages
  const [collapsed, setCollapsed] = useState<string[]>(() => {
    try { const v: unknown = JSON.parse(localStorage.getItem('vesper.sidebar.collapsed') || '[]'); return Array.isArray(v) ? v.filter((x): x is string => typeof x === 'string') : [] } catch { return [] }
  })
  const [menu, setMenu] = useState<{ id: string; x: number; y: number } | null>(null)
  const groups = useMemo(() => {
    const openBySession = new Map(chats.filter(c => c.sessionId).map(c => [c.sessionId, c]))
    const openById = new Map(chats.map(c => [c.id, c]))
    const matches = query.trim() === search?.query ? search.rows : []
    const saved = new Map(history.map(h => [h.id, h]))
    for (const h of matches) saved.set(h.id, h)
    const matchedIds = new Set(matches.map(h => h.id))
    const rows: Row[] = [...saved.values()].map(h => {
      const chat = openBySession.get(h.id)
      return { id: h.id, title: chat?.title ?? h.title, updated: chat?.updated ?? h.updated_at * 1000,
        cwd: chat?.cwd ?? h.cwd, project: chat && chat.cwd !== h.cwd ? chat.project ?? chat.cwd : h.project ?? h.cwd, source: h.source, saved: true, working: !!h.working || (!!chat && streamingIds.includes(chat.id)),
        // The engine knows about answers this window does not follow.
        needsApproval: chat && streamingIds.includes(chat.id) ? chat.messages.some(m => m.tools.some(t => t.approval && !t.approval.answer)) : !!h.asks,
        pinned: !!h.pinned, archived: !!h.archived, unread: !!h.unread, completed: !!h.completed,
        section: h.section || '', position: h.position || 0 }
    })
    const listed = new Set(saved.keys())
    for (const c of chats) if (c.messages.length && !(c.sessionId && listed.has(c.sessionId))) {
      rows.unshift({ id: c.sessionId ?? c.id, title: c.title, updated: c.updated, cwd: c.cwd, project: c.project ?? c.cwd, source: 'desktop', saved: !!c.sessionId,
        working: streamingIds.includes(c.id), needsApproval: c.messages.some(m => m.tools.some(t => t.approval && !t.approval.answer)),
        pinned: false, archived: false, unread: false, completed: false, section: '', position: 0 })
    }
    const q = query.trim().toLowerCase()
    const list = rows.filter(r => r.archived === view.archived && (!view.here || r.project === project))
      .filter(r => { const c = openBySession.get(r.id) ?? openById.get(r.id)
        return !q || matchedIds.has(r.id) || `${r.title} ${r.cwd} ${c ? c.messages.map(m => m.text).join(' ') : ''}`.toLowerCase().includes(q) })
    return groupRows(list, view, Date.now())
  }, [history, chats, query, search, view, project, streamingIds])
  const activeId = open?.sessionId ?? open?.id
  const menuGroup = groups.find(g => g.rows.some(r => r.id === menu?.id))
  const menuRow = menuGroup?.rows.find(r => r.id === menu?.id)
  const toggle = (label: string): void => setCollapsed(old => {
    const next = old.includes(label) ? old.filter(x => x !== label) : [...old, label]
    try { localStorage.setItem('vesper.sidebar.collapsed', JSON.stringify(next)) } catch { /* private mode */ }
    return next
  })
  const changed = view.here || view.group !== DEFAULT_VIEW.group || view.sort !== DEFAULT_VIEW.sort
  const searching = !!query.trim()
  // Next and previous conversation, in the order the list shows.
  const visible = useRef<Row[]>([])
  visible.current = groups.flatMap(g => g.rows)
  useEffect(() => {
    const key = (e: KeyboardEvent): void => {
      if (!(e.metaKey || e.ctrlKey) || !e.shiftKey || (e.code !== 'BracketRight' && e.code !== 'BracketLeft')) return
      e.preventDefault()
      const rows = visible.current, at = rows.findIndex(r => r.id === activeId), step = e.code === 'BracketRight' ? 1 : -1
      const next = rows[at < 0 ? 0 : (at + step + rows.length) % rows.length]
      if (next) { if (next.saved) void openSession(next.id); else selectChat(next.id) }
    }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  }, [activeId])
  const list = useRef<HTMLElement>(null)
  useGlide(list, groups.map(g => `${g.key} ${opened.includes(g.key)} ${g.rows.map(r => r.id).join()}`).join('|'), !searching)
  const start = (): void => { newChat(); window.dispatchEvent(new Event('vesper:focus-composer')) }
  return <aside className="sidebar">
    <div className="side-top drag"><Wordmark /></div>
    <button type="button" className="new-chat" onClick={start}>
      <Icon name="plus" size={16} /> New chat <kbd>{/Mac/.test(navigator.userAgent) ? '⌘N' : 'Ctrl N'}</kbd></button>
    <label className="side-search"><Icon name="search" size={16} /><input value={query} maxLength={200} onChange={e => setQuery(e.target.value)} placeholder="Search" aria-label="Search conversations" onKeyDown={e => { if (e.key === 'Escape' && query) { e.stopPropagation(); setQuery('') } }} />
      {query ? <button type="button" className="icon-btn sm" aria-label="Clear the search" onClick={() => setQuery('')}><Icon name="close" size={12} /></button> : <kbd>{/Mac/.test(navigator.userAgent) ? '⌘K' : 'Ctrl K'}</kbd>}</label>
    <button type="button" className="side-link" onClick={openLabs}><Icon name="terminal" size={16} /> Labs</button>
    <button type="button" className="side-link" onClick={() => openSettings('appearance')}><Icon name="sliders" size={16} /> Customize</button>
    <div className="side-heading">
      {view.archived ? <button type="button" className="side-back" onClick={() => change({ archived: false })}><Icon name="chevron" size={13} />Archived</button>
        : <span>{view.here ? `Chats in ${folderName(project)}` : 'Chats'}</span>}
      <button type="button" className={`icon-btn sm${changed ? ' on' : ''}`} aria-label="Group and sort" title="Group and sort" aria-haspopup="menu" aria-expanded={!!filter}
        onClick={e => { if (filter) return closeFilter(); const r = e.currentTarget.getBoundingClientRect(); setFilter({ x: r.right - 205, y: r.bottom + 4 }) }}><Icon name="filter" size={15} /></button>
    </div>
    {filter && <Menu label="Group and sort" x={filter.x} y={filter.y} onClose={closeFilter} sections={[
      { heading: 'Group by', items: ([['folder', 'Folder'], ['date', 'Date'], ['status', 'Status'], ['none', 'Nothing']] as const).map(([id, label]) =>
        ({ label, checked: view.group === id, onSelect: () => change({ group: id }) })) },
      { heading: 'Sort by', items: ([['recent', 'Last used'], ['title', 'Name']] as const).map(([id, label]) => ({ label, checked: view.sort === id, onSelect: () => change({ sort: id }) })) },
      { heading: 'Show', items: [
        { label: 'All folders', checked: !view.here && !view.archived, onSelect: () => change({ here: false, archived: false }) },
        ...(workspace ? [{ label: `Only ${folderName(project)}`, checked: view.here && !view.archived, onSelect: () => change({ here: true, archived: false }) }] : []),
        { label: 'Archived', checked: view.archived, onSelect: () => change({ archived: true, here: false }) }] },
    ]} />}
    <nav ref={list} className="chat-list" aria-label={view.archived ? 'Archived conversations' : 'Conversations'}>
      {groups.map(g => {
        const closed = !searching && !!g.label && collapsed.includes(g.key)
        const cut = !searching && g.key !== '\u0000pinned' && view.group === 'folder' && !opened.includes(g.key) && g.rows.length > GROUP_START + 1
        const rows = cut ? g.rows.filter((r, i) => i < GROUP_START || r.id === activeId || r.working || r.needsApproval) : g.rows
        return <div key={g.key} className="chat-group">
          {g.label && <div className="group-label" data-glide={g.key}><button type="button" className="group-toggle" title={g.folder || undefined} aria-expanded={!closed} onClick={() => toggle(g.key)}>
            <span>{g.label}</span><Icon name="chevron" size={12} /></button>
            {g.folder && !view.archived && <button type="button" className="icon-btn sm group-new" title={`New chat in ${g.label}`} aria-label={`New chat in ${g.label}`}
              onClick={() => { if (g.folder === serverFolder) start(); else void openFolder(g.folder).then(ok => { if (ok) start() }) }}><Icon name="plus" size={13} /></button>}</div>}
          <Presence fold open={!closed}>
          {rows.map(r => <ChatRow key={r.id} row={r} active={r.id === activeId} menu={menu?.id === r.id} onMenu={(row, x, y) => setMenu(row && { id: row.id, x, y })} />)}
          {cut && <button type="button" className="chat-more" onClick={() => setOpened([...opened, g.key])}>Show {g.rows.length - rows.length} more</button>}
          </Presence>
        </div>
      })}
      {loaded && !groups.length && <p className="side-empty">{searching && search?.query !== query.trim() ? 'Searching…' : searching && search?.error ? 'The search did not work. Try again.' : searching ? 'No chat matches.' : view.archived ? 'Nothing is archived.' : view.here ? 'No chats in this folder yet.' : 'Chats from the app and the terminal show up here.'}</p>}
    </nav>
    <div className="side-bottom">
      <button type="button" className="side-link" onClick={() => openSettings('models')}><Icon name="gear" size={16} /> Settings</button>
    </div>
    {menu && menuRow && menuGroup && <SessionMenu key={menu.id} row={menuRow} x={menu.x} y={menu.y}
      sections={[...new Set(history.map(h => h.section || (h.cwd ? folderName(h.cwd) : 'Other')))].sort()}
      siblings={view.group === 'folder' && view.sort === 'recent' ? menuGroup.rows : []} onClose={() => setMenu(null)} />}
  </aside>
}
