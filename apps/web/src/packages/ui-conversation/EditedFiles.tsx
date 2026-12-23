import { useState } from 'react'
import { undoChanges } from '../store/store'
import { Presence } from '../ui-primitives/Motion'
import { Icon } from '../ui-primitives/Icon'
import type { EditedFile } from '../ui-layout/changes'

const SHOWN = 3
const review = (): void => { window.dispatchEvent(new Event('vesper:review')) }

/** What an answer changed: each file with a bar for the lines added and removed, and the way back. */
export function EditedFiles({ files, undo }: { files: EditedFile[]; undo: boolean }) {
  const [all, setAll] = useState(false)
  const most = Math.max(1, ...files.map(f => f.add + f.del))
  const sum = (key: 'add' | 'del'): number => files.reduce((n, f) => n + f[key], 0)
  const width = (n: number): number => n ? Math.max(5, Math.round(n / most * 84)) : 0
  const row = (f: EditedFile) => <li key={f.path}><button type="button" title={`${f.path}\n+${f.add} −${f.del}`} onClick={review}>
    <Icon name="code" size={14} /><span className="edited-name">{f.path.split('/').pop()}</span>
    <span className="edited-bar" aria-hidden="true"><i className="add" style={{ width: width(f.add) }} /><i className="del" style={{ width: width(f.del) }} /></span></button></li>
  return <section className="edited" aria-label="Edited files">
    <header><span>Edited {files.length} file{files.length === 1 ? '' : 's'}</span>
      {sum('add') > 0 && <span className="stat-add">+{sum('add').toLocaleString()}</span>}{sum('del') > 0 && <span className="stat-del">−{sum('del').toLocaleString()}</span>}
      <button type="button" onClick={review}>View changes</button>
      {undo && <button type="button" className="edited-undo" title="Undo the file changes of this answer" onClick={() => void undoChanges()}>Undo</button>}</header>
    <ul>{files.slice(0, SHOWN).map(row)}</ul>
    {files.length > SHOWN && <><Presence fold open={all}><ul>{files.slice(SHOWN).map(row)}</ul></Presence>
      <button type="button" className="edited-more" aria-expanded={all} onClick={() => setAll(!all)}>{all ? 'Show fewer' : `Show ${files.length - SHOWN} more`}</button></>}
  </section>
}
