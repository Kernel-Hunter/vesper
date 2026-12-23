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
  ['system', 'System prompt'], ['instructions', 'Instructions'], ['memory', 'Memory'], ['skills', 'Skills'], ['repo_map', 'Repository map'],
  ['tools', 'Tools'], ['mcp_tools', 'Tool servers'], ['conversation', 'Messages'], ['tool_results', 'Tool results'], ['summary', 'Summary'],
]

/** Older turns are about to be summarized. */
export const isLow = (report: ContextReport): boolean => report.free < report.history_budget * 0.15

export interface ContextRow { key: ContextPart | 'free' | 'reserved'; label: string; tokens: number; /** Width in the bar, in percent. */ share: number }

/** What takes room in the window, in the order it is sent, then what is left of it. */
export function contextRows(report: ContextReport): ContextRow[] {
  const rows = [...PARTS.map(([key, label]) => ({ key, label, tokens: report.breakdown[key] })),
    { key: 'free' as const, label: 'Free space', tokens: report.free }, { key: 'reserved' as const, label: 'Kept for the answer', tokens: report.reserved }]
    .filter(r => r.tokens > 0)
  const whole = rows.reduce((n, r) => n + r.tokens, 0)
  return rows.map(r => ({ ...r, share: r.tokens / whole * 100 }))
}
