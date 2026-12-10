import { describe, expect, it } from 'vitest'
import { ACTIVE_MS_NEEDED, MIN_ACTIVE_MS, SNOOZE_MS, SNOOZE_VISITS, StarTracker, type KeyValueStorage } from './starPrompt'

class Memory implements KeyValueStorage {
  private data = new Map<string, string>()
  getItem(k: string): string | null { return this.data.get(k) ?? null }
  setItem(k: string, v: string): void { this.data.set(k, v) }
}
const launch = (m: Memory): StarTracker => { const t = new StarTracker(m); t.recordVisit(); return t }

describe('StarTracker', () => {
  it('is not due on a first launch, nor after a little use', () => {
    const t = launch(new Memory())
    expect(t.due()).toBe(false)
    t.addActive(ACTIVE_MS_NEEDED - 30_000, true)
    expect(t.due()).toBe(false)
  })
  it('is due after about a minute of active use', () => {
    const t = launch(new Memory())
    t.addActive(ACTIVE_MS_NEEDED - 1000, true)
    expect(t.due()).toBe(false)
    t.addActive(1000, true)
    expect(t.due()).toBe(true)
  })
  it('ignores idle time', () => {
    const t = launch(new Memory())
    t.addActive(ACTIVE_MS_NEEDED * 3, false)
    expect(t.due()).toBe(false)
  })
  it('is due on the third launch, but only after a few seconds of use', () => {
    const m = new Memory()
    launch(m); launch(m)
    const third = launch(m)
    expect(third.due()).toBe(false)
    third.addActive(MIN_ACTIVE_MS, true)
    expect(third.due()).toBe(true)
  })
  it('keeps counting across launches', () => {
    const m = new Memory()
    launch(m).addActive(40_000, true)
    const b = launch(m)
    b.addActive(20_000, true)
    expect(b.due()).toBe(true)
  })
  it('never returns once finished', () => {
    const m = new Memory()
    const t = launch(m)
    t.addActive(ACTIVE_MS_NEEDED, true)
    t.finish()
    expect(t.due()).toBe(false)
    const later = launch(m)
    later.addActive(ACTIVE_MS_NEEDED * 3, true)
    expect(later.done).toBe(true)
    expect(later.due()).toBe(false)
  })
  describe('remind me later', () => {
    const now = 1_000_000
    const snoozed = (m: Memory): StarTracker => {
      const t = launch(m)
      t.addActive(ACTIVE_MS_NEEDED, true)
      t.snooze(now)
      return t
    }
    it('hides it, then it returns after three launches', () => {
      const m = new Memory()
      const t = snoozed(m)
      expect(t.snoozed && !t.done && !t.due(now)).toBe(true)
      for (let i = 1; i < SNOOZE_VISITS; i++) expect(launch(m).due(now)).toBe(false)
      expect(launch(m).due(now)).toBe(true)
    })
    it('also returns after three days', () => {
      const t = snoozed(new Memory())
      expect(t.due(now + SNOOZE_MS - 1)).toBe(false)
      expect(t.due(now + SNOOZE_MS)).toBe(true)
    })
    it('is put off only once: a second snooze ends it for good', () => {
      const m = new Memory()
      const t = snoozed(m)
      t.snooze(now + SNOOZE_MS)
      expect(t.done).toBe(true)
      expect(launch(m).due(now + 10 * SNOOZE_MS)).toBe(false)
    })
  })
  it('survives unreadable or blocked storage', () => {
    const bad: KeyValueStorage = { getItem: () => '{not json', setItem: () => { throw new Error('blocked') } }
    const t = new StarTracker(bad)
    expect(() => { t.recordVisit(); t.addActive(1000, true); t.finish() }).not.toThrow()
    expect(t.due()).toBe(false)
  })
})
