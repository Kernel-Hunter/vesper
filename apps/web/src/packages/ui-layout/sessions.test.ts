import { describe, expect, it } from 'vitest'
import { ago, dateGroup, DEFAULT_VIEW, groupRows, isCopy, readView, type Row } from './sessions'

const now = new Date(2026, 11, 23, 15, 0).getTime()
const h = 3_600_000
const row = (id: string, more: Partial<Row> = {}): Row => ({
  id, title: id, updated: now - h, cwd: '/work/app', project: more.cwd ?? '/work/app', source: 'desktop', saved: true, working: false, needsApproval: false,
  pinned: false, archived: false, unread: false, completed: false, section: '', position: 0, ...more,
})
const shape = (rows: Row[], view = DEFAULT_VIEW): [string, string[]][] => groupRows(rows, view, now).map(g => [g.label, g.rows.map(r => r.id)])

describe('the list of conversations', () => {
  it('puts pinned chats first, then the folder used last', () => {
    expect(shape([row('old', { cwd: '/work/aaa', updated: now - 50 * h }), row('new', { cwd: '/work/zzz' }), row('pin', { pinned: true, updated: 1 }), row('newer', { cwd: '/work/zzz', updated: now })]))
      .toEqual([['Pinned', ['pin']], ['zzz', ['newer', 'new']], ['aaa', ['old']]])
  })
  it('shows a section also without folders, after the pinned chats', () => {
    const rows = [row('a'), row('b', { section: 'Mine' }), row('c', { pinned: true }), row('d', { section: 'Also' })]
    expect(groupRows(rows, { ...DEFAULT_VIEW, group: 'none' }, now).map(g => g.label)).toEqual(['Pinned', 'Also', 'Mine', ''])
    expect(groupRows(rows, { ...DEFAULT_VIEW, group: 'date' }, now).map(g => g.label).slice(0, 3)).toEqual(['Pinned', 'Also', 'Mine'])
    expect(groupRows(rows, { ...DEFAULT_VIEW, group: 'status' }, now).map(g => g.label)).not.toContain('Mine')
  })

  it('keeps folders with the same name apart, and sections together', () => {
    const groups = groupRows([row('a', { cwd: '/x/app' }), row('b', { cwd: '/y/app' }), row('c', { cwd: '/x/app', section: 'Mine' }), row('d', { cwd: '/y/app', section: 'Mine' })], DEFAULT_VIEW, now)
    expect(groups.map(g => [g.label, g.folder, g.rows.length])).toEqual([['app', '/x/app', 1], ['app', '/y/app', 1], ['Mine', '', 2]])
  })
  it('lists a chat in a separate copy under its project', () => {
    expect(shape([row('a'), row('b', { cwd: '/home/.vesper/worktrees/app-1/fix', project: '/work/app' })])).toEqual([['app', ['a', 'b']]])
  })
  it('keeps an order made by hand, only where it was made', () => {
    const rows = [row('a', { position: 2 }), row('b', { position: 1, updated: 1 })]
    expect(shape(rows)[0]![1]).toEqual(['b', 'a'])
    expect(shape(rows, { ...DEFAULT_VIEW, group: 'none' })).toEqual([['', ['a', 'b']]])
  })
  it('groups by date and by status in a fixed order', () => {
    const rows = [row('week', { updated: now - 4 * 24 * h }), row('today'), row('yesterday', { updated: now - 20 * h }), row('old', { updated: 0, completed: true }), row('busy', { working: true, unread: true })]
    expect(shape(rows, { ...DEFAULT_VIEW, group: 'date' }).map(g => g[0])).toEqual(['Today', 'Yesterday', 'Previous 7 days', 'Older'])
    expect(shape(rows, { ...DEFAULT_VIEW, group: 'status' }).map(g => g[0])).toEqual(['Working', 'Idle', 'Completed'])
    expect(dateGroup(now - 29 * 24 * h, now)).toBe('Previous 30 days')
  })
  it('reads a saved view and survives a broken one', () => {
    expect(readView('{"group":"date","sort":"title","here":true,"archived":true}')).toEqual({ group: 'date', sort: 'title', here: true, archived: false })
    for (const bad of [null, '', 'null', '{"group":"x"}', '[]']) expect(readView(bad)).toEqual(DEFAULT_VIEW)
  })
  it('knows the separate copies Vesper makes', () => {
    expect(['/Users/a/.vesper/worktrees/app-1/fix', 'C:\\Users\\a\\.vesper\\worktrees\\app-1\\fix', '/work/app', '/work/worktrees/app'].map(isCopy)).toEqual([true, true, false, false])
  })
  it('says how long ago in a few characters', () => {
    expect([0, 5, 59, 60, 1439, 1440, 6 * 1440, 7 * 1440, 364 * 1440, 800 * 1440].map(m => ago(now - m * 60_000, now))).toEqual(['now', '5m', '59m', '1h', '23h', '1d', '6d', '1w', '52w', '2y'])
    expect(ago(now + 5000, now)).toBe('now')
  })
})
