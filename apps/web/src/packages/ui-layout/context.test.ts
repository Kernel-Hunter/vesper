import { describe, expect, it } from 'vitest'
import type { ContextReport } from '../connection/api'
import { contextRows, percent, tokenCount } from './context'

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
    free: 290_000, reserved: 166_700,
    breakdown: { system: 3_300, instructions: 2_000, memory: 0, skills: 8_000, repo_map: 0, tools: 20_000, mcp_tools: 0, conversation: 6_000, tool_results: 4_000, summary: 0 },
  }
  it('lists every part that takes room, then what is left, and adds up to the window', () => {
    const rows = contextRows(report)
    expect(rows.map(r => r.label)).toEqual(['System prompt', 'Instructions', 'Skills', 'Tools', 'Messages', 'Tool results', 'Free space', 'Kept for the answer'])
    expect(rows.reduce((n, r) => n + r.tokens, 0)).toBe(report.window)
  })
  it('gives each part its share of the bar, also when the window is too small', () => {
    const width = (r: ContextReport): number => contextRows(r).reduce((n, row) => n + row.share, 0)
    expect(width(report)).toBeCloseTo(100)
    expect(width({ ...report, window: 20_000, free: 0, reserved: 0 })).toBeCloseTo(100)
    expect(contextRows({ ...report, window: 0, used: 0, free: 0, reserved: 0, breakdown: { ...report.breakdown, system: 0, instructions: 0, skills: 0, tools: 0, conversation: 0, tool_results: 0 } })).toEqual([])
  })
})
