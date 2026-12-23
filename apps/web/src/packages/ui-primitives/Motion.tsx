import { useEffect, useLayoutEffect, useRef, useState, type ReactNode, type RefObject } from 'react'

const LEAVE_MS = 240 // as long as the slowest way out in motion.css

/** Shows its children while `open`, and lets them slide away before they are gone. While they leave they
 *  are inert, so a click or a key never lands on something on its way out. `fold` opens downwards and
 *  makes room as it does; without it the child brings its own way in and out (motion.css). */
export function Presence({ open, fold, children }: { open: boolean; fold?: boolean; children: ReactNode }) {
  const last = useRef<ReactNode>(null)
  const [here, setHere] = useState(open)
  const [still, setStill] = useState(open) // what is there from the start does not come in
  if (open) last.current = children
  if (open && !here) setHere(true)
  if (!open && still) setStill(false)
  useEffect(() => {
    if (open || !here) return
    const t = setTimeout(() => { setHere(false); last.current = null }, LEAVE_MS)
    return () => clearTimeout(t)
  }, [open, here])
  if (!open && !here) return null
  return <div className={`presence${fold ? ' fold' : ''}${open ? '' : ' leaving'}${still ? ' still' : ''}`} inert={!open}>
    {fold ? <div className="fold-in">{last.current}</div> : last.current}
  </div>
}

/** Rows with a `data-glide` name move to their new place when `order` changes. The old places are read
 *  while rendering, before React touches the page. */
export function useGlide(box: RefObject<HTMLElement | null>, order: string, on = true): void {
  const shown = useRef(order)
  const from = useRef<Map<string, number> | null>(null)
  const rows = (): HTMLElement[] => [...(box.current?.querySelectorAll<HTMLElement>('[data-glide]') ?? [])]
  if (shown.current !== order) {
    shown.current = order
    from.current = on ? new Map(rows().map(r => [r.dataset.glide!, r.getBoundingClientRect().top])) : null
  }
  useLayoutEffect(() => {
    const before = from.current
    from.current = null
    if (!before?.size || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
    for (const row of rows()) {
      const was = before.get(row.dataset.glide!)
      const moved = was === undefined ? 0 : was - row.getBoundingClientRect().top
      if (was === undefined) row.animate([{ opacity: 0, transform: 'translateX(-12px)' }, { opacity: 1, transform: 'none' }], { duration: 240, easing: 'cubic-bezier(.4, 0, .2, 1)' })
      else if (Math.abs(moved) > 1) row.animate([{ transform: `translateY(${moved}px)` }, { transform: 'none' }], { duration: 280, easing: 'cubic-bezier(.4, 0, .2, 1)' })
    }
  }, [order]) // eslint-disable-line react-hooks/exhaustive-deps
}
