import { useEffect, useState } from 'react'
import { desktopUpdates, toast, type DesktopUpdate } from '../store/store'
import { Icon } from '../ui-primitives/Icon'

const FIRST_LOOK_MS = 20_000          // the app checks GitHub as it starts; read its answer after
const LOOK_EVERY_MS = 10 * 60 * 1000

/** A small card when a newer desktop app is out: install it now, or (when it downloaded by
 *  itself) restart into it. Shown only in the desktop app. */
export function UpdateCard() {
  const [state, setState] = useState<DesktopUpdate | null>(null)
  const [hidden, setHidden] = useState('')
  const [installing, setInstalling] = useState(false)
  useEffect(() => {
    const d = desktopUpdates()
    if (!d) return
    const look = () => { d.updateState?.().then(setState, () => {}) }
    const first = setTimeout(look, FIRST_LOOK_MS)
    const every = setInterval(look, LOOK_EVERY_MS)
    return () => { clearTimeout(first); clearInterval(every) }
  }, [])
  if (!state?.latest || hidden === state.latest) return null

  const install = async () => {
    setInstalling(true)
    const done = await desktopUpdates()?.installUpdate?.().catch(e => ({ ok: false, error: String(e) }))
    if (!done?.ok) {
      setInstalling(false)
      toast(done?.error || 'The update could not be installed.', 'error')
    }
  }
  const busy = installing || state.busy
  return (
    <div className="update-card" role="status">
      <Icon name="spark" size={15} />
      <div>
        <strong>Vesper {state.latest} is out</strong>
        <span>
          {state.blocked ? state.blocked
            : busy ? 'Downloading and checking it…'
            : state.failed ? 'The last try did not install it. Get it from the download page, or try again.'
              : state.ready ? 'It is downloaded and goes in place when you quit.'
                : `You have ${state.current}.`}
        </span>
        <div className="update-actions">
          {(state.blocked || state.failed) && (
            <a className="btn ghost" href="https://github.com/Kernel-Hunter/vesper/releases/latest" target="_blank" rel="noreferrer">Open the download page</a>
          )}
          {!state.blocked && (
            <button type="button" className={`btn ${state.failed ? 'ghost' : 'primary'}`} disabled={busy} onClick={() => void install()}>
              {state.ready ? 'Restart now' : state.failed ? 'Try again' : 'Update and restart'}
            </button>
          )}
          <button type="button" className="btn ghost" disabled={installing} onClick={() => setHidden(state.latest ?? '')}>Later</button>
        </div>
      </div>
    </div>
  )
}
