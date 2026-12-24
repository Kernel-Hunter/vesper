import { afterEach, describe, expect, it, vi } from 'vitest'
import type { SavedSession, ServerState, StreamEvent } from '../connection/api'

/** A window, an engine that does nothing by itself, and the saved conversation other windows write to. */
const row = { id: 'abcdef123456', title: 'chat', cwd: '/p', updated_at: 1, source: 'desktop' } as SavedSession
const t = (n: number, q: string, a?: string) => [{ role: 'user', text: q, turn: `vesper-turn-${n}` }, ...(a ? [{ role: 'assistant', parts: [{ type: 'text', text: a }] }] : [])]
async function setup(desktop = true) {
  vi.stubGlobal('location', { hash: '', pathname: '/', search: '' })
  vi.stubGlobal('document', { hidden: true, addEventListener: vi.fn(), hasFocus: () => true })
  vi.stubGlobal('window', { addEventListener: vi.fn(), dispatchEvent: vi.fn(), ...(desktop ? { vesperDesktop: { pickFolder: vi.fn() } } : {}) })
  vi.stubGlobal('requestAnimationFrame', (fn: () => void) => setTimeout(fn, 0))
  vi.stubGlobal('cancelAnimationFrame', (id: ReturnType<typeof setTimeout>) => clearTimeout(id))
  const { api, ApiError } = await import('../connection/api')
  const store = await import('./store')
  const srv = { settings: { provider: 'fake', model: 'fake', workspace: '/p', agent_mode: 'ask', thinking: 'off' }, providers: [{ id: 'fake', needs_key: true, has_key: true }], home: '/h' } as unknown as ServerState
  const st = vi.spyOn(api, 'state').mockResolvedValue(srv)
  const db = { row: { ...row } as SavedSession, turns: [] as unknown[] }
  vi.spyOn(api, 'sessions').mockImplementation(async () => [db.row])
  const session = vi.spyOn(api, 'session').mockImplementation(async () => ({ ...db.row, turns: db.turns }) as never)
  const sidebar = vi.spyOn(api, 'sidebarSession').mockResolvedValue(undefined as never)
  const follows: { emit: (e: StreamEvent) => void; finish: () => void }[] = []
  vi.spyOn(api, 'follow').mockImplementation((_c, _s, emit) => new Promise<void>(r => { follows.push({ emit, finish: r }) }))
  const chats: { q: string; emit: (e: StreamEvent) => void; finish: () => void; fail: (e: unknown) => void }[] = []
  vi.spyOn(api, 'chat').mockImplementation((req, emit, signal) => new Promise<void>((r, j) => { chats.push({ q: req.question, emit, finish: r, fail: j }); signal.addEventListener('abort', () => j(new DOMException('x', 'AbortError'))) }))
  const steer = vi.spyOn(api, 'steerChat').mockResolvedValue(false as never)
  const texts = () => store.currentChat(store.getState())!.messages.map(m => m.text)
  const tick = () => new Promise(r => setTimeout(r, 20))
  return { api, ApiError, store, db, follows, chats, session, sidebar, steer, texts, tick, st, srv }
}
const running = (question: string, n: number): StreamEvent => ({ event: 'running', data: { question, attachments: [], turn: `vesper-turn-${n}`, plan: false } })
const live: StreamEvent = { event: 'live', data: {} }

describe('several windows, one conversation', () => {
  afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); vi.resetModules() })

  it('shows turns another window finished before this one looked', async () => {
    const { store, db, follows, texts, tick } = await setup()
    await store.refresh()
    db.turns = t(1, 'Q1', 'A1'); await store.loadHistory(); await store.openSession(row.id)
    db.turns = [...t(1, 'Q1', 'A1'), ...t(2, 'Q2', 'A2'), ...t(3, 'Q3')]; db.row = { ...row, updated_at: 3, working: true }
    await store.loadHistory(); await tick()
    follows[0]!.emit(running('Q3', 3)); follows[0]!.emit(live)
    expect(texts()).toEqual(['Q1', 'A1', 'Q2', 'A2', 'Q3', ''])
    follows[0]!.emit({ event: 'token', data: { text: 'A3' } })
    db.turns = [...t(1, 'Q1', 'A1'), ...t(2, 'Q2', 'A2'), ...t(3, 'Q3', 'A3')]; db.row = { ...row, updated_at: 4, working: false }
    follows[0]!.emit({ event: 'saved', data: { id: row.id, updated_at: 4 } }); follows[0]!.finish(); await tick()
    expect(texts()).toEqual(['Q1', 'A1', 'Q2', 'A2', 'Q3', 'A3'])
  })

  it('reads the conversation again when it joined a turn it did not know', async () => {
    const { store, db, follows, texts, tick } = await setup()
    await store.refresh()
    db.turns = t(1, 'Q1', 'old answer'); await store.loadHistory(); await store.openSession(row.id)
    db.row = { ...row, working: true } // Retry in another window: nothing of it is saved yet
    await store.loadHistory(); await tick()
    follows[0]!.emit(running('Q1', 2)); follows[0]!.emit(live)
    follows[0]!.emit({ event: 'token', data: { text: 'new answer' } })
    db.turns = t(2, 'Q1', 'new answer'); db.row = { ...row, updated_at: 4, working: false }
    follows[0]!.emit({ event: 'saved', data: { id: row.id, updated_at: 4 } }); follows[0]!.finish(); await tick()
    expect(texts()).toEqual(['Q1', 'new answer'])
  })

  it('keeps a refused queued message next to the draft', async () => {
    const { store, chats, tick, st, srv } = await setup()
    await store.refresh(); void store.send('one'); await tick()
    chats[0]!.emit({ event: 'session', data: { id: row.id, cwd: '/p' } })
    store.steerMessage('queued text'); store.setDraft('new draft')
    st.mockResolvedValue({ ...srv, providers: [{ id: 'fake', needs_key: true, has_key: false }] } as never); await store.refresh()
    chats[0]!.finish(); await tick()
    expect(store.currentDraft(store.getState())).toBe('queued text\nnew draft')
  })

  it('sends what was typed before it could join, when the answer ends', async () => {
    const { store, db, follows, chats, tick } = await setup()
    await store.refresh(); db.turns = t(1, 'Q1', 'A1'); db.row = { ...row, working: true }
    await store.loadHistory(); await store.openSession(row.id); await tick()
    store.steerMessage('typed in time')
    db.row = { ...row, updated_at: 2, working: false }; follows[0]!.finish(); await tick()
    expect(chats.map(c => c.q)).toEqual(['typed in time'])
    expect(store.currentQueue(store.getState())).toEqual([])
  })

  it('sends nothing by itself after Stop, also before the answer began', async () => {
    const { api, store, chats, tick } = await setup()
    vi.spyOn(api, 'stopChat').mockResolvedValue(false as never) // what the engine says while the model starts
    await store.refresh(); void store.send('one'); await tick()
    store.steerMessage('second'); store.stop(); await tick()
    expect(chats.map(c => c.q)).toEqual(['one'])
    expect(store.currentDraft(store.getState())).toBe('second')
  })

  it('shows the answer that counted when two windows answer one question', async () => {
    const { api, ApiError, store, chats, tick } = await setup()
    await store.refresh(); void store.send('one'); await tick()
    chats[0]!.emit({ event: 'tool_start', data: { id: 's', name: 'write_file', args: {} } })
    chats[0]!.emit({ event: 'approval', data: { id: 'q', kind: 'edit', tool: 'write_file', path: 'n' } as never })
    const c = store.currentChat(store.getState())!
    const late = vi.spyOn(api, 'approve').mockImplementation(async () => {
      chats[0]!.emit({ event: 'approval_done', data: { id: 'q', answer: 'yes' } }); throw new ApiError('That request is no longer waiting.', 404)
    })
    const shown = () => store.currentChat(store.getState())!.messages[1]!.tools.at(-1)!.approval!
    await store.respond(c.id, c.messages[1]!.id, 'q', 'no')
    expect(shown()).toMatchObject({ answer: 'yes', sending: false })
    chats[0]!.emit({ event: 'tool_start', data: { id: 's2', name: 'write_file', args: {} } })
    chats[0]!.emit({ event: 'approval', data: { id: 'q2', kind: 'edit', tool: 'write_file', path: 'n' } as never })
    late.mockRejectedValue(new Error('offline')) // it did not arrive: the question is still open
    await store.respond(c.id, c.messages[1]!.id, 'q2', 'yes')
    expect(shown().answer).toBeUndefined(); expect(shown().sending).toBe(false)
  })

  it('gives back a message the answer never took, and only marks a chat read', async () => {
    const { store, db, follows, tick, sidebar } = await setup()
    await store.refresh(); db.turns = t(1, 'Q1'); db.row = { ...row, working: true }
    await store.loadHistory(); await store.openSession(row.id); await tick()
    follows[0]!.emit(running('Q1', 1)); follows[0]!.emit(live)
    follows[0]!.emit({ event: 'unsteered', data: { texts: ['also do this'] } })
    db.row = { ...row, working: false, unread: 1 }
    follows[0]!.finish(); await tick()
    expect(store.currentDraft(store.getState())).toBe('also do this')
    expect(sidebar.mock.calls).toEqual([[row.id, { unread: false }]]) // the engine marks it unread, a window that shows it read
  })

  it('leaves that message to the window that sends it', async () => {
    const { store, db, follows, tick } = await setup()
    await store.refresh(); db.turns = t(1, 'Q1'); db.row = { ...row, working: true }
    await store.loadHistory(); await store.openSession(row.id); await tick()
    follows[0]!.emit(running('Q1', 1)); follows[0]!.emit(live)
    follows[0]!.emit({ event: 'unsteered', data: { texts: ['also do this'] } })
    follows[0]!.finish(); await tick() // still working: the other window sent it as the next message
    expect(store.currentDraft(store.getState())).toBe('')
  })
})
