import { useEffect, useRef, useState } from 'react'
import { api, type LabInfo } from '../connection/api'
import { closeLabs, useStore } from '../store/store'
import { Icon } from '../ui-primitives/Icon'
import { Section } from './Settings'

function LabsBody() {
  const [labs, setLabs] = useState<LabInfo[] | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [log, setLog] = useState<string[]>([])
  const [large, setLarge] = useState(true)
  const [docker, setDocker] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const load = (): void => { api.labs().then(setLabs, () => setError('Could not load labs.')) }
  useEffect(load, [])

  const install = async (lab: LabInfo): Promise<void> => {
    setBusy(lab.id); setLog([]); setError(null)
    try {
      await api.installLab(lab.id, { large, docker }, e => {
        const d = e.data as { message?: string }
        if (d?.message && e.event === 'progress') {
          setLog(l => [...(l[l.length - 1]?.startsWith('  > ') ? l.slice(0, -1) : l), '  > ' + d.message])
          return
        }
        if (d?.message) setLog(l => [...l, (e.event === 'phase' ? '\n— ' : e.event === 'warn' ? '! ' : e.event === 'done' ? '✓ ' : '  ') + d.message])
      })
    } catch { setError('Install was interrupted.') }
    setBusy(null); load()
  }
  const remove = async (lab: LabInfo): Promise<void> => {
    setBusy(lab.id)
    try { await api.uninstallLab(lab.id) } catch { /* ignore */ }
    setBusy(null); setLog([]); load()
  }

  if (error && !labs) return <Section title="Labs"><p className="set-note">{error}</p></Section>
  if (!labs) return <Section title="Labs"><p className="set-note">Loading…</p></Section>
  if (!labs.length) return <Section title="Labs"><p className="set-note">No labs are bundled with this build.</p></Section>

  return (
    <>
      <Section title="Labs" desc="Optional environments that turn Vesper into a specialized agent. Off by default; install one to add its tools, skill and data. Everything is local.">
        <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          {labs.map(lab => {
            const st = lab.status
            const installed = st?.installed
            const working = busy === lab.id
            return (
              <div key={lab.id} className="set-card" style={{ border: '1px solid var(--line)', borderRadius: 10, padding: 14 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 10 }}>
                  <strong>{lab.name}</strong>
                  {installed && <span style={{ fontSize: 12, color: 'var(--ok, #6c6)' }}>installed</span>}
                </div>
                {lab.tagline && <p className="set-note" style={{ margin: '4px 0' }}>{lab.tagline}</p>}
                {lab.description && <p className="set-note" style={{ margin: '4px 0', opacity: 0.8 }}>{lab.description}</p>}
                {st && (
                  <p className="set-note" style={{ fontSize: 12, margin: '6px 0' }}>
                    Tools {st.tools_ok}/{st.tools_total} · Wordlists {st.wordlists_ok}/{st.wordlists_total} · Skill {st.skill ? 'on' : 'off'}
                    {st.docker_image !== null && ` · Kali ${st.docker_image ? 'ready' : 'not built'}`} · {st.os}
                  </p>
                )}
                <div style={{ display: 'flex', gap: 14, alignItems: 'center', margin: '8px 0', flexWrap: 'wrap' }}>
                  <label style={{ fontSize: 13 }}><input type="checkbox" checked={large} onChange={e => setLarge(e.target.checked)} disabled={working} /> full wordlists (rockyou)</label>
                  <label style={{ fontSize: 13 }}><input type="checkbox" checked={docker} onChange={e => setDocker(e.target.checked)} disabled={working} /> set up Kali in Docker</label>
                </div>
                <div style={{ display: 'flex', gap: 8 }}>
                  <button type="button" className="btn primary" disabled={working} onClick={() => install(lab)}>
                    {working ? 'Installing…' : installed ? 'Reinstall / update' : 'Install lab'}
                  </button>
                  {installed && <button type="button" className="btn ghost" disabled={working} onClick={() => remove(lab)}>Uninstall</button>}
                </div>
              </div>
            )
          })}
        </div>
      </Section>
      {(log.length > 0 || error) && (
        <Section title="Install log">
          {error && <p className="set-note">{error}</p>}
          <pre style={{ maxHeight: 260, overflow: 'auto', fontSize: 12, whiteSpace: 'pre-wrap', margin: 0, fontFamily: 'var(--mono, monospace)' }}>{log.join('\n')}</pre>
        </Section>
      )}
    </>
  )
}

export function LabsModal() {
  const open = useStore(s => s.labsOpen)
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent): void => { if (e.key === 'Escape') { e.preventDefault(); closeLabs() } }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [open])
  if (!open) return null
  return (
    <div className="scrim" onPointerDown={e => { if (e.target === e.currentTarget) closeLabs() }}>
      <div className="settings" role="dialog" aria-modal="true" aria-label="Labs" ref={ref}>
        <div className="set-body" style={{ gridColumn: '1 / -1' }}>
          <header className="set-head">
            <h2>Labs</h2>
            <div className="set-head-actions">
              <button type="button" className="icon-btn" onClick={closeLabs} aria-label="Close labs"><Icon name="close" size={16} /></button>
            </div>
          </header>
          <div className="set-scroll"><LabsBody /></div>
        </div>
      </div>
    </div>
  )
}
