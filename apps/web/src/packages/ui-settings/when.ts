/** The times of a schedule: the words `vesper schedule` understands, as form fields and as a sentence. */
export type WhenKind = 'daily' | 'weekdays' | 'weekends' | 'hour' | 'custom'
export interface WhenParts { kind: WhenKind; time: string; custom: string }

const DAYS = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun']
const pad = (time: string): string => time.padStart(5, '0')

export function whenParts(text: string): WhenParts {
  const words = text.trim().toLowerCase()
  const at = /^(?:(daily|everyday|weekdays|weekends) )?(\d?\d:\d\d)$/.exec(words)
  if (at) return { kind: at[1] === 'weekdays' || at[1] === 'weekends' ? at[1] : 'daily', time: pad(at[2]!), custom: text }
  if (/^(hourly|every 1 ?h(ours?)?)$/.test(words)) return { kind: 'hour', time: '09:00', custom: text }
  return { kind: 'custom', time: '09:00', custom: text }
}

export const whenText = (w: WhenParts): string =>
  w.kind === 'custom' ? w.custom.trim() : w.kind === 'hour' ? 'every 1h' : `${w.kind} ${w.time}`

export function whenLabel(text: string): string {
  const { kind, time } = whenParts(text)
  if (kind === 'hour') return 'Every hour'
  if (kind !== 'custom') return `${{ daily: 'Every day', weekdays: 'Weekdays', weekends: 'Weekends' }[kind]} at ${time}`
  const every = /^every (\d+) ?([mhd])/i.exec(text)
  if (every) {
    const unit = { m: 'minute', h: 'hour', d: 'day' }[every[2]!.toLowerCase() as 'm' | 'h' | 'd']
    return every[1] === '1' ? `Every ${unit}` : `Every ${every[1]} ${unit}s`
  }
  const [days = '', at = ''] = text.split(' ')
  const names = days.split(',').map(d => d.slice(0, 3).toLowerCase())
  return names.every(d => DAYS.includes(d)) && at ? `${names.map(d => d[0]!.toUpperCase() + d.slice(1)).join(', ')} at ${pad(at)}` : text
}

/** `next` in seconds, as the engine sends it. */
export function nextRun(next: number, now: number): string {
  const at = new Date(next * 1000)
  if (at.getTime() - now < 60_000) return 'Starts within a minute'
  const start = new Date(now)
  const days = Math.round((new Date(at.getFullYear(), at.getMonth(), at.getDate()).getTime()
    - new Date(start.getFullYear(), start.getMonth(), start.getDate()).getTime()) / 86_400_000)
  const day = days === 0 ? 'today' : days === 1 ? 'tomorrow' : ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'][at.getDay()]
  return `Next ${day} ${pad(`${at.getHours()}:${String(at.getMinutes()).padStart(2, '0')}`)}`
}

/** The name to save: what was typed as a slug, or one made from the time when it has no letter the terminal takes. */
export const taskName = (name: string, time: string): string =>
  slug(name) || (name.trim() ? `task-${time.replace(':', '')}` : '')

/** A name the terminal takes too: letters, digits, dots, dashes and underscores. */
export const slug = (name: string): string =>
  name.normalize('NFD').replace(/[^\w\s.-]/g, '').trim().replace(/\s+/g, '-').replace(/^[^A-Za-z0-9]+/, '').slice(0, 40)
