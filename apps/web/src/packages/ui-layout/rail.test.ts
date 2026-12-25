import { describe, expect, it } from 'vitest'
import type { GitState, PullRequest } from '../connection/api'
import { canOpenPull, checkWords, deleteQuestion, fromHome, newPullUrl, parentOf, since, splitPath, suggestBranch, suggestMessage, syncWords } from './rail'

const git = (more: Partial<GitState> = {}): GitState => ({
  repo: '/r', branch: 'feat/a b', head: '', upstream: true, ahead: 0, behind: 0, remote: true, web: 'https://github.com/me/app', default_branch: 'main', own: 1, subject: '',
  auto: false, blocked: null, changes: { files: [], count: 0, add: 0, del: 0, uncommitted: 0, failed: false }, worktree: null, ...more,
})
const pull = (checks: Partial<PullRequest['checks']>, state: PullRequest['state'] = 'open'): PullRequest =>
  ({ number: 1, title: 't', url: '', state, checks: { pass: 0, fail: 0, pending: 0, ...checks } })

describe('the cards beside a chat', () => {
  it('shows where a folder is with its slash in the right place', () => {
    expect(parentOf('/Users/ada/Desktop/app/', '/Users/ada')).toBe('~/Desktop')
    expect(parentOf('/Users/ada/app', '/Users/ada')).toBe('~')
    expect(parentOf('/Users/adam/app', '/Users/ada')).toBe('/Users/adam')
    expect(parentOf('/srv', '/Users/ada')).toBe('/')
    expect(parentOf('C:\\Users\\ada\\code\\app', 'C:\\Users\\ada')).toBe('~\\code')
    expect(parentOf('', '/Users/ada')).toBe('')
  })
  it('splits a path so the name stays whole', () => {
    expect(splitPath('src/a/b.ts')).toEqual(['b.ts', 'src/a'])
    expect(splitPath('b.ts')).toEqual(['b.ts', ''])
  })
  it('says what is left to push and pull', () => {
    expect([git(), git({ ahead: 2, behind: 1 }), git({ upstream: false }), git({ remote: false, upstream: false })].map(syncWords)).toEqual(['', '2 to push, 1 to pull', 'not pushed yet', ''])
  })
  it('names the worst news of a pull request first', () => {
    expect(checkWords(pull({ pass: 3, fail: 1, pending: 2 }))).toEqual({ text: '1 check failing', tone: 'err' })
    expect(checkWords(pull({ pass: 3, pending: 2 })).text).toBe('2 checks running')
    expect(checkWords(pull({ pass: 3 })).tone).toBe('ok')
    expect(checkWords(pull({ fail: 1 }, 'merged')).text).toBe('Merged')
    expect(checkWords(pull({}, 'draft')).text).toBe('Draft')
  })
  it('opens a pull request only for a pushed branch on GitHub', () => {
    expect(newPullUrl(git())).toBe('https://github.com/me/app/compare/feat/a%20b?expand=1')
    for (const no of [git({ branch: 'main' }), git({ upstream: false }), git({ web: 'https://gitlab.com/me/app' }), git({ branch: '' })]) expect(newPullUrl(no)).toBe('')
  })
  it('suggests a commit message and writes durations', () => {
    const file = (path: string) => ({ path, status: 'modified' as const, add: 1, del: 0 })
    expect(suggestMessage([file('a/x.ts')], 'New chat')).toBe('Update x.ts')
    expect(suggestMessage([file('x.ts'), file('y.ts')], '')).toBe('Update x.ts and 1 more')
    expect(suggestMessage([], 'Fix the login\nplease')).toBe('Fix the login')
    expect(suggestMessage([file('app/x.ts')], 'Fix the login', ['x.ts'])).toBe('Fix the login') // the chat's folder may be inside the repository
    expect(suggestMessage([file('x.ts')], 'Fix the login', ['/r/x.ts'])).toBe('Fix the login')
    expect(suggestMessage([file('max.ts')], 'Fix the login', ['x.ts'])).toBe('Update max.ts') // the chat did not change it
    expect(suggestMessage([file('x.ts')], 'hi', [])).toBe('Update x.ts')
    expect(suggestMessage([], 'a'.repeat(90))).toHaveLength(68)
    expect([5, 65, 3700].map(since)).toEqual(['5s', '1m', '1h 1m'])
  })
  it('says what deleting a copy loses', () => {
    expect(deleteQuestion({ branch: 'vesper/x', lost: [0, 0] })).toBe('Delete this copy and its branch vesper/x? This cannot be undone.')
    expect(deleteQuestion({ branch: 'vesper/x', lost: [1, 2] })).toBe('Delete this copy and its branch vesper/x, with 1 changed file and 2 unmerged commits? This cannot be undone.')
  })
  it('offers a pull request only for a branch with commits of its own', () => {
    expect([git(), git({ upstream: false }), git({ own: 0 }), git({ branch: 'main' }), git({ web: '' }), git({ branch: '' })].map(canOpenPull)).toEqual([true, true, false, false, false, false])
  })
  it('writes the home folder as ~', () => {
    expect(['/Users/ada/app', '/Users/ada', '/Users/adam/app', '/srv/app'].map(p => fromHome(p, '/Users/ada/'))).toEqual(['~/app', '~', '/Users/adam/app', '/srv/app'])
    expect(fromHome('C:\\Users\\ada\\app', 'C:\\Users\\ada')).toBe('~\\app')
    expect(fromHome('/srv/app', '')).toBe('/srv/app')
  })

  it('makes a branch name of a title', () => {
    expect(suggestBranch('Remove stale content, update text, and document add')).toBe('remove-stale-content-update-text-and') // whole words
    expect(['Fix the login (again)', 'New chat', 'Été à Paris', '日本', 'x'.repeat(60)].map(suggestBranch)).toEqual(['fix-the-login-again', '', 'ete-a-paris', '', 'x'.repeat(40)])
  })
})
