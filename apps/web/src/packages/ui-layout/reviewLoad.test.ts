// @vitest-environment jsdom
import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'

const chat = { id: 'c1', sessionId: 'abcdef123456', cwd: '/p', messages: [] }
vi.mock('../store/store', () => ({
  useStore: (pick: (s: unknown) => unknown) => pick({ around: { git: { repo: '/p' } } }),
  currentChat: () => chat, currentBusy: () => true, // Vesper is answering, or waits for Allow
  noteUndone: vi.fn(), setDraft: vi.fn(), toast: vi.fn(),
}))

afterEach(() => { vi.restoreAllMocks(); document.body.innerHTML = '' })

it('shows the changes and checkpoints of a chat that is still answering', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  const { api } = await import('../connection/api')
  const file = { path: '/p/calc.py', status: 'modified', add: 1, del: 1, binary: false, diff: '--- a/calc.py\n+++ b/calc.py\n@@ -1 +1 @@\n-a\n+b' }
  vi.spyOn(api, 'changes').mockResolvedValue([file] as never)
  const checkpoints = vi.spyOn(api, 'checkpoints').mockResolvedValue([] as never)
  const { Review } = await import('./Review')
  const root = createRoot(document.body.appendChild(document.createElement('div')))
  await act(async () => { root.render(createElement(Review, { at: {}, onClose: () => {} })) })
  expect(document.body.textContent).toContain('calc.py')
  expect(document.body.textContent).not.toContain('Loading')
  await act(async () => { (document.querySelectorAll('[role=tab]')[2] as HTMLElement).click() })
  expect(checkpoints).toHaveBeenCalled()
  expect(document.body.textContent).not.toContain('Loading')
  await act(async () => { root.unmount() })
})

it('opens on the file that was clicked, among every uncommitted change, without a way to revert there', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  const { api } = await import('../connection/api')
  const file = (path: string, line: string): object => ({ path, status: 'modified', add: 1, del: 1, binary: false, diff: `--- a/x\n+++ b/x\n@@ -1 +1 @@\n-a\n+${line}` })
  vi.spyOn(api, 'gitDiff').mockResolvedValue({ files: [file('a.py', 'first'), file('src/b.py', 'second')], failed: false } as never)
  const own = vi.spyOn(api, 'changes').mockResolvedValue([file('/p/src/b.py', 'mine')] as never)
  const { Review } = await import('./Review')
  const root = createRoot(document.body.appendChild(document.createElement('div')))
  await act(async () => { root.render(createElement(Review, { at: { view: 'git', path: 'src/b.py' }, onClose: () => {} })) })
  const lines = (): string => document.querySelector('.review-lines')!.textContent!
  expect(lines()).toContain('second')
  expect(document.body.textContent).not.toContain('Revert')
  expect(own).not.toHaveBeenCalled()
  await act(async () => { (document.querySelectorAll('[role=tab]')[0] as HTMLElement).click() })
  expect(lines()).toContain('mine') // the same file, as this chat changed it
  expect(document.body.textContent).toContain('Revert file')
  await act(async () => { root.unmount() })
})

it('shows what is not committed when the chat itself changed nothing', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  const { api } = await import('../connection/api')
  vi.spyOn(api, 'changes').mockResolvedValue([] as never)
  vi.spyOn(api, 'gitDiff').mockResolvedValue({ failed: false, files: [{ path: 'a.py', status: 'added', add: 1, del: 0, binary: false, diff: '--- /dev/null\n+++ b/a.py\n@@ -0,0 +1 @@\n+by hand' }] } as never)
  const { Review, samePath } = await import('./Review')
  const root = createRoot(document.body.appendChild(document.createElement('div')))
  await act(async () => { root.render(createElement(Review, { at: {}, onClose: () => {} })) })
  expect(document.body.textContent).toContain('by hand')
  await act(async () => { (document.querySelectorAll('[role=tab]')[0] as HTMLElement).click() })
  expect(document.body.textContent).toContain('No changes') // the user asked for it, so it stays
  await act(async () => { root.unmount() })
  expect([samePath('C:\\p\\src\\a.py', 'src/a.py'), samePath('/p/xa.py', 'a.py')]).toEqual([true, false])
})

it('never shows another file than the one asked for, and says when git failed', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  const { api } = await import('../connection/api')
  const diff = vi.spyOn(api, 'gitDiff').mockResolvedValue({ failed: false, files: [{ path: 'lib/index.ts', status: 'modified', add: 1, del: 0, binary: false, diff: '--- a\n+++ b\n@@ -1 +1 @@\n+other' }] } as never)
  const { Review } = await import('./Review')
  const root = createRoot(document.body.appendChild(document.createElement('div')))
  await act(async () => { root.render(createElement(Review, { at: { view: 'git', path: 'src/index.ts' }, onClose: () => {} })) })
  expect(document.body.textContent).not.toContain('other')
  expect(document.body.textContent).toContain('no change here any more')
  diff.mockResolvedValue({ failed: true, files: [] } as never)
  await act(async () => { (document.querySelector('[aria-label=Refresh]') as HTMLElement).click() })
  expect(document.body.textContent).toContain('could not list')
  await act(async () => { root.unmount() })
})
