import type { ContextPart, ContextReport } from '../connection/api'

/** Compact token counts without treating millions and billions as thousands. */
export function tokenCount(value: number): string {
  const n = Math.max(0, Number.isFinite(value) ? value : 0)
  for (const [size, suffix] of [[1e12, 'T'], [1e9, 'B'], [1e6, 'M'], [1e3, 'K']] as const) {
    if (n >= size || (size > 1e3 && n >= size - size / 2000)) {
      const scaled = n / size
      return `${Number(scaled.toFixed(scaled < 10 ? 2 : scaled < 100 ? 1 : 0))}${suffix}`
    }
  }
  return String(Math.round(n))
}

export function percent(value: number, total: number): string {
  if (total <= 0) return '0%'
  const n = Math.max(0, value / total * 100)
  return `${n > 0 && n < 0.1 ? '<0.1' : Number(n.toFixed(n < 10 ? 1 : 0))}%`
}

const PARTS: [ContextPart, string][] = [
  ['system', 'System prompt'], ['instructions', 'Instructions'], ['memory', 'Memory'], ['skills', 'Skills'], ['agents', 'Agents'], ['repo_map', 'Repository map'],
  ['tools', 'Tools'], ['mcp_tools', 'MCP tools'], ['conversation', 'Messages'], ['tool_results', 'Tool results'], ['summary', 'Summary'],
]

/** Older turns are about to be summarized. */
export const isLow = (report: ContextReport): boolean => report.free < report.history_budget * 0.15

export interface ContextRow { key: ContextPart | 'free' | 'reserved'; label: string; tokens: number; /** Width in the bar, in percent. */ share: number }

/** What the context is measured against: the total the user chose, else the model's window. */
export const contextSize = (report: ContextReport): number => report.limited ? report.compact_at : report.window

/** What takes room, the biggest first, then what is left. */
export function contextRows(report: ContextReport): { parts: ContextRow[]; rest: ContextRow[] } {
  const parts = PARTS.map(([key, label]) => ({ key, label, tokens: report.breakdown[key] })).filter(r => r.tokens > 0).sort((a, b) => b.tokens - a.tokens)
  const rest = [...(report.limited ? [] : [{ key: 'reserved' as const, label: 'Auto-compact buffer', tokens: report.reserved }]),
    { key: 'free' as const, label: 'Free space', tokens: report.free }].filter(r => r.tokens > 0)
  const whole = [...parts, ...rest].reduce((n, r) => n + r.tokens, 0)
  const shared = <T extends { tokens: number }>(rows: T[]) => rows.map(r => ({ ...r, share: r.tokens / whole * 100 }))
  return { parts: shared(parts), rest: shared(rest) }
}

const SMALLEST_HISTORY = 8_000 // MIN_HISTORY in coder.py

/** Totals worth offering for this model. None: its window leaves no real choice. `chosen` is always among them. */
export function compactChoices(report: ContextReport, chosen: number): number[] {
  const least = report.used - report.history + SMALLEST_HISTORY
  const all = [50_000, 100_000, 200_000, 300_000, 500_000, 750_000].filter(n => n >= least && n < report.compact_auto * 0.95)
  return chosen && !all.includes(chosen) ? [...all, chosen].sort((a, b) => a - b) : all
}
