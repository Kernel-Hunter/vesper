import { useEffect, useRef, useState } from 'react'
import { api, type PluginInfo, type PluginInstall, type PluginOffer } from '../connection/api'
import { Section } from './Settings'

const count = (n: number, word: string): string | null => (n ? `${n} ${word}${n === 1 ? '' : 's'}` : null)

function Installed({ p, busy, onChange }: { p: PluginInfo; busy: boolean; onChange: (action: 'enable' | 'disable' | 'remove') => void }) {
  const [open, setOpen] = useState(false)
  const brings = [count(p.commands.length, 'command'), count(p.skills.length, 'skill'), count(p.agents.length, 'agent'), p.runs.length ? 'runs programs' : null].filter(Boolean).join(' · ')
  return (
    <div className="mcp-row">
      <button type="button" className="mcp-main" onClick={() => setOpen(!open)} aria-expanded={open}>
        <span className={`dot ${p.enabled ? 'ok' : 'off'}`} />
        <strong>{p.name}</strong>
        <span className="dim">{p.version}</span>
        <span className="mcp-status">{p.enabled ? brings : 'Off'}</span>
      </button>
      <button type="button" className="btn sm" disabled={busy} onClick={() => onChange(p.enabled ? 'disable' : 'enable')} aria-label={`Turn ${p.enabled ? 'off' : 'on'} ${p.name}`}>{p.enabled ? 'Turn off' : 'Turn on'}</button>
      <button type="button" className="btn sm" disabled={busy} onClick={() => onChange('remove')} aria-label={`Remove ${p.name}`}>Remove</button>
      {open && (
        <div className="mcp-detail">
          <p className="set-desc">{p.description}</p>
          {p.commands.length + p.skills.length + p.agents.length > 0 && <div className="mcp-tools">{[...p.commands, ...p.skills, ...p.agents.map(a => `@${a}`)].map(c => <code key={c}>{c}</code>)}</div>}
          {p.runs.length > 0 && <Programs runs={p.runs} />}
        </div>
      )}
    </div>
  )
}

function Programs({ runs }: { runs: string[] }) {
  return <pre className="plugin-runs">{runs.join('\n')}</pre>
}

export function PluginsTab() {
  const [installed, setInstalled] = useState<PluginInfo[] | null>(null)
  const [query, setQuery] = useState('')
  const [found, setFound] = useState<{ total: number; plugins: PluginOffer[] } | null>(null)
  const [review, setReview] = useState<(PluginInstall & { id: string }) | null>(null)
  const [busy, setBusy] = useState('')
  const [note, setNote] = useState('')
  const [error, setError] = useState('')
  const question = useRef<HTMLDivElement>(null)

  useEffect(() => { api.plugins().then(setInstalled, e => setError((e as Error).message)) }, [])

  useEffect(() => { // the list that was clicked may be far below the question
    question.current?.scrollIntoView({ block: 'start' })
    question.current?.focus({ preventScroll: true })
  }, [review])

  const run = async (what: string, job: () => Promise<void>): Promise<void> => {
    setBusy(what); setError(''); setNote('')
    try { await job() } catch (e) { setError((e as Error).message) } finally { setBusy('') }
  }
  const search = (): Promise<void> => run('search', async () => setFound(await api.searchPlugins(query)))
  const install = (id: string, digest?: string): Promise<void> => run(id, async () => {
    const result = await api.installPlugin(id, digest)
    if (!result.installed) { setReview({ ...result, id }); return }
    setReview(null)
    setInstalled(await api.plugins())
    setFound(f => f && { ...f, plugins: f.plugins.map(p => (p.id === id ? { ...p, installed: true } : p)) })
    setNote(`Installed ${result.name}. It works from your next message.${result.skipped.length ? ` Vesper does not use these parts yet: ${result.skipped.join(', ')}.` : ''}`)
  })
  const change = (name: string, action: 'enable' | 'disable' | 'remove'): Promise<void> => run(name, async () => {
    setInstalled(await api.changePlugin(action, name))
    if (action === 'remove') setFound(f => f && { ...f, plugins: f.plugins.map(p => (p.name === name ? { ...p, installed: false } : p)) })
  })

  return (
    <>
      {review && (
        <div ref={question} tabIndex={-1} className="plugin-review"><Section title={`Install ${`${review.name} ${review.version}`.trim()}?`} desc="It runs these programs with your rights, or connects to these servers. Install it only if you trust its author.">
          <Programs runs={review.runs} />
          <div className="mcp-actions">
            <button type="button" className="btn" disabled={!!busy} onClick={() => setReview(null)}>Cancel</button>
            <button type="button" className="btn primary" disabled={!!busy} onClick={() => void install(review.id, review.digest)}>{busy ? 'Installing…' : 'Install'}</button>
          </div>
        </Section></div>
      )}
      <Section title="Installed">
        {installed?.length === 0 && <p className="set-desc">No plugins yet.</p>}
        <div className="mcp-list">
          {installed?.map(p => <Installed key={p.name} p={p} busy={!!busy} onChange={a => void change(p.name, a)} />)}
        </div>
      </Section>
      <Section title="Find plugins" desc="Plugins made for Claude Code add commands, skills, agents, hooks and MCP servers, and work with any model here.">
        <form className="plugin-search" onSubmit={e => { e.preventDefault(); void search() }}>
          <input className="input" type="search" value={query} onChange={e => setQuery(e.target.value)} placeholder="review, database, superpowers…" aria-label="Search plugins" />
          <button type="submit" className="btn primary" disabled={!!busy}>{busy === 'search' ? 'Searching…' : 'Search'}</button>
        </form>
        <div role="status">
          {note && <p className="set-desc">{note}</p>}
          {error && <p className="mcp-error">{error}</p>}
        </div>
        {found && (
          <>
            <div className="mcp-list">
              {found.plugins.map(p => (
                <div key={p.id} className="mcp-row plugin-offer">
                  <div className="plugin-text"><strong>{p.name}</strong><span>{p.description}</span></div>
                  <button type="button" className="btn sm" disabled={!!busy || p.installed} onClick={() => void install(p.id)} aria-label={`Install ${p.name}`}>{p.installed ? 'Installed' : busy === p.id ? 'Getting it…' : 'Install'}</button>
                </div>
              ))}
            </div>
            <p className="set-desc">{found.total === 0 ? 'Nothing matches. Try another word.' : found.total > found.plugins.length ? `${found.plugins.length} of ${found.total}. Add a word to narrow it down.` : `${found.total} found.`}</p>
          </>
        )}
      </Section>
    </>
  )
}
