import type { ToolStep } from '../store/store'

/** The lines of a diff without its file headers. A removed `-- comment` also starts with `---`, so a header is the pair before `@@`. */
function bodyLines(diff: string): string[] {
  const lines = diff.split('\n')
  const header = (i: number): boolean => !!lines[i]?.startsWith('--- ') && !!lines[i + 1]?.startsWith('+++ ') && !!lines[i + 2]?.startsWith('@@ ')
  return lines.filter((_, i) => !header(i) && !header(i - 1))
}

/** The blocks of a file's diff, each as its own text; '' for one that was cut. */
export function diffBlocks(diff: string): string[] {
  return bodyLines(diff).join('\n').split(/\n(?=@@ )/).filter(b => b.startsWith('@@ ')).map(b => (/\n\.\.\. \(diff cut[^\n]*$/.test(b) ? '' : b))
}

/** Lines added and removed by an edit, from whatever diff we have. */
export function diffStats(step: ToolStep): { add: number; del: number } | null {
  if (step.name !== 'edit_file' && step.name !== 'write_file') return null
  if (step.output?.endsWith('nothing changed.')) return null
  const diff = step.diff ?? step.approval?.diff ?? argsDiff(step)
  if (!diff) return null
  let add = 0
  let del = 0
  for (const line of bodyLines(diff)) {
    if (line.startsWith('+')) add++
    else if (line.startsWith('-')) del++
  }
  return { add, del }
}

export interface EditedFile { path: string; add: number; del: number }

/** A helper's result without the line that lists its files: the row and the card under the answer show them. */
export const withoutChanged = (output: string): string =>
  output.replace(/^((?:(?:Error: |Interrupted )[^\n]* )?)\[changed: [^\n]+\](?:\n+|$)/, (_, before: string) => before && `${before.trim()}\n\n`).trim()

/** The files a helper changed. The first line of its result lists them; only Vesper writes there (subagents.py). */
export function helperFiles(step: ToolStep): EditedFile[] {
  const line = step.name === 'subagent' ? /^(?:(?:Error: |Interrupted )[^\n]* )?\[changed: ([^\n]+)\](?:\n|$)/.exec(step.output ?? '')?.[1] : undefined
  return [...(line ?? '').matchAll(/(.+?) \+(\d+) -(\d+)(?:, |$| and \d+ more$)/g)].map(m => ({ path: m[1]!, add: Number(m[2]), del: Number(m[3]) }))
}

/** Whether a step changed files that undo can put back: an edit, or a command whose first line says so. */
export function changedFiles(step: ToolStep): boolean {
  if (step.name === 'run_command') return /^[^\n]* \[changed: [^\n]+\](\n|$)/.test(step.output ?? '')
  if (step.name === 'subagent') return helperFiles(step).length > 0
  return (step.name === 'edit_file' || step.name === 'write_file') && !!step.ok
}

/** The change an edit asked for, when no diff came with it (a conversation loaded from history). */
export function argsDiff(step: ToolStep): string {
  const lines = (value: unknown, sign: string): string[] => (typeof value === 'string' && value ? value.replace(/\r?\n$/, '').split('\n').map(l => sign + l) : [])
  if (step.name === 'edit_file') return [...lines(step.args.old_string, '-'), ...lines(step.args.new_string, '+')].join('\n')
  if (step.name === 'write_file') return lines(step.args.content, '+').slice(0, 400).join('\n')
  return ''
}

export interface DiffRow { kind: 'hunk' | 'add' | 'del' | 'ctx'; text: string; old?: number; now?: number }

/** Unified diff text as rows with old and new line numbers (file headers dropped). */
export function diffRows(diff: string): DiffRow[] {
  const rows: DiffRow[] = []
  let old = 0
  let now = 0
  for (const line of bodyLines(diff)) {
    const hunk = /^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@(.*)$/.exec(line)
    if (hunk) {
      old = Number(hunk[1])
      now = Number(hunk[2])
      rows.push({ kind: 'hunk', text: line })
    } else if (line.startsWith('+')) rows.push({ kind: 'add', text: line.slice(1), now: now++ })
    else if (line.startsWith('-')) rows.push({ kind: 'del', text: line.slice(1), old: old++ })
    else if (line.startsWith(' ')) rows.push({ kind: 'ctx', text: line.slice(1), old: old++, now: now++ })
  }
  return rows
}
