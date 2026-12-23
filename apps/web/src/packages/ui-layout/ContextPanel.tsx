import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { api, type ContextItems, type ContextReport } from '../connection/api'
import { compactChat, currentBusy, currentChat, noteContext, saveSettings, useStore } from '../store/store'
import { Presence } from '../ui-primitives/Motion'
import { Icon } from '../ui-primitives/Icon'
import { formatCost } from '../ui-model-selection/catalog'
import { compactChoices, contextRows, contextSize, isLow, percent, tokenCount, type ContextRow } from './context'

const ROW_HELP: Partial<Record<ContextRow['key'], string>> = {
  instructions: 'AGENTS.md, CLAUDE.md and your own instructions',
  repo_map: 'The most used files of this project and what they define',
  mcp_tools: 'Tools of the connected tool servers',
  free: 'What this chat can still take before older turns are summarized',
  reserved: 'Kept free by the summary, so the model has room to answer',
}

/** How full the context of the open chat is; for a chat that has not started, what its first message will carry. */
export const useContextReport = (): ContextReport | null => useStore(s => currentChat(s)?.contextReport ?? s.freshContext) // the first answer has not begun to report: keep showing

/** Asks the engine again when the chat, its folder or the model changes. While an answer runs its events do that. */
function useFreshContext(): void {
  const chat = useStore(currentChat)
  const busy = useStore(currentBusy)
  const connected = useStore(s => s.connected)
  const model = useStore(s => `${s.server?.settings.provider ?? ''}/${s.server?.settings.model ?? ''}`)
  const folder = useStore(s => currentChat(s)?.cwd ?? s.server?.settings.workspace ?? '')
  const chatId = chat?.id ?? ''
  const sessionId = chat?.sessionId ?? ''
  const limit = useStore(s => s.server?.settings.compact_at ?? 0)
  const length = chat?.messages.length ?? 0 // going back to an earlier message makes room
  useEffect(() => {
    if (!connected || busy) return
    let live = true
    api.context(chatId, sessionId, folder).then(r => { if (live) noteContext(chatId, r) }, () => { /* the engine is away: keep what is known */ })
    return () => { live = false }
  }, [connected, busy, chatId, sessionId, folder, model, limit, length])
}

type Listed = keyof ContextItems
const LISTS: [Listed, string][] = [['mcp_tools', 'MCP tools'], ['instructions', 'Instructions'], ['memory', 'Memory'], ['skills', 'Skills'], ['tools', 'Tools']]

/** A line that opens to show what it is made of. */
function Fold({ label, value, children }: { label: string; value: string; children: ReactNode }) {
  const [open, setOpen] = useState(false)
  return <>
    <button type="button" className="context-fold" aria-expanded={open} onClick={() => setOpen(!open)}>
      <Icon name="chevron" size={12} className={open ? '' : 'turned'} /><span className="rail-label">{label}</span><span>{value}</span></button>
    <Presence fold open={open}><div className="context-items">{children}</div></Presence>
  </>
}

function Rows({ rows, size }: { rows: ContextRow[]; size: number }) {
  return <ul className="context-rows">{rows.map(r => <li key={r.key} title={ROW_HELP[r.key]}>
    <span className={`context-key part-${r.key}`} aria-hidden="true" /><span className="rail-label">{r.label}</span>
    <span>{tokenCount(r.tokens)}</span><span className="context-share">{percent(r.tokens, size)}</span></li>)}</ul>
}

function ContextDetails({ report }: { report: ContextReport }) {
  const chat = useStore(currentChat)
  const busy = useStore(currentBusy)
  const folder = useStore(s => currentChat(s)?.cwd ?? s.server?.settings.workspace ?? '')
  const chosen = useStore(s => s.server?.settings.compact_at ?? 0)
  const [items, setItems] = useState<ContextItems | null>(null)
  const chatId = chat?.id ?? ''
  useEffect(() => {
    let live = true
    api.contextItems(chatId, folder).then(got => { if (live) setItems(got) }, () => { /* the lists are extra: the numbers stand without them */ })
    return () => { live = false }
  }, [chatId, folder])
  const cost = useMemo(() => (chat?.messages ?? []).reduce((n, m) => n + (m.usage?.cost ?? 0), 0), [chat?.messages])
  const usage = chat?.lastUsage
  const size = contextSize(report)
  const { parts, rest } = contextRows(report)
  const choices = compactChoices(report, chosen)
  const low = isLow(report)
  const auto = `Auto (${tokenCount(report.compact_auto)})`
  return <>
    <div className="context-line"><strong className={low ? 'low' : ''}>{percent(report.used, size)} used</strong>
      <span title={report.exact ? 'Counted by the provider at the last answer' : 'Estimated from the text until the provider counts it with the next answer'}>
        {report.exact ? '' : '~'}{tokenCount(report.used)} / {tokenCount(size)}</span></div>
    <div className="context-bar" role="img" aria-label={`${percent(report.used, size)} of the context used`}>
      {[...parts, ...rest].map(r => <span key={r.key} className={`part-${r.key}`} style={{ flexGrow: r.share }} />)}</div>
    <label className="context-limit"><span>Auto-compact at</span>
      {choices.length ? <span className="context-select"><select value={chosen} onChange={e => void saveSettings({ compact_at: Number(e.target.value) })}>
        <option value={0}>{auto}</option>{choices.map(n => <option key={n} value={n}>{tokenCount(n)}</option>)}</select><Icon name="chevron" size={12} /></span>
        : <span>{tokenCount(report.compact_at)}</span>}</label>
    <p className="context-note">{choices.length ? 'Lower uses fewer tokens. Vesper summarizes older messages sooner.' : 'Vesper then summarizes older messages to make room.'}
      {report.window_source === 'assumed' && ' The provider does not say how much this model can read, so the window is a guess.'}</p>
    <Rows rows={parts} size={size} />
    <Rows rows={rest} size={size} />
    {items && <div className="context-folds">{LISTS.filter(([key]) => items[key].length).map(([key, label]) => {
      const chars = items[key].reduce((n, i) => n + i.chars, 0)
      return <Fold key={key} label={label} value={items[key].length.toLocaleString()}>
        <ul>{[...items[key]].sort((a, b) => b.chars - a.chars).map((item, n) => <li key={n} title={item.name}>
          <span className="rail-label">{item.name}</span><span>{tokenCount(report.breakdown[key] * item.chars / chars)}</span></li>)}</ul></Fold>
    })}
      {usage && <Fold label="Last answer" value={`${usage.estimated ? '~' : ''}${tokenCount(usage.input + usage.output)}`}><ul>
        <li title="Every model call of the last answer added up"><span className="rail-label">Sent</span><span>{tokenCount(usage.input)}</span></li>
        {!!usage.cached && <li title="Read again from the provider's cache, which costs less"><span className="rail-label">Of that, from the cache</span><span>{percent(usage.cached, usage.input)}</span></li>}
        <li><span className="rail-label">Written</span><span>{tokenCount(usage.output)}</span></li>
        {cost > 0 && <li title="This chat at list prices"><span className="rail-label">Cost of this chat</span><span>{formatCost(cost)}</span></li>}</ul></Fold>}</div>}
    <footer><span>{low ? 'Auto-compacts soon' : report.exact ? 'Counted by the provider' : 'Estimated until the next answer'}</span>
      <button type="button" className="btn sm" disabled={busy || !chat?.messages.length} onClick={() => void compactChat()}>Compact chat</button></footer>
  </>
}

/** Beside the message box: a ring that fills with the context, and its details on a click. */
export function ContextRing() {
  useFreshContext()
  const report = useContextReport()
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  const close = useCallback(() => setOpen(false), [])
  useEffect(() => {
    if (!open) return
    const onDown = (e: PointerEvent): void => { if (!box.current?.contains(e.target as Node)) close() }
    const onKey = (e: KeyboardEvent): void => { if (e.key === 'Escape') { e.stopPropagation(); close() } }
    document.addEventListener('pointerdown', onDown)
    document.addEventListener('keydown', onKey, true)
    return () => { document.removeEventListener('pointerdown', onDown); document.removeEventListener('keydown', onKey, true) }
  }, [open, close])
  if (!report) return null
  const share = Math.min(100, report.used / Math.max(1, contextSize(report)) * 100)
  const says = `Context ${percent(report.used, contextSize(report))} used`
  return <div className="context-ring" ref={box}>
    <button type="button" className="mic-btn" aria-label={says} title={says} aria-expanded={open} onClick={() => setOpen(!open)}>
      <svg viewBox="0 0 20 20" width="17" height="17" className={isLow(report) ? 'low' : ''} aria-hidden="true">
        <circle cx="10" cy="10" r="7.5" /><circle cx="10" cy="10" r="7.5" pathLength="100" strokeDasharray={`${share} 100`} /></svg>
    </button>
    <Presence open={open}><section className="context-pop" aria-label="Context">
      <h2>Context</h2>
      <ContextDetails report={report} /></section></Presence>
  </div>
}
