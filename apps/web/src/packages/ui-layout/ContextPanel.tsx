import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api, type ContextReport } from '../connection/api'
import { compactChat, currentBusy, currentChat, noteContext, useStore } from '../store/store'
import { Presence } from '../ui-primitives/Motion'
import { Icon } from '../ui-primitives/Icon'
import { formatCost } from '../ui-model-selection/catalog'
import { contextRows, isLow, percent, tokenCount, type ContextRow } from './context'

const ROW_HELP: Partial<Record<ContextRow['key'], string>> = {
  instructions: 'AGENTS.md, CLAUDE.md and your own instructions',
  repo_map: 'The most used files of this project and what they define',
  mcp_tools: 'Tools of the connected tool servers',
  free: 'What this chat can still take before older turns are summarized',
  reserved: 'Never filled by the conversation, so the model has room to answer',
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
  const length = chat?.messages.length ?? 0 // going back to an earlier message makes room
  useEffect(() => {
    if (!connected || busy) return
    let live = true
    api.context(chatId, sessionId, folder).then(r => { if (live) noteContext(chatId, r) }, () => { /* the engine is away: keep what is known */ })
    return () => { live = false }
  }, [connected, busy, chatId, sessionId, folder, model, length])
}

export function ContextDetails({ report }: { report: ContextReport }) {
  const chat = useStore(currentChat)
  const busy = useStore(currentBusy)
  const [details, setDetails] = useState(() => { try { return localStorage.getItem('vesper.contextDetails') !== '0' } catch { return true } })
  const toggle = (): void => { setDetails(!details); try { localStorage.setItem('vesper.contextDetails', details ? '0' : '1') } catch { /* storage is optional */ } }
  const cost = useMemo(() => (chat?.messages ?? []).reduce((n, m) => n + (m.usage?.cost ?? 0), 0), [chat?.messages])
  const usage = chat?.lastUsage
  const rows = contextRows(report)
  const about = report.exact ? '' : '~'
  const low = isLow(report)
  return <>
    <button type="button" className="rail-context" aria-expanded={details} onClick={toggle}
      title={report.exact ? 'Counted by the provider at the last answer' : 'Estimated from the text until the provider counts it with the next answer'}>
      <span className="context-line"><span><strong>{about}{tokenCount(report.used)}</strong> of {tokenCount(report.window)} tokens</span>
        <Icon name="chevron" size={12} className={details ? '' : 'turned'} /></span>
      <span className="context-bar" role="img" aria-label={`${percent(report.used, report.window)} of the context used`}>
        {rows.map(r => <span key={r.key} className={`part-${r.key}`} style={{ flexGrow: r.share }} />)}</span>
    </button>
    {report.window_source === 'assumed' && <p className="rail-empty">The provider does not say how much this model can read, so the size is a guess.</p>}
    {low && <p className="rail-empty tone-wait">Almost full. Older turns will be summarized soon.</p>}
    <Presence fold open={details}>
      <ul className="context-rows">{rows.map(r => <li key={r.key} title={ROW_HELP[r.key]}>
        <span className={`context-key part-${r.key}`} aria-hidden="true" /><span className="rail-label">{r.label}</span>
        <span>{tokenCount(r.tokens)}</span><span className="context-share">{percent(r.tokens, report.window)}</span></li>)}</ul>
      {usage && <dl className="context-list"><div title="Every model call of the last answer added up"><dt>Last answer</dt>
        <dd>{usage.estimated ? '~' : ''}{tokenCount(usage.input)} in, {tokenCount(usage.output)} out</dd></div>
        {!!usage.cached && <div title="Read again from the provider's cache, which costs less"><dt>From the cache</dt><dd>{percent(usage.cached, usage.input)}</dd></div>}
        {cost > 0 && <div title="This chat at list prices"><dt>Cost of this chat</dt><dd>{formatCost(cost)}</dd></div>}</dl>}
      {!!chat && <div className="rail-actions"><button type="button" className="btn sm ghost" disabled={busy} onClick={() => void compactChat()}>Summarize older turns</button></div>}
    </Presence>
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
  const share = Math.min(100, report.used / Math.max(1, report.window) * 100)
  const says = `Context ${percent(report.used, report.window)} used`
  return <div className="context-ring" ref={box}>
    <button type="button" className="mic-btn" aria-label={says} title={says} aria-expanded={open} onClick={() => setOpen(!open)}>
      <svg viewBox="0 0 20 20" width="17" height="17" className={isLow(report) ? 'low' : ''} aria-hidden="true">
        <circle cx="10" cy="10" r="7.5" /><circle cx="10" cy="10" r="7.5" pathLength="100" strokeDasharray={`${share} 100`} /></svg>
    </button>
    <Presence open={open}><section className="context-pop" aria-label="Context">
      <header><h2>Context</h2><span className="rail-meta">{percent(report.used, report.window)}</span></header>
      <ContextDetails report={report} /></section></Presence>
  </div>
}
