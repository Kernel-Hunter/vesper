import { describe, expect, it } from 'vitest'
import { nextRun, slug, taskName, whenLabel, whenParts, whenText } from './when'

describe('schedule times', () => {
  it('reads and writes the same words the terminal uses', () => {
    for (const text of ['daily 09:00', 'weekdays 08:30', 'weekends 10:00', 'every 1h', 'mon,thu 10:00', 'every 30m'])
      expect(whenText(whenParts(text))).toBe(text)
    expect(whenParts('hourly').kind).toBe('hour')
    expect(whenParts('9:05')).toMatchObject({ kind: 'daily', time: '09:05' })
    expect(whenParts('mon,thu 10:00')).toMatchObject({ kind: 'custom', custom: 'mon,thu 10:00' })
  })
  it('says them in plain words', () => {
    expect(whenLabel('daily 09:00')).toBe('Every day at 09:00')
    expect(whenLabel('weekdays 08:30')).toBe('Weekdays at 08:30')
    expect(whenLabel('every 1h')).toBe('Every hour')
    expect(whenLabel('every 30m')).toBe('Every 30 minutes')
    expect(whenLabel('every 1 day')).toBe('Every day')
    expect(whenLabel('mon,thu 10:00')).toBe('Mon, Thu at 10:00')
  })
  it('tells when the next run is', () => {
    const now = new Date(2026, 11, 23, 15, 0).getTime()
    const at = (day: number, hour: number): number => new Date(2026, 11, day, hour, 5).getTime() / 1000
    expect(nextRun(at(23, 18), now)).toBe('Next today 18:05')
    expect(nextRun(at(24, 9), now)).toBe('Next tomorrow 09:05')
    expect(nextRun(at(28, 9), now)).toBe('Next Mon 09:05')
    expect(nextRun(now / 1000, now)).toBe('Starts within a minute')
  })
  it('makes a name the terminal takes too', () => {
    expect(slug('Morning stand-up!')).toBe('Morning-stand-up')
    expect(slug('  été 2026 ')).toBe('ete-2026')
    expect(slug('!!')).toBe('')
    expect(slug('a'.repeat(60))).toHaveLength(40)
    expect([taskName('تقرير', '09:00'), taskName('Report', '09:00'), taskName(' ', '09:00')]).toEqual(['task-0900', 'Report', ''])
  })
})
