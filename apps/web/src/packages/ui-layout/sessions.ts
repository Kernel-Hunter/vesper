import { splitPath } from './rail'

const folderName = (path: string): string => splitPath(path.replace(/[\\/]+$/, ''))[0]

export interface Row {
  id: string
  title: string
  updated: number
  cwd: string
  project: string // its folder, or the main one when it works in a separate copy
  source: string
  saved: boolean
  working: boolean
  needsApproval: boolean
  pinned: boolean
  archived: boolean
  unread: boolean
  completed: boolean
  section: string
  position: number
}

export type GroupBy = 'folder' | 'date' | 'status' | 'none'
export type SortBy = 'recent' | 'title'
export interface View { group: GroupBy; sort: SortBy; here: boolean; archived: boolean }
export const DEFAULT_VIEW: View = { group: 'folder', sort: 'recent', here: false, archived: false }

export function readView(saved: string | null): View {
  try {
    const v = JSON.parse(saved ?? '') as Partial<View>
    return {
      group: (['folder', 'date', 'status', 'none'] as const).find(g => g === v.group) ?? DEFAULT_VIEW.group,
      sort: v.sort === 'title' ? 'title' : 'recent', here: v.here === true, archived: false, // the archive is a visit, not a setting
    }
  } catch { return DEFAULT_VIEW }
}

const DAY = 86_400_000

export function dateGroup(updated: number, now: number): string {
  const start = new Date(now)
  start.setHours(0, 0, 0, 0)
  const today = start.getTime()
  if (updated >= today) return 'Today'
  if (updated >= today - DAY) return 'Yesterday'
  if (updated >= today - 7 * DAY) return 'Previous 7 days'
  if (updated >= today - 30 * DAY) return 'Previous 30 days'
  return 'Older'
}

const statusGroup = (r: Row): string =>
  r.needsApproval ? 'Needs you' : r.working ? 'Working' : r.unread ? 'Unread' : r.completed ? 'Completed' : 'Idle'

const ORDER = ['Needs you', 'Working', 'Unread', 'Idle', 'Completed', 'Today', 'Yesterday', 'Previous 7 days', 'Previous 30 days', 'Older']

export interface Group { key: string; label: string; folder: string; rows: Row[] }

/** Pinned chats first, then the groups: by folder or section the most recently used one first.
 *  A section is the user's own: only grouping by status puts its chats elsewhere. */
export function groupRows(rows: Row[], view: View, now: number): Group[] {
  const groups = new Map<string, Group>()
  for (const row of rows) {
    const pinned = row.pinned && !view.archived
    const own = view.group !== 'status' && !!row.section
    const label = pinned ? 'Pinned' : own ? row.section : view.group === 'none' ? '' : view.group === 'date' ? dateGroup(row.updated, now)
      : view.group === 'status' ? statusGroup(row) : (row.project ? folderName(row.project) : 'Other')
    const byFolder = !pinned && view.group === 'folder' && !row.section
    // Two folders can share a name: each keeps its own group.
    const key = pinned ? '\u0000pinned' : byFolder ? `folder:${row.project}` : own ? `section:${label}` : `${view.group}:${label}`
    const group = groups.get(key) ?? { key, label, folder: byFolder ? row.project : '', rows: [] }
    group.rows.push(row)
    groups.set(key, group)
  }
  const order = (a: Row, b: Row): number => view.sort === 'title'
    ? a.title.localeCompare(b.title) || b.updated - a.updated
    : (view.group === 'folder' ? (a.position || 1_000_001) - (b.position || 1_000_001) : 0) || b.updated - a.updated
  const out = [...groups.values()]
  for (const g of out) g.rows.sort(order)
  const newest = new Map(out.map(g => [g.key, Math.max(...g.rows.map(r => r.updated))]))
  return out.sort((a, b) => Number(b.key === '\u0000pinned') - Number(a.key === '\u0000pinned')
    || (view.group === 'folder' ? (view.sort === 'title' ? a.label.localeCompare(b.label) : 0) || newest.get(b.key)! - newest.get(a.key)!
      : Number(b.key.startsWith('section:')) - Number(a.key.startsWith('section:')) || ORDER.indexOf(a.label) - ORDER.indexOf(b.label) || a.label.localeCompare(b.label)))
}

/** Whether a folder is a separate copy Vesper made: its chat stays in the group of the real project. */
export const isCopy = (path: string): boolean => /[\\/]\.vesper[\\/]worktrees[\\/]/.test(path)

/** How long ago, in as few characters as the row has room for: "now", "5m", "3h", "2d", "4w", "2y". */
export function ago(updated: number, now: number): string {
  const m = Math.floor((now - updated) / 60_000)
  if (m < 1) return 'now'
  if (m < 60) return `${m}m`
  if (m < 1440) return `${Math.floor(m / 60)}h`
  const d = Math.floor(m / 1440)
  return d < 7 ? `${d}d` : d < 365 ? `${Math.floor(d / 7)}w` : `${Math.floor(d / 365)}y`
}
