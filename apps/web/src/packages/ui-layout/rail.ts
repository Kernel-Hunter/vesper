import type { GitFile, GitState, PullRequest } from '../connection/api'

/** "~/app" for "/Users/ada/app". */
export function fromHome(path: string, home: string): string {
  const base = home.replace(/[\\/]+$/, '')
  return base && (path === base || path.startsWith(`${base}/`) || path.startsWith(`${base}\\`)) ? `~${path.slice(base.length)}` : path
}

/** Where a folder is, without its own name: "~/Desktop" for "/Users/ada/Desktop/app". */
export function parentOf(path: string, home: string): string {
  const clean = path.replace(/[\\/]+$/, '')
  const cut = Math.max(clean.lastIndexOf('/'), clean.lastIndexOf('\\'))
  const parent = cut > 0 ? clean.slice(0, cut) : cut === 0 ? '/' : ''
  return fromHome(parent, home)
}

/** "src/app/main.ts" as name and folder, so the name is never what gets cut off. */
export function splitPath(path: string): [name: string, folder: string] {
  const cut = Math.max(path.lastIndexOf('/'), path.lastIndexOf('\\'))
  return [path.slice(cut + 1), cut > 0 ? path.slice(0, cut) : '']
}

/** What a branch still has to exchange with its remote. */
export function syncWords(git: GitState): string {
  if (!git.remote) return ''
  if (!git.upstream) return 'not pushed yet'
  return [git.ahead && `${git.ahead} to push`, git.behind && `${git.behind} to pull`].filter(Boolean).join(', ')
}

export function checkWords(pull: PullRequest): { text: string; tone: 'ok' | 'err' | 'wait' | '' } {
  const { pass, fail, pending } = pull.checks
  if (pull.state === 'merged' || pull.state === 'closed') return { text: pull.state === 'merged' ? 'Merged' : 'Closed', tone: '' }
  if (fail) return { text: `${fail} check${fail === 1 ? '' : 's'} failing`, tone: 'err' }
  if (pending) return { text: `${pending} check${pending === 1 ? '' : 's'} running`, tone: 'wait' }
  if (pass) return { text: 'Checks passed', tone: 'ok' }
  return { text: pull.state === 'draft' ? 'Draft' : 'Open', tone: '' }
}

/** Whether this branch has something for a pull request. Opening it pushes the branch first. */
export const canOpenPull = (git: GitState): boolean =>
  /^https:\/\/github\.com\//.test(git.web) && !!git.branch && git.branch !== git.default_branch && git.own > 0

/** GitHub's page that opens a pull request for this branch; "" when there is nothing to open. */
export function newPullUrl(git: GitState): string {
  if (!canOpenPull(git) || !git.upstream) return ''
  return `${git.web}/compare/${git.branch.split('/').map(encodeURIComponent).join('/')}?expand=1`
}

/** A first commit message for the user to edit: what the chat is about if it changed one of the files, else their names. */
export function suggestMessage(files: GitFile[], title: string, byChat: string[] = []): string {
  const mine = (path: string): boolean => byChat.some(b => { const c = b.replaceAll('\\', '/'); return c === path || c.endsWith(`/${path}`) || path.endsWith(`/${c}`) })
  const said = files.length && !files.some(f => mine(f.path)) ? '' : title.trim().split('\n')[0] ?? ''
  if (said && said !== 'New chat') return said.length > 68 ? `${said.slice(0, 67).trimEnd()}…` : said
  const names = files.map(f => splitPath(f.path)[0])
  return names.length === 1 ? `Update ${names[0]}` : names.length ? `Update ${names[0]} and ${names.length - 1} more` : ''
}

/** A branch name from what a chat is about: "Fix the login (again)" is "fix-the-login-again". */
export function suggestBranch(title: string): string {
  const said = title.trim() === 'New chat' ? '' : title
  const slug = said.normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '')
  if (slug.length <= 40) return slug
  const end = slug.lastIndexOf('-', 40) // no half words
  return slug.slice(0, end > 0 ? end : 40)
}

/** What deleting a separate copy takes with it. `lost`: changed files and commits that are nowhere else. */
export function deleteQuestion({ branch, lost: [files, commits] }: { branch: string; lost: [number, number] }): string {
  const lost = [files && `${files} changed file${files === 1 ? '' : 's'}`, commits && `${commits} unmerged commit${commits === 1 ? '' : 's'}`].filter(Boolean)
  return `Delete this copy and its branch ${branch}${lost.length ? `, with ${lost.join(' and ')}` : ''}? This cannot be undone.`
}

export function since(seconds: number): string {
  return seconds < 60 ? `${Math.max(0, Math.floor(seconds))}s` : seconds < 3600 ? `${Math.floor(seconds / 60)}m` : `${Math.floor(seconds / 3600)}h ${Math.floor(seconds % 3600 / 60)}m`
}
