import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { Icon } from './Icon'

export interface MenuItem { label: string; onSelect: () => void; checked?: boolean; disabled?: boolean; keepOpen?: boolean }
export type MenuSection = { heading?: string; items: MenuItem[] }

/** A small menu at a point of the window. Arrow keys move, Escape and a click elsewhere close it. */
export function Menu({ label, x, y, above, sections, onClose }: { label: string; x: number; y: number; /** `y` is where the menu ends, not where it starts. */ above?: boolean; sections: MenuSection[]; onClose: () => void }) {
  const ref = useRef<HTMLDivElement>(null)
  const from = useRef(document.activeElement as HTMLElement | null)
  const [at, setAt] = useState({ left: x, top: y })
  useLayoutEffect(() => {
    const box = ref.current!.getBoundingClientRect()
    setAt({ left: Math.max(8, Math.min(x, window.innerWidth - box.width - 8)), top: Math.max(8, Math.min(above ? y - box.height : y, window.innerHeight - box.height - 8)) })
  }, [x, y, above])
  useEffect(() => {
    ref.current?.focus() // the arrow keys start from here; no item looks chosen before that
    const outside = (e: PointerEvent): void => {
      const t = e.target as Element
      if (!ref.current?.contains(t) && !t.closest?.('[aria-haspopup="menu"][aria-expanded="true"]')) onClose() // the button that opened it closes it itself
    }
    window.addEventListener('pointerdown', outside)
    return () => window.removeEventListener('pointerdown', outside)
  }, [onClose])
  const close = (): void => { onClose(); from.current?.focus() }
  const key = (e: React.KeyboardEvent): void => {
    if (e.key === 'Escape') { e.stopPropagation(); e.nativeEvent.stopImmediatePropagation(); close(); return }
    if (e.key === 'Tab') { close(); return } // focus goes on from the button that opened it
    const step = { ArrowDown: 1, ArrowUp: -1 }[e.key]
    if (!step) return
    e.preventDefault()
    const all = [...ref.current!.querySelectorAll<HTMLButtonElement>('button:not(:disabled)')]
    const now = all.indexOf(document.activeElement as HTMLButtonElement)
    all[now < 0 ? (step > 0 ? 0 : all.length - 1) : (now + step + all.length) % all.length]?.focus()
  }
  return createPortal(<div ref={ref} className="session-menu menu" role="menu" aria-label={label} tabIndex={-1} style={at} onKeyDown={key}>
    {sections.map((s, i) => <div key={s.heading ?? i} role="group" aria-label={s.heading} className="menu-section">
      {s.heading && <div className="menu-heading" aria-hidden="true">{s.heading}</div>}
      {s.items.map(item => <button key={item.label} type="button" disabled={item.disabled}
        role={item.checked === undefined ? 'menuitem' : 'menuitemradio'} aria-checked={item.checked}
        onClick={() => { if (!item.keepOpen) close(); item.onSelect() }}>
        <span>{item.label}</span>{item.checked && <Icon name="check" size={14} />}</button>)}
    </div>)}
  </div>, document.body)
}

export function Switch({ on, label, disabled, title, onChange }: { on: boolean; label: ReactNode; disabled?: boolean; title?: string; onChange: (on: boolean) => void }) {
  return <button type="button" role="switch" aria-checked={on} className="switch-row" disabled={disabled} title={title} onClick={() => onChange(!on)}>
    <span>{label}</span><span className="switch" aria-hidden="true" /></button>
}
