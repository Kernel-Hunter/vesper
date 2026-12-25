// @vitest-environment jsdom
import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { expect, it, vi } from 'vitest'
import type { ServerState, Surroundings } from '../connection/api'

it('keeps the commit form of the start screen when git refuses', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  const { api } = await import('../connection/api')
  const store = await import('../store/store')
  const file = (path: string, secret = false): object => ({ path, status: 'added', add: 1, del: 0, committed: false, secret })
  vi.spyOn(api, 'state').mockResolvedValue({ settings: { provider: 'fake', model: 'fake', workspace: '/p', agent_mode: 'ask', thinking: 'off' }, providers: [{ id: 'fake', has_key: true }], home: '/home' } as ServerState)
  vi.spyOn(api, 'sessions').mockResolvedValue([])
  vi.spyOn(api, 'check').mockResolvedValue({ folder: '/p', command: '', suggestion: '' })
  const act_ = vi.spyOn(api, 'gitAction').mockRejectedValue(new Error('No.'))
  await store.refresh()
  store.noteAround({ folder: '/p', exists: true, instructions: [], notes: [], servers: [], running: [], git: {
    repo: '/p', branch: 'main', head: '', upstream: false, ahead: 0, behind: 0, remote: false, web: '', default_branch: '', own: 0, subject: '', auto: false, blocked: null, worktree: null,
    changes: { files: [file('.env', true), file('a.txt')], count: 2, add: 2, del: 0, uncommitted: 2, failed: false } } } as unknown as Surroundings)
  const { Environment } = await import('./Environment')
  const root = createRoot(document.body.appendChild(document.createElement('div')))
  await act(async () => { root.render(createElement(Environment)) })
  const button = (text: string): HTMLButtonElement => [...document.querySelectorAll('button')].find(b => b.textContent === text) as HTMLButtonElement
  await act(async () => { button('Commit…').click() })
  await act(async () => { button('Commit 1 file').click() }) // the file with secrets starts out of it
  expect(act_.mock.calls[0]).toMatchObject([expect.any(String), undefined, 'commit', 'Update a.txt', { folder: '/p', files: ['a.txt'] }])
  expect(store.getState().chats).toHaveLength(1) // made for the action
  expect(button('Commit 1 file')).toBeDefined()
  await act(async () => { root.unmount() })
})
