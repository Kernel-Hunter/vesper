import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ContextReport, SavedSession, ServerState, StreamEvent } from '../connection/api'

describe('parallel conversations', () => {
  afterEach(() => { vi.unstubAllGlobals(); vi.resetModules() })

  it('keeps streams, folders, drafts, attachments and stop controls independent', async () => {
    vi.stubGlobal('location', { hash: '', pathname: '/', search: '' })
    vi.stubGlobal('document', { hidden: true, addEventListener: vi.fn() })
    vi.stubGlobal('window', { addEventListener: vi.fn() })
    vi.stubGlobal('requestAnimationFrame', (fn: () => void) => setTimeout(fn, 0))
    vi.stubGlobal('cancelAnimationFrame', (id: ReturnType<typeof setTimeout>) => clearTimeout(id))
    const { api } = await import('../connection/api')
    const store = await import('./store')
    vi.spyOn(api, 'state').mockResolvedValue({
      settings: { provider: 'fake', model: 'fake', workspace: '/first', agent_mode: 'ask', thinking: 'off' },
      providers: [{ id: 'fake', has_key: true }], home: '/home',
    } as ServerState)
    vi.spyOn(api, 'sessions').mockResolvedValue([
      { id: 'saved-first', title: 'first', cwd: '/first', updated_at: 1, source: 'desktop' },
      { id: 'saved-second', title: 'second', cwd: '/second', updated_at: 1, source: 'desktop' },
    ] as SavedSession[])
    const stop = vi.spyOn(api, 'stopChat').mockResolvedValue(true)
    const calls: { id: string; workspace?: string; event: (e: StreamEvent) => void; signal?: AbortSignal; finish: () => void }[] = []
    vi.spyOn(api, 'chat').mockImplementation((req, event, signal) => new Promise<void>(resolve => {
      calls.push({ id: req.chat_id, workspace: req.workspace, event, signal, finish: resolve })
    }))
    await store.refresh()

    const first = store.send('first question')
    const firstId = store.getState().currentId!
    store.setDraft('first draft')
    store.attachPath('/first/notes.txt')
    store.newChat()
    store.setDraft('second draft')
    store.attachPath('/second/notes.txt')
    const second = store.send('second question')
    const secondId = store.getState().currentId!
    expect(firstId).not.toBe(secondId)
    expect(store.getState().streamingIds).toEqual([firstId, secondId])
    expect(calls).toHaveLength(2)
    expect(calls[0]!.workspace).toBe('/first')

    calls[0]!.event({ event: 'session', data: { id: 'saved-first', cwd: '/first' } })
    calls[1]!.event({ event: 'session', data: { id: 'saved-second', cwd: '/second' } })
    calls[0]!.event({ event: 'cwd', data: { path: '/first/sub' } })
    expect(store.currentChat(store.getState())?.cwd).toBe('/second')
    store.selectChat(firstId)
    expect(store.currentChat(store.getState())?.cwd).toBe('/first/sub')
    expect(store.currentDraft(store.getState())).toBe('first draft')
    expect(store.currentAttachments(store.getState()).map(a => a.path)).toEqual(['/first/notes.txt'])
    store.stop()
    await Promise.resolve()
    expect(stop).toHaveBeenCalledWith(firstId)
    expect(calls[0]!.signal?.aborted).toBe(false)
    expect(calls[1]!.signal?.aborted).toBe(false)
    calls[0]!.finish()
    await first
    expect(store.getState().streamingIds).toEqual([secondId])
    store.selectChat(secondId)
    expect(store.currentDraft(store.getState())).toBe('') // sent attachments were cleared, the draft remains with the unsent composer
    calls[1]!.event({ event: 'token', data: { text: 'second answer' } })
    calls[1]!.finish()
    await second
    expect(store.currentChat(store.getState())?.messages.at(-1)?.text).toBe('second answer')
    expect(store.getState().streamingIds).toEqual([])
  })

  it('shows successful streamed file edits but not failed edits', async () => {
    vi.stubGlobal('location', { hash: '', pathname: '/', search: '' })
    vi.stubGlobal('document', { hidden: true, addEventListener: vi.fn() })
    vi.stubGlobal('window', { addEventListener: vi.fn() })
    vi.stubGlobal('requestAnimationFrame', (fn: () => void) => setTimeout(fn, 0))
    vi.stubGlobal('cancelAnimationFrame', (id: ReturnType<typeof setTimeout>) => clearTimeout(id))
    const { api } = await import('../connection/api')
    const store = await import('./store')
    const { conversationChanges } = await import('../ui-layout/changes')
    vi.spyOn(api, 'state').mockResolvedValue({
      settings: { provider: 'fake', model: 'fake', workspace: '/project', agent_mode: 'ask', thinking: 'off' },
      providers: [{ id: 'fake', has_key: true }], home: '/home',
    } as ServerState)
    vi.spyOn(api, 'sessions').mockResolvedValue([])
    vi.spyOn(api, 'chat').mockImplementation(async (_req, event) => {
      event({ event: 'tool_start', data: { id: 'edit-1', name: 'edit_file', args: { path: 'notes.txt' } } })
      event({ event: 'tool_end', data: { id: 'edit-1', name: 'edit_file', output: 'Edited notes.txt (1 change).', ok: true } })
      event({ event: 'tool_start', data: { id: 'edit-2', name: 'edit_file', args: { path: 'other.txt' } } })
      event({ event: 'tool_end', data: { id: 'edit-2', name: 'edit_file', output: 'Error: not found', ok: false } })
    })
    await store.refresh()
    await store.send('Edit notes')
    expect(conversationChanges(store.currentChat(store.getState())!.messages)).toEqual([['notes.txt', 'Edited']])
  })

  it('restores context and updates it after compaction without affecting another chat', async () => {
    vi.stubGlobal('location', { hash: '', pathname: '/', search: '' })
    vi.stubGlobal('document', { hidden: true, addEventListener: vi.fn() })
    vi.stubGlobal('window', { addEventListener: vi.fn() })
    const { api } = await import('../connection/api')
    const store = await import('./store')
    const first = { id: 'aaaa', title: 'first', cwd: '/first', updated_at: 1 } as SavedSession
    const second = { id: 'bbbb', title: 'second', cwd: '/second', updated_at: 1 } as SavedSession
    const report = (used: number): ContextReport => ({ used, window: 1_000_000, window_source: 'documented', provider: 'anthropic', model: 'claude-sonnet-5-5', history: used, history_budget: 600_000, compact_at: 700, compact_auto: 700, limited: false, exact: true, free: 0, reserved: 0, breakdown: { system: 0, memory: 0, skills: 0, agents: 0, repo_map: 0, mcp_tools: 0, instructions: 0, tools: 0, conversation: used, tool_results: 0, summary: 0 } })
    vi.spyOn(api, 'session').mockImplementation(async id => ({ ...(id === first.id ? first : second), turns: [], context_report: report(id === first.id ? 100 : 200) }))
    vi.spyOn(api, 'compact').mockResolvedValue({ compacted: true, before: 200, context: 50, context_report: report(50) })
    await store.openSession(first.id)
    await store.openSession(second.id)
    expect(store.currentChat(store.getState())?.contextReport?.used).toBe(200)
    await store.compactChat()
    expect(store.currentChat(store.getState())?.contextReport?.used).toBe(50)
    store.selectChat(first.id)
    expect(store.currentChat(store.getState())?.contextReport?.used).toBe(100)
  })

  it('shows a running answer again in a window that opens during it', async () => {
    vi.stubGlobal('location', { hash: '', pathname: '/', search: '' })
    vi.stubGlobal('document', { hidden: true, addEventListener: vi.fn() })
    vi.stubGlobal('window', { addEventListener: vi.fn(), dispatchEvent: vi.fn() })
    vi.stubGlobal('requestAnimationFrame', (fn: () => void) => setTimeout(fn, 0))
    vi.stubGlobal('cancelAnimationFrame', (id: ReturnType<typeof setTimeout>) => clearTimeout(id))
    const { api } = await import('../connection/api')
    const store = await import('./store')
    const row = { id: 'abcdef123456', title: 'chat', cwd: '/project', updated_at: 1, source: 'desktop' } as SavedSession
    let current = { ...row, working: true }
    vi.spyOn(api, 'sessions').mockImplementation(async () => [current])
    vi.spyOn(api, 'session').mockResolvedValue({ ...row, turns: [
      { role: 'user', text: 'first', turn: 'vesper-turn-1' }, { role: 'assistant', parts: [{ type: 'text', text: 'done one' }] },
      { role: 'user', text: 'second', turn: 'vesper-turn-2' }, { role: 'assistant', parts: [{ type: 'tool', id: 's0', name: 'write_file', args: {}, output: null, ok: null }] },
    ] } as Awaited<ReturnType<typeof api.session>>)
    const working = { ...await api.session(row.id), working: true }
    vi.mocked(api.session).mockResolvedValue(working)
    let emit: (e: StreamEvent) => void = () => undefined
    let finish: () => void = () => undefined
    const follow = vi.spyOn(api, 'follow').mockImplementation((_chat, _session, event) => new Promise<void>(resolve => { emit = event; finish = resolve }))
    await store.loadHistory()
    await store.openSession(row.id)
    await vi.waitFor(() => expect(follow).toHaveBeenCalledTimes(1))
    await store.loadHistory() // the next look at the list does not follow it twice
    expect(follow).toHaveBeenCalledTimes(1)
    const chat = () => store.currentChat(store.getState())!
    expect(chat().messages[3]!.tools[0]!.output).toBeUndefined() // still running: not drawn as a step that failed
    expect(store.currentBusy(store.getState())).toBe(true)

    emit({ event: 'running', data: { question: 'second', attachments: ['a.png'], turn: 'vesper-turn-2', plan: false } })
    emit({ event: 'notice', data: { text: 'an old notice' } })
    emit({ event: 'tool_start', data: { id: 's0', name: 'write_file', args: {} } })
    emit({ event: 'approval', data: { id: 'q1', kind: 'edit', tool: 'write_file', path: 'n.txt' } as never })
    emit({ event: 'live', data: {} })
    expect(chat().messages.map(m => [m.role, m.text])).toEqual([['user', 'first'], ['bot', 'done one'], ['user', 'second'], ['bot', '']])
    expect(chat().messages[2]!.attachments).toEqual(['a.png'])
    expect(chat().messages[3]!.tools[0]!.approval?.id).toBe('q1')
    expect(chat().messages[3]!.tools[0]!.output).toBeUndefined()
    expect(store.getState().toasts).toEqual([]) // what was said before is not said again
    emit({ event: 'approval_done', data: { id: 'q1', answer: 'yes' } }) // answered in another window
    expect(chat().messages[3]!.tools[0]!.approval?.answer).toBe('yes')
    emit({ event: 'token', data: { text: 'Written.' } })
    current = { ...row, working: false }
    finish()
    await vi.waitFor(() => expect(store.currentBusy(store.getState())).toBe(false))
    expect(chat().messages[3]!.text).toBe('Written.')
  })

  it('leaves a conversation alone when its answer ended before the window could follow it', async () => {
    vi.stubGlobal('location', { hash: '', pathname: '/', search: '' })
    vi.stubGlobal('document', { hidden: true, addEventListener: vi.fn() })
    vi.stubGlobal('window', { addEventListener: vi.fn() })
    const { api } = await import('../connection/api')
    const store = await import('./store')
    const row = { id: 'abcdef123456', title: 'chat', cwd: '/project', updated_at: 1, source: 'desktop' } as SavedSession
    vi.spyOn(api, 'sessions').mockResolvedValueOnce([{ ...row, working: true }]).mockResolvedValue([{ ...row, working: false, updated_at: 2 }])
    const step = (output: string | null) => ({ type: 'tool' as const, id: 's0', name: 'read_file', args: {}, output, ok: output ? true : null })
    const session = vi.spyOn(api, 'session').mockResolvedValue({ ...row, working: true, turns: [{ role: 'user', text: 'first' }, { role: 'assistant', parts: [step(null)] }] } as Awaited<ReturnType<typeof api.session>>)
    vi.spyOn(api, 'follow').mockImplementation(async () => {
      session.mockResolvedValue({ ...row, updated_at: 2, turns: [{ role: 'user', text: 'first' }, { role: 'assistant', parts: [step('read')] }] } as Awaited<ReturnType<typeof api.session>>)
    })
    await store.loadHistory()
    await store.openSession(row.id)
    await vi.waitFor(() => expect(store.currentChat(store.getState())?.messages[1]?.tools[0]?.output).toBe('read'))
    expect(store.currentBusy(store.getState())).toBe(false)
  })

  it('reflects another window’s work and reloads its finished conversation without losing the draft', async () => {
    vi.stubGlobal('location', { hash: '', pathname: '/', search: '' })
    vi.stubGlobal('document', { hidden: true, addEventListener: vi.fn() })
    vi.stubGlobal('window', { addEventListener: vi.fn() })
    const { api } = await import('../connection/api')
    const store = await import('./store')
    const row = { id: 'abcdef123456', title: 'chat', cwd: '/project', updated_at: 1, source: 'desktop' } as SavedSession
    let current = { ...row, working: false }
    vi.spyOn(api, 'sessions').mockImplementation(async () => [current])
    const session = vi.spyOn(api, 'session').mockResolvedValue({ ...row, turns: [{ role: 'user', text: 'first' }] })
    vi.spyOn(api, 'follow').mockRejectedValue(new Error('offline'))
    await store.loadHistory()
    await store.openSession(row.id)
    store.setDraft('keep this draft')
    current = { ...row, working: true }
    await store.loadHistory()
    expect(store.currentRemoteBusy(store.getState())).toBe(true)
    expect(store.currentBusy(store.getState())).toBe(true)
    current = { ...row, updated_at: 2, working: false }
    session.mockResolvedValue({ ...current, turns: [{ role: 'user', text: 'first' }, { role: 'assistant', parts: [{ type: 'text', text: 'new answer' }] }] })
    await store.loadHistory()
    await vi.waitFor(() => expect(store.currentChat(store.getState())?.messages.at(-1)?.text).toBe('new answer'))
    expect(store.currentRemoteBusy(store.getState())).toBe(false)
    expect(store.currentDraft(store.getState())).toBe('keep this draft')
  })

  it('keeps a connection free in a browser, so Allow and Stop still get through', async () => {
    vi.stubGlobal('location', { hash: '', pathname: '/', search: '' })
    vi.stubGlobal('document', { hidden: true, addEventListener: vi.fn() })
    vi.stubGlobal('window', { addEventListener: vi.fn(), dispatchEvent: vi.fn() })
    const { api } = await import('../connection/api')
    const store = await import('./store')
    vi.spyOn(api, 'state').mockResolvedValue({
      settings: { provider: 'fake', model: 'fake', workspace: '/first', agent_mode: 'ask', thinking: 'off' },
      providers: [{ id: 'fake', has_key: true }], home: '/home',
    } as ServerState)
    vi.spyOn(api, 'sessions').mockResolvedValue([])
    const chat = vi.spyOn(api, 'chat').mockImplementation(() => new Promise<void>(() => undefined))
    await store.refresh()
    const ask = (): void => { store.newChat(); void store.send('hi') }
    for (let i = 0; i < 6; i++) ask()
    expect(chat).toHaveBeenCalledTimes(5)
    expect(store.getState().toasts.at(-1)?.text).toMatch(/desktop app/)
    expect(store.currentDraft(store.getState())).toBe('hi') // refused: back in the message box, not lost
    vi.stubGlobal('window', { ...window, vesperDesktop: { pickFolder: vi.fn() } }) // the desktop app has no such limit
    ask()
    expect(chat).toHaveBeenCalledTimes(6)
  })

  it('names a chat that a git switch made before its first message', async () => {
    vi.stubGlobal('location', { hash: '', pathname: '/', search: '' })
    vi.stubGlobal('document', { hidden: true, addEventListener: vi.fn() })
    vi.stubGlobal('window', { addEventListener: vi.fn(), dispatchEvent: vi.fn() })
    vi.stubGlobal('requestAnimationFrame', (fn: () => void) => setTimeout(fn, 0))
    vi.stubGlobal('cancelAnimationFrame', (id: ReturnType<typeof setTimeout>) => clearTimeout(id))
    const { api } = await import('../connection/api')
    const store = await import('./store')
    vi.spyOn(api, 'state').mockResolvedValue({
      settings: { provider: 'fake', model: 'fake', workspace: '/first', agent_mode: 'ask', thinking: 'off' },
      providers: [{ id: 'fake', has_key: true }], home: '/home',
    } as ServerState)
    vi.spyOn(api, 'sessions').mockResolvedValue([])
    vi.spyOn(api, 'gitAction').mockResolvedValue({ message: 'on', cwd: '/copies/first' } as Awaited<ReturnType<typeof api.gitAction>>)
    vi.spyOn(api, 'chat').mockResolvedValue(undefined)
    await store.refresh()
    await store.gitAction('worktree')
    expect(store.currentChat(store.getState())).toMatchObject({ cwd: '/copies/first', project: '/first' })
    const title = (): string | undefined => store.currentChat(store.getState())?.title
    expect(title()).toBe('New chat')
    const id = store.gitChat()
    expect(id).toBe(store.currentChat(store.getState())!.id)
    store.newChat()
    await store.gitAction('commit', 'Mine', undefined, id) // the next step for that chat, with another one open
    expect(vi.mocked(api.gitAction).mock.calls.at(-1)).toMatchObject([id, undefined, 'commit', 'Mine', { folder: '/copies/first' }])
    expect(store.currentChat(store.getState())?.id).not.toBe(id)
    store.selectChat(id)
    await store.send('fix the bug')
    expect(store.getState().chats).toHaveLength(1)
    expect(title()).toBe('fix the bug')
    await store.send('and another')
    expect(title()).toBe('fix the bug')
  })
})
