// What the user is told while they look at something else: a chat that waits for their answer,
// and an answer that ended. The engine says what happens (/api/notices), main.ts shows it.
// No Electron in here, so `npm test` covers it.

/** A chat that waits for the user. `ids` are its open questions; helpers can ask at the same time. */
export interface WaitingChat { ids: string[]; session: string; title: string; text: string }
/** An answer that ended by itself. `session` is empty when it failed before the chat was saved. */
export interface FinishedAnswer { n: number; session: string; title: string; ok: boolean; text: string }
export interface Notice { key: string; session: string; title: string; body: string }

export interface Desk {
  show(notice: Notice): void
  close(key: string): void
  /** The number on the app's icon: how many chats wait. */
  badge(count: number): void
  /** A window of Vesper is the one in use. */
  inUse(): boolean
  /** The window in use shows this chat. */
  looksAt(session: string): boolean
}

export class Notices {
  private asked = new Map<string, string[]>()
  private open = new Set<string>()

  constructor(private readonly desk: Desk) {}

  /** The chats that wait right now. Each new question is told once, and taken back when it is answered. */
  waiting(chats: WaitingChat[]): void {
    const now = new Map(chats.map(c => [c.session, c.ids]))
    for (const session of this.asked.keys()) if (!now.has(session)) this.close(`waiting:${session}`)
    if (now.size !== this.asked.size) this.desk.badge(now.size)
    const before = this.asked
    this.asked = now
    for (const c of chats) {
      if (c.ids.every(id => before.get(c.session)?.includes(id)) || this.desk.looksAt(c.session)) continue
      this.show({ key: `waiting:${c.session}`, session: c.session, title: c.title, body: c.text })
    }
  }

  finished(f: FinishedAnswer): void {
    if (f.session ? this.desk.looksAt(f.session) : this.desk.inUse()) return
    const body = f.ok ? (f.text ? `Done: ${f.text}` : 'Done.') : `Stopped with an error: ${f.text}`
    this.show({ key: `finished:${f.session}`, session: f.session, title: f.title, body })
  }

  /** The user has this chat in front of them now. */
  looked(session: string): void {
    this.close(`finished:${session}`)
    this.close(`waiting:${session}`)
  }

  clear(): void {
    for (const key of [...this.open]) this.close(key)
    this.asked.clear()
    this.desk.badge(0)
  }

  private show(notice: Notice): void {
    this.open.add(notice.key)
    this.desk.show(notice)
  }

  private close(key: string): void {
    if (this.open.delete(key)) this.desk.close(key)
  }
}

/** The events of a server-sent stream. */
export async function* readEvents(body: ReadableStream<Uint8Array>): AsyncGenerator<{ event: string; data: unknown }> {
  const decoder = new TextDecoder()
  let text = ''
  for await (const piece of body) {
    text += decoder.decode(piece, { stream: true })
    for (let end = text.indexOf('\n\n'); end >= 0; end = text.indexOf('\n\n')) {
      const lines = text.slice(0, end).split('\n')
      text = text.slice(end + 2)
      const event = lines.find(l => l.startsWith('event: '))?.slice(7)
      const data = lines.find(l => l.startsWith('data: '))?.slice(6)
      if (event && data) yield { event, data: JSON.parse(data) as unknown }
    }
  }
}
