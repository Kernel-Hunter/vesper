/** The polite one-time request for a GitHub star in the app. Nothing here touches the network:
 *  it counts launches and active time in localStorage and says when the card is due. */

export const REPO_URL = 'https://github.com/Kernel-Hunter/vesper'

/** Every user-visible string of the card, in one place so a translation can replace them together. */
export const STAR_TEXT = {
  title: 'Enjoying Vesper?',
  body: 'A star helps other people find it.',
  star: 'Star on GitHub',
  later: 'Remind me later',
  dismiss: 'Not now',
  settingsDesc: 'Vesper is free software. A star on GitHub helps other people find it.',
} as const

/** The third launch, or about a minute of active use. */
export const VISITS_NEEDED = 3
export const ACTIVE_MS_NEEDED = 60_000
/** On a later launch the card still waits for a little use, so it never greets you. */
export const MIN_ACTIVE_MS = 20_000
/** Never within the first seconds of a launch. */
export const MIN_RUNNING_MS = 15_000
export const SHOW_MS = 9_000
/** After "Remind me later" (or a timeout) the card returns once: after this many launches or days. */
export const SNOOZE_VISITS = 3
export const SNOOZE_MS = 3 * 24 * 60 * 60 * 1000

export interface KeyValueStorage {
  getItem(key: string): string | null
  setItem(key: string, value: string): void
}

interface StarState {
  visits: number
  activeMs: number
  /** Set once the card was answered: star click, Not now, Esc, or a second snooze. */
  done: boolean
  /** Times it was put off. It is put off once; the next one ends it. */
  snoozes: number
  snoozeVisit: number
  snoozeAt: number
}

const KEY = 'vesper.star'
const count = (v: unknown): number => (typeof v === 'number' && Number.isFinite(v) ? Math.max(0, v) : 0)

export class StarTracker {
  private state: StarState = { visits: 0, activeMs: 0, done: false, snoozes: 0, snoozeVisit: 0, snoozeAt: 0 }

  constructor(private readonly storage: KeyValueStorage) {
    try {
      const raw = JSON.parse(storage.getItem(KEY) ?? 'null') as Partial<StarState> | null
      if (raw && typeof raw === 'object') {
        this.state = {
          visits: Math.floor(count(raw.visits)),
          activeMs: count(raw.activeMs),
          done: raw.done === true,
          snoozes: raw.snoozes === 1 ? 1 : 0,
          snoozeVisit: Math.floor(count(raw.snoozeVisit)),
          snoozeAt: count(raw.snoozeAt),
        }
      }
    } catch { /* unreadable or blocked: start again */ }
  }

  get done(): boolean { return this.state.done }
  /** True once it was put off, so the next showing is the last. */
  get snoozed(): boolean { return this.state.snoozes > 0 }

  recordVisit(): void {
    if (this.state.done) return
    this.state.visits += 1
    this.save()
  }

  addActive(ms: number, active: boolean): void {
    if (this.state.done || !active) return
    this.state.activeMs += ms
    this.save()
  }

  /** Never on a first launch, only after real use. */
  due(now: number = Date.now()): boolean {
    const { visits, activeMs, done, snoozes, snoozeVisit, snoozeAt } = this.state
    if (done) return false
    if (snoozes > 0) return visits >= snoozeVisit || now >= snoozeAt
    if (activeMs >= ACTIVE_MS_NEEDED) return true
    return visits >= VISITS_NEEDED && activeMs >= MIN_ACTIVE_MS
  }

  finish(): void {
    this.state.done = true
    this.save()
  }

  /** "Remind me later", or the card timing out: it returns once. A second snooze ends it for good. */
  snooze(now: number = Date.now()): void {
    if (this.state.snoozes > 0) return this.finish()
    this.state.snoozes = 1
    this.state.snoozeVisit = this.state.visits + SNOOZE_VISITS
    this.state.snoozeAt = now + SNOOZE_MS
    this.save()
  }

  private save(): void {
    try { this.storage.setItem(KEY, JSON.stringify(this.state)) } catch { /* blocked: it may return next launch */ }
  }
}

/** Opens the project page. Starring has to happen on GitHub; the app cannot do it. The desktop
 *  shell hands the link to the system browser. */
export function openRepo(): void {
  window.open(REPO_URL, '_blank', 'noopener,noreferrer')
}
