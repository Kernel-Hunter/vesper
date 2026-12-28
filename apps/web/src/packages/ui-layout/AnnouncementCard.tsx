import { useEffect, useState } from 'react'
import { api, type Announcement } from '../connection/api'
import { Icon } from '../ui-primitives/Icon'

const FIRST_LOOK_MS = 2_000
const LOOK_EVERY_MS = 60 * 60 * 1000  // the engine asks GitHub less often than this

/** A message from the makers of Vesper, such as "install the next version by hand". One at a
 *  time, until the person closes it. */
export function AnnouncementCard() {
  const [messages, setMessages] = useState<Announcement[]>([])
  useEffect(() => {
    const look = () => { api.announcements().then(setMessages, () => {}) }
    const first = setTimeout(look, FIRST_LOOK_MS)
    const every = setInterval(look, LOOK_EVERY_MS)
    return () => { clearTimeout(first); clearInterval(every) }
  }, [])
  const shown = messages[0]
  if (!shown) return null
  const close = () => {
    setMessages(all => all.filter(m => m.id !== shown.id))
    void api.closeAnnouncement(shown.id).catch(() => {})  // it comes back after a restart, no harm
  }
  return (
    <section key={shown.id} className="update-card" role="status" aria-label="Message from Vesper">
      <Icon name="warn" size={15} />
      <div>
        <strong>{shown.title}</strong>
        <span>{shown.text}</span>
        <div className="update-actions">
          {shown.url && <a className="btn primary" href={shown.url} target="_blank" rel="noreferrer">{shown.link}</a>}
          <button type="button" className="btn ghost" onClick={close}>Close</button>
        </div>
      </div>
    </section>
  )
}
