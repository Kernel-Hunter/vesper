import { useEffect, useRef, useState } from 'react'
import { getState } from '../store/store'
import { Icon } from '../ui-primitives/Icon'
import { MIN_RUNNING_MS, SHOW_MS, STAR_TEXT, StarTracker, openRepo } from './starPrompt'

const TICK_MS = 1000
const IDLE_MS = 10_000

/** Something else has the person's attention: an answer streaming, an approval, a dialog, the
 *  update card, a toast, or a message being written. */
function busy(): boolean {
  const s = getState()
  if (s.streamingIds.length > 0 || s.settings.open || s.labsOpen) return true
  if (document.querySelector('.review-backdrop, .update-card, .toast, .drop-overlay, dialog[open]')) return true
  const el = document.activeElement
  if (!(el instanceof HTMLElement)) return false
  // The composer has focus all the time; it only counts as busy once there is a draft in it.
  if (el instanceof HTMLTextAreaElement) return el.value.trim() !== ''
  return el.tagName === 'INPUT' || el.tagName === 'SELECT' || el.isContentEditable
}

/** Asks once for a GitHub star after real use. It never shows on a first launch, waits while the
 *  person is busy, stays about nine seconds, and offers Remind me later. */
export function StarPrompt() {
  const [tracker] = useState(() => {
    try { return new StarTracker(localStorage) } catch { return null }
  })
  const [shown, setShown] = useState(false)
  const [leaving, setLeaving] = useState(false)
  const [snoozedAtShow, setSnoozedAtShow] = useState(false)
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const closed = useRef(false)

  useEffect(() => {
    if (!tracker) return
    tracker.recordVisit()
    if (tracker.done) return
    const loaded = Date.now()
    let lastInput = Date.now()
    const touch = (): void => { lastInput = Date.now() }
    const events = ['pointerdown', 'keydown', 'wheel', 'pointermove']
    for (const ev of events) window.addEventListener(ev, touch, { passive: true })
    const tick = setInterval(() => {
      const active = !document.hidden && Date.now() - lastInput < IDLE_MS
      tracker.addActive(TICK_MS, active)
      if (active && Date.now() - loaded >= MIN_RUNNING_MS && tracker.due() && !busy()) {
        clearInterval(tick)
        for (const ev of events) window.removeEventListener(ev, touch)
        setSnoozedAtShow(tracker.snoozed)
        setShown(true)
      }
    }, TICK_MS)
    return () => {
      clearInterval(tick)
      for (const ev of events) window.removeEventListener(ev, touch)
    }
  }, [tracker])

  const leave = (record: () => void): void => {
    if (closed.current) return
    closed.current = true
    if (timer.current) clearTimeout(timer.current)
    record()
    if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) { setShown(false); return }
    setLeaving(true)
    setTimeout(() => setShown(false), 180)
  }
  /** Starred, Not now or Esc: the answer is final. */
  const close = (): void => leave(() => tracker?.finish())
  /** Remind me later, or no answer: it asks once more, later. */
  const later = (): void => leave(() => tracker?.snooze())

  const arm = (): void => {
    if (timer.current) clearTimeout(timer.current)
    timer.current = setTimeout(later, SHOW_MS)
  }
  const hold = (): void => { if (timer.current) clearTimeout(timer.current) }

  useEffect(() => {
    if (!shown) return
    arm()
    const onKey = (e: KeyboardEvent): void => { if (e.key === 'Escape') close() }
    document.addEventListener('keydown', onKey)
    return () => { document.removeEventListener('keydown', onKey); hold() }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shown])

  if (!shown) return null
  return (
    <div className={`star-card${leaving ? ' leaving' : ''}`} role="status" aria-live="polite"
      onPointerEnter={hold} onPointerLeave={arm} onFocus={hold} onBlur={arm}>
      <span className="star-badge"><Icon name="star" size={17} /></span>
      <div className="star-body">
        <strong>{STAR_TEXT.title}</strong>
        <span>{STAR_TEXT.body}</span>
      </div>
      <div className="update-actions star-actions">
        <button type="button" className="btn primary" onClick={() => { openRepo(); setTimeout(close, 0) }}>{STAR_TEXT.star}</button>
        {!snoozedAtShow && <button type="button" className="btn ghost" onClick={later}>{STAR_TEXT.later}</button>}
        <button type="button" className="btn ghost" onClick={close}>{STAR_TEXT.dismiss}</button>
      </div>
    </div>
  )
}
