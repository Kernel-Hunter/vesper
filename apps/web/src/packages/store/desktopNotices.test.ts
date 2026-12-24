import { afterEach, describe, expect, it, vi } from 'vitest'
import type { SavedSession, ServerState, StreamEvent } from '../connection/api'

/** What a window tells the desktop app about the chat it shows, and who sends the notifications. */
const row = { id: 'abcdef123456', title: 'chat', cwd: '/p', updated_at: 1, source: 'desktop' } as SavedSession
async function setup(desktop: boolean) {
  const sent: string[] = []
  class Notification { static permission = 'granted'; onclick?: () => void; close = vi.fn(); constructor(title: string) { sent.push(title); made.push(this) } }
  const made: Notification[] = []
  const bridge = { pickFolder: vi.fn(), showing: vi.fn(), onOpenSession: vi.fn() }
  vi.stubGlobal('location', { hash: '', pathname: '/', search: '' })
  vi.stubGlobal('document', { hidden: true, addEventListener: vi.fn(), hasFocus: () => false })
  vi.stubGlobal('window', { addEventListener: vi.fn(), dispatchEvent: vi.fn(), focus: vi.fn(), ...(desktop ? { vesperDesktop: bridge } : {}) })
  vi.stubGlobal('Notification', Notification)
  vi.stubGlobal('requestAnimationFrame', (fn: () => void) => setTimeout(fn, 0))
  vi.stubGlobal('cancelAnimationFrame', (id: ReturnType<typeof setTimeout>) => clearTimeout(id))
  const { api } = await import('../connection/api')
  const store = await import('./store')
  vi.spyOn(api, 'state').mockResolvedValue({ settings: { provider: 'fake', model: 'fake', workspace: '/p', agent_mode: 'ask', thinking: 'off' }, providers: [{ id: 'fake', needs_key: true, has_key: true }], home: '/h' } as unknown as ServerState)
  vi.spyOn(api, 'sessions').mockResolvedValue([row])
  vi.spyOn(api, 'session').mockResolvedValue({ ...row, turns: [] } as never)
  vi.spyOn(api, 'sidebarSession').mockResolvedValue(undefined as never)
  vi.spyOn(api, 'follow').mockResolvedValue(undefined)
  const chats: { emit: (e: StreamEvent) => void; finish: () => void }[] = []
  vi.spyOn(api, 'chat').mockImplementation((_req, emit) => new Promise<void>(finish => { chats.push({ emit, finish }) }))
  await store.refresh()
  return { store, bridge, sent, made, chats, tick: () => new Promise(r => setTimeout(r, 20)) }
}

describe('the desktop app sends the notifications', () => {
  afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); vi.resetModules() })

  it('hears which chat the window shows, once per change', async () => {
    const { store, bridge } = await setup(true)
    store.linkDesktop()
    expect(bridge.showing.mock.calls).toEqual([[null]])
    await store.openSession(row.id)
    store.setDraft('x')
    expect(bridge.showing.mock.calls).toEqual([[null], [row.id]])
    store.openSettings() // the chat is out of sight
    store.closeSettings()
    store.newChat()
    expect(bridge.showing.mock.calls).toEqual([[null], [row.id], [null], [row.id], [null]])
  })

  it('opens the chat of a clicked notification, also from the settings', async () => {
    const { store, bridge } = await setup(true)
    store.linkDesktop()
    store.openSettings()
    bridge.onOpenSession.mock.calls[0]![0](row.id)
    await vi.waitFor(() => expect(store.currentChat(store.getState())?.sessionId).toBe(row.id))
    expect(store.getState().settings.open).toBe(false)
    bridge.onOpenSession.mock.calls[0]![0]('../bad')
    expect(store.currentChat(store.getState())?.sessionId).toBe(row.id)
  })

  it('opens the chat a new window was made for, also with an unsent message in the box', async () => {
    const { store } = await setup(true)
    store.setDraft('half a thought')
    await store.openFirst(row.id)
    expect(store.currentChat(store.getState())?.sessionId).toBe(row.id)
    store.newChat()
    await store.openFirst('../bad')
    expect(store.getState().currentId).toBe(null)
  })

  it.each([[true, []], [false, ['Vesper is waiting for you', 'Vesper is done']]])('desktop %s: the page itself sends %j', async (desktop, expected) => {
    const { store, sent, made, chats, tick } = await setup(desktop)
    void store.send('hello'); await tick()
    const asked = store.getState().currentId
    chats[0]!.emit({ event: 'approval', data: { id: 'q', kind: 'run', tool: 'run_command', command: 'ls' } } as StreamEvent)
    chats[0]!.finish(); await tick()
    expect(sent).toEqual(expected)
    store.newChat()
    made[0]?.onclick?.()
    expect(store.getState().currentId).toBe(desktop ? null : asked) // a click opens the chat it is about
  })
})
