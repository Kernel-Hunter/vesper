// @vitest-environment jsdom
import { act, createElement } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { api, type GitFile, type GitState } from '../connection/api'

const done: unknown[][] = []
let refuse = ''
let open = 'c1'
vi.mock('../store/store', () => ({
  gitAction: vi.fn(async (...a: unknown[]) => { done.push(a.filter(x => x !== undefined)); return a[0] !== refuse }),
  gitChat: () => open, toast: vi.fn(),
}))

const file = (path: string, more: Partial<GitFile> = {}): GitFile => ({ path, status: 'modified', add: 1, del: 0, committed: false, ...more })
const state = (files: GitFile[], more: Partial<GitState> = {}): GitState => ({
  repo: '/r', branch: 'main', head: '', upstream: true, ahead: 0, behind: 0, remote: true, web: 'https://github.com/me/app', default_branch: 'main', own: 0, subject: '',
  auto: false, blocked: null, worktree: null, changes: { files, count: files.length, add: 1, del: 0, uncommitted: files.filter(f => !f.committed).length, failed: false }, ...more })

let root: Root
const show = async (git: GitState, title = 'Fix the login'): Promise<void> => {
  const { Changes } = await import('./GitChanges')
  root = createRoot(document.body.appendChild(document.createElement('div')))
  await act(async () => { root.render(createElement(Changes, { folder: '/r', git, chatFiles: git.changes.files, pull: null, busy: false, title, uncertain: false })) })
}
const button = (text: string): HTMLButtonElement => [...document.querySelectorAll('button')].find(b => b.textContent === text) as HTMLButtonElement
const click = (text: string): Promise<void> => act(async () => { button(text).click() })
const field = (id: string): HTMLInputElement => document.getElementById(id) as HTMLInputElement
const type = (id: string, text: string): Promise<void> => act(async () => {
  const el = field(id)
  Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), 'value')!.set!.call(el, text)
  el.dispatchEvent(new Event('input', { bubbles: true }))
})

beforeEach(() => { vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true); done.length = 0; refuse = ''; open = 'c1' })
afterEach(async () => { await act(async () => { root.unmount() }); vi.restoreAllMocks(); document.body.innerHTML = '' })

it('commits everything unless files are taken out', async () => {
  await show(state([file('a.ts'), file('b.ts')]))
  await click('Commit…')
  expect(field('commit-message').value).toBe('Fix the login')
  await click('Commit 2 files')
  expect(done).toEqual([['commit', 'Fix the login', { folder: '/r', files: ['a.ts', 'b.ts'] }, 'c1']])
})

it('commits the chosen files on a new branch and pushes', async () => {
  await show(state([file('a.ts'), file('b.ts'), file('old.ts', { committed: true })]))
  await click('Commit…')
  expect(document.querySelectorAll('.rail-pick')).toHaveLength(2) // what is committed already cannot be chosen
  await act(async () => { (document.querySelector('[aria-label="Commit b.ts"]') as HTMLElement).click() })
  await click('New branch…')
  expect(field('commit-branch').value).toBe('fix-the-login')
  expect(button('Commit 1 file').disabled).toBe(false)
  await click('Commit and push')
  expect(done).toEqual([['branch', 'fix-the-login', { folder: '/r' }, 'c1'], ['commit', 'Fix the login', { folder: '/r', files: ['a.ts'] }, 'c1'], ['push', { folder: '/r' }, 'c1']])
})

it('does not commit on the old branch when the new one could not be made', async () => {
  refuse = 'branch'
  await show(state([file('a.ts')]))
  await click('Commit…')
  await click('New branch…')
  await click('Commit 1 file')
  expect(done).toEqual([['branch', 'fix-the-login', { folder: '/r' }, 'c1']])
  expect(field('commit-message').value).toBe('Fix the login') // the form is still there
})

it('has nothing to commit when every file is taken out', async () => {
  await show(state([file('a.ts')]))
  await click('Commit…')
  await act(async () => { (document.querySelector('.rail-pick') as HTMLElement).click() })
  expect(button('Commit 0 files').disabled).toBe(true)
})

it('opens a pull request with the words of the model', async () => {
  vi.spyOn(api, 'gitMessage').mockResolvedValue({ title: 'Trim names', body: 'Because.' })
  await show(state([], { branch: 'topic', own: 2, upstream: false }))
  await click('Pull request…')
  await click('Write it for me')
  expect(api.gitMessage).toHaveBeenCalledWith('/r', 'pull', undefined)
  await type('pull-title', 'Trim names early')
  await act(async () => { (document.querySelector('.rail-check input') as HTMLElement).click() })
  await click('Open pull request')
  expect(done).toEqual([['pull', 'Trim names early', { folder: '/r', body: 'Because.', draft: true }]])
})

it('writes nothing into a form that was closed meanwhile', async () => {
  let answer: (v: { title: string; body: string }) => void = () => {}
  vi.spyOn(api, 'gitMessage').mockReturnValue(new Promise(ok => { answer = ok }))
  await show(state([file('a.ts')]))
  await click('Commit…')
  await click('Write it for me')
  await act(async () => { root.render(null) })
  await act(async () => { answer({ title: 'late', body: '' }) })
  expect(done).toEqual([])
})

it('takes the title from the only commit', async () => {
  await show(state([], { branch: 'topic', own: 1, subject: 'Trim spaces' }))
  await click('Pull request…')
  expect(field('pull-title').value).toBe('Trim spaces')
})

it('stays with its chat when another one is opened between the steps', async () => {
  await show(state([file('a.ts')]))
  await click('Commit…')
  await click('New branch…')
  await act(async () => { button('Commit and push').click(); open = 'c2' })
  expect(done.map(a => a.at(-1))).toEqual(['c1', 'c1', 'c1'])
})

it('tries a refused commit again on the branch that is there by now', async () => {
  refuse = 'commit'
  await show(state([file('a.ts')]))
  await click('Commit…')
  await click('New branch…')
  await click('Commit 1 file')
  await click('Commit 1 file')
  expect(done.map(a => a[0])).toEqual(['branch', 'commit', 'commit'])
})

it('commits all when there are more files than it can list', async () => {
  const git = state([file('a.ts')])
  await show({ ...git, changes: { ...git.changes, count: 400, uncommitted: 400 } })
  await click('Commit…')
  await click('Commit 400 files')
  expect((done[0]![2] as { files?: string[] }).files).toBeUndefined()
})

it('leaves alone what the user typed while the model wrote', async () => {
  let answer: (v: { title: string; body: string }) => void = () => {}
  vi.spyOn(api, 'gitMessage').mockReturnValue(new Promise(ok => { answer = ok }))
  await show(state([file('a.ts')]))
  await click('Commit…')
  await click('Write it for me')
  await type('commit-message', 'My own words')
  await act(async () => { answer({ title: 'late', body: '' }) })
  expect(field('commit-message').value).toBe('My own words')
})

it('offers no new branch in a separate copy, which has its own', async () => {
  await show(state([file('a.ts')], { branch: 'vesper/job', worktree: { branch: 'vesper/job', base: 'main', main: '/m', lost: [0, 0] } }))
  await click('Commit…')
  expect(button('New branch…')).toBeUndefined()
})

it('names the files that are still in it, until the user writes something', async () => {
  await show(state([file('a.ts'), file('b.ts'), file('c.ts')]), 'New chat')
  const pick = (path: string): Promise<void> => act(async () => { (document.querySelector(`[aria-label="Commit ${path}"]`) as HTMLElement).click() })
  await click('Commit…')
  expect(field('commit-message').value).toBe('Update a.ts and 2 more')
  await pick('a.ts')
  expect(field('commit-message').value).toBe('Update b.ts and 1 more')
  await type('commit-message', 'Mine')
  await pick('b.ts')
  expect(field('commit-message').value).toBe('Mine')
})
