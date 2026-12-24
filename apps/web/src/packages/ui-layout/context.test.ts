import { describe, expect, it } from 'vitest'
import type { ContextReport } from '../connection/api'
import { compactChoices, contextRows, contextSize, percent, tokenCount } from './context'

describe('context numbers', () => {
  it('formats thousands, millions, billions and larger values', () => {
    expect(tokenCount(999)).toBe('999')
    expect(tokenCount(1_200)).toBe('1.2K')
    expect(tokenCount(1_234_567)).toBe('1.23M')
    expect(tokenCount(2_500_000_000)).toBe('2.5B')
    expect(tokenCount(1_000_000_000_000)).toBe('1T')
    expect(tokenCount(999_999)).toBe('1M')
  })
  it('reports small and over-limit percentages without hiding overflow', () => {
    expect(percent(1, 1_000_000)).toBe('<0.1%')
    expect(percent(150, 100)).toBe('150%')
    expect(percent(0, 0)).toBe('0%')
  })
})

describe('what fills the context', () => {
  const report: ContextReport = {
    used: 43_300, window: 500_000, window_source: 'listed', exact: true, provider: 'p', model: 'm', history: 10_000, history_budget: 300_000,
    free: 290_000, reserved: 166_700, compact_at: 333_300, compact_auto: 333_300, limited: false,
    breakdown: { system: 3_300, instructions: 2_000, memory: 0, skills: 8_000, agents: 0, repo_map: 0, tools: 20_000, mcp_tools: 0, conversation: 6_000, tool_results: 4_000, summary: 0 },
  }
  const limited = { ...report, limited: true, compact_at: 100_000, free: 56_700, reserved: 400_000 }
  it('lists the parts from the biggest down, then what is left, and adds up to the window', () => {
    const { parts, rest } = contextRows(report)
    expect(parts.map(r => r.label)).toEqual(['Tools', 'Skills', 'Messages', 'Tool results', 'System prompt', 'Instructions'])
    expect(rest.map(r => r.label)).toEqual(['Auto-compact buffer', 'Free space'])
    expect([...parts, ...rest].reduce((n, r) => n + r.tokens, 0)).toBe(contextSize(report))
  })
  it('measures against the limit the user chose, which has no buffer', () => {
    const { parts, rest } = contextRows(limited)
    expect(contextSize(limited)).toBe(100_000)
    expect(rest.map(r => r.label)).toEqual(['Free space'])
    expect([...parts, ...rest].reduce((n, r) => n + r.tokens, 0)).toBe(100_000)
  })
  it('gives each part its share of the bar, also when the window is too small', () => {
    const width = (r: ContextReport): number => { const { parts, rest } = contextRows(r); return [...parts, ...rest].reduce((n, row) => n + row.share, 0) }
    expect(width(report)).toBeCloseTo(100)
    expect(width({ ...report, window: 20_000, free: 0, reserved: 0 })).toBeCloseTo(100)
    const none = Object.fromEntries(Object.keys(report.breakdown).map(k => [k, 0])) as ContextReport['breakdown']
    expect(contextRows({ ...report, window: 0, used: 0, free: 0, reserved: 0, breakdown: none })).toEqual({ parts: [], rest: [] })
  })
  it('offers only totals that leave room to work and stay under what the model takes', () => {
    expect(compactChoices(report, 0)).toEqual([50_000, 100_000, 200_000, 300_000])
    expect(compactChoices(report, 64_000)).toEqual([50_000, 64_000, 100_000, 200_000, 300_000])
    expect(compactChoices({ ...report, compact_auto: 24_000 }, 0)).toEqual([])
    expect(compactChoices({ ...report, used: 110_000 }, 0)).toEqual([200_000, 300_000])
  })
})
