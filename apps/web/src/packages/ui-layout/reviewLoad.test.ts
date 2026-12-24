// @vitest-environment jsdom
import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'

const chat = { id: 'c1', sessionId: 'abcdef123456', cwd: '/p', messages: [] }
vi.mock('../store/store', () => ({
  useStore: (pick: (s: unknown) => unknown) => pick({}),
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
  await act(async () => { root.render(createElement(Review, { onClose: () => {} })) })
  expect(document.body.textContent).toContain('calc.py')
  expect(document.body.textContent).not.toContain('Loading')
  await act(async () => { (document.querySelectorAll('[role=tab]')[1] as HTMLElement).click() })
  expect(checkpoints).toHaveBeenCalled()
  expect(document.body.textContent).not.toContain('Loading')
  await act(async () => { root.unmount() })
})
