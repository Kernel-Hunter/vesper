import type { FileHit } from '../connection/api'

/** The `@path` being typed right before the caret. A web address is attached as it is: no list for it. */
export function mentionAt(text: string, caret: number): { start: number; query: string } | null {
  const m = /(?:^|[^\w/])@("[^"\n]*|'[^'\n]*|[^\s"']*)$/.exec(text.slice(0, caret))
  if (!m || /^https?:/i.test(m[1]!)) return null
  return { start: caret - m[1]!.length - 1, query: m[1]!.replace(/^["']/, '') }
}

/** The message with `hit` in place of what was typed, and where the caret goes. */
export function withMention(text: string, at: { start: number }, caret: number, hit: FileHit): { text: string; caret: number } {
  const rest = text.slice(caret)
  const open = hit.folder && !/["']$/.test(hit.mention) // the next name can follow
  const put = text.slice(0, at.start) + hit.mention + (open || /^\s/.test(rest) ? '' : ' ')
  return { text: put + rest, caret: put.length + (!open && /^\s/.test(rest) ? 1 : 0) }
}

/** The hit that is chosen from the start, or -1: then Enter sends the message as it is. Hits that only have the
 *  letters in order are a guess, and `@bob` is mostly a person. */
export const firstChoice = (query: string, hits: FileHit[]): number => {
  const typed = query.replace(/\\/g, '/').toLowerCase()
  return hits.length && typed !== '~' && !typed.endsWith('/') && hits[0]!.path.toLowerCase().includes(typed) ? 0 : -1
}
