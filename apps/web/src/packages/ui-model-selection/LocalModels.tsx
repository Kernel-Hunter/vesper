import { useEffect, useState } from 'react'
import { api, type LocalMachine, type LocalModelInfo } from '../connection/api'
import { Icon } from '../ui-primitives/Icon'

const PROGRESS = '  > '
const BADGE: Record<string, string> = { good: 'Fits', tight: 'Tight', no: "Won't fit", unknown: '?' }

/** Shown in the model picker for a local (Colibri) provider: a catalog of uncensored models with how
 *  each fits this machine and an Install button. Installing downloads, converts and registers it. */
export function LocalModels({ onInstalled }: { onInstalled: () => void }) {
  const [machine, setMachine] = useState<LocalMachine | null>(null)
  const [models, setModels] = useState<LocalModelInfo[] | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [log, setLog] = useState<string[]>([])
  const [error, setError] = useState<string | null>(null)

  const load = (): void => {
    api.localModels().then(r => { setMachine(r.machine); setModels(r.models) }, () => setError('Could not load the model catalog.'))
  }
  useEffect(load, [])

  const stream = (e: { event: string; data: unknown }): void => {
    const d = e.data as { message?: string }
    if (d?.message && e.event === 'progress') {  // a running count or output line: replaces the last one
      setLog(l => [...(l[l.length - 1]?.startsWith(PROGRESS) ? l.slice(0, -1) : l), PROGRESS + d.message])
      return
    }
    if (d?.message) setLog(l => [...l, (e.event === 'phase' ? '\n— ' : e.event === 'error' ? '✕ ' : e.event === 'done' ? '✓ ' : '  ') + d.message])
  }

  const install = async (m: LocalModelInfo): Promise<void> => {
    setBusy(m.id); setLog([]); setError(null)
    try { await api.installLocalModel(m.id, stream) } catch { setError('Install was interrupted.') }
    setBusy(null); load(); onInstalled()
  }

  const installEngine = async (): Promise<void> => {
    setBusy('__engine__'); setLog([]); setError(null)
    try { await api.installLocalEngine(stream) } catch { setError('Install was interrupted.') }
    setBusy(null); load()
  }

  if (error && !models) return <div className="picker-note"><span>{error}</span></div>
  if (!models) return <div className="picker-note"><span>Loading models…</span></div>

  return (
    <div className="local-models">
      <div className="local-models-head">
        <strong>Install a local model</strong>
        {machine && (
          <span className="set-note">
            {machine.ram_gb} GB RAM{machine.vram_gb ? `, ${machine.vram_gb} GB VRAM` : ''} · {machine.os}/{machine.arch}
            {!machine.has_engine && ' · Colibri engine not found'}
          </span>
        )}
      </div>
      {!machine?.has_engine && (
        <div className="local-model s-tight">
          <div className="local-model-row">
            <span className="pm-id">Colibri</span>
            <small className="lm-badge s-no">needed first</small>
            <button type="button" className="btn primary sm" disabled={busy === '__engine__'}
              title="Download Colibri; installing a model then builds the engine it needs"
              onClick={() => void installEngine()}>
              {busy === '__engine__' ? 'Setting up…' : 'Set up Colibri'}
            </button>
          </div>
          <span className="set-note lm-reason">Downloads Colibri (needs git and Python 3.10+). The engine for a model is built or fetched when you install that model. Manual: <a href="https://github.com/JustVugg/colibri" target="_blank" rel="noreferrer">github.com/JustVugg/colibri</a>.</span>
        </div>
      )}
      {models.map(m => {
        const working = busy === m.id
        const blocked = m.compat.status === 'no'
        return (
          <div key={m.id} className={`local-model s-${m.compat.status}`}>
            <div className="local-model-row">
              <span className="pm-id">{m.name}</span>
              {m.recommended && <small className="lm-badge s-best" title="The strongest model that fits this machine">Best fit</small>}
              <small className={`lm-badge s-${m.compat.status}`} title={m.compat.reason}>{BADGE[m.compat.status]}</small>
              <small className="pm-ctx">{m.download_gb} GB</small>
              {m.installed
                ? <small className="lm-badge s-good"><Icon name="check" size={11} /> installed</small>
                : <button type="button" className="btn primary sm" disabled={working || blocked || !machine?.has_engine}
                    title={blocked ? m.compat.reason : 'Download, convert and set up this model'} onClick={() => void install(m)}>
                    {working ? 'Installing…' : 'Install'}
                  </button>}
            </div>
            {m.summary && <span className="set-note lm-summary">{m.summary}</span>}
            <span className="set-note lm-reason">{m.compat.reason}</span>
          </div>
        )
      })}
      {log.length > 0 && (
        <pre className="lm-log">{log.join('\n')}</pre>
      )}
      {error && <div className="picker-note"><span>{error}</span></div>}
    </div>
  )
}
