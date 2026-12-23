import { currentBusy, currentChat, folderName, saveSettings, setAgentMode, useStore } from '../store/store'
import { Icon } from '../ui-primitives/Icon'
import { Menu } from '../ui-primitives/Menu'
import { ContextMeter } from '../ui-layout/ContextPanel'
import { FolderMenu, useMenuAt } from '../ui-layout/FolderMenu'
import { useWorkspace } from '../ui-layout/useAround'
import { effortLabel, effortSupport } from '../ui-model-selection/effort'
import type { AgentMode, Thinking } from '../connection/api'

const MODES: [AgentMode, string][] = [['ask', 'Ask first'], ['auto-edit', 'Auto-edit'], ['yolo', 'Full access'], ['plan', 'Plan']]

/** Under the message box: where Vesper works, and with what: folder and branch, model, effort, permissions and context. */
export function ComposerFoot({ picker, onPicker }: { picker: boolean; onPicker: () => void }) {
  const settings = useStore(s => s.server?.settings)
  const providers = useStore(s => s.server?.providers)
  const streaming = useStore(currentBusy)
  const live = useStore(s => currentChat(s)?.liveModel)
  const around = useStore(s => s.around)
  const workspace = useWorkspace()
  const folder = useMenuAt(true)
  const modes = useMenuAt(true)
  const provider = providers?.find(p => p.id === settings?.provider)
  const model = settings?.model || provider?.chat_model || ''
  const switched = live && (live.provider !== settings?.provider || live.model !== model) ? live : null
  const effort = effortSupport(settings?.provider ?? '', model)
  const mode = settings?.agent_mode ?? 'ask'
  const git = around?.git.repo ? around.git : null
  return <div className="composer-foot">
    <div className="foot-place">
      <button type="button" className="chip-btn" title={workspace} {...folder.button}>
        <Icon name="folder" size={14} /><span className="chip-label">{folderName(git?.worktree?.main || workspace) || 'Choose a folder'}</span></button>
      <FolderMenu workspace={workspace} at={folder.at} above onClose={folder.close} />
      {git && <span className="chip-btn still" title={git.branch ? `Branch ${git.branch}` : `Detached at ${git.head}`}>
        <Icon name="branch" size={14} /><span className="chip-label">{git.branch || git.head}</span></span>}
    </div>
    <div className="foot-with">
      <button type="button" className="chip-btn model-chip" onClick={onPicker} aria-haspopup="dialog" aria-expanded={picker}
        title={switched ? (switched.why === 'route'
          ? `Routing picked ${switched.provider} · ${switched.model} for this request. Click to change.`
          : `Switched automatically to ${switched.provider} · ${switched.model} after ${model} hit a limit. Click to change.`)
          : provider ? `${provider.label} · ${model}. Click to change.` : 'Choose a model'}>
        <span className="chip-label">{switched ? `↻ ${switched.model.split('/').pop()}` : provider ? model.split('/').pop() : 'Choose model'}</span>
      </button>
      {effort !== 'unavailable' && <label className="effort-control" title={`${effortLabel[effort]}. ${effort === 'unknown' ? 'You can try a level, but the provider may reject or ignore it.' : 'Changes the global setting for future requests.'}`}>
        <select aria-label={`Reasoning effort: ${effortLabel[effort]}`} value={settings?.thinking ?? 'off'}
          disabled={!settings || streaming}
          onChange={e => void saveSettings({ thinking: e.target.value as Thinking })}>
          <option value="off">Default effort</option><option value="low">Low</option>
          <option value="medium">Medium</option><option value="high">High</option>
        </select>
      </label>}
      <button type="button" className={`chip-btn${mode === 'yolo' ? ' warn' : mode === 'plan' ? ' on' : ''}`} title="What Vesper may do without asking" {...modes.button}>
        <span className="chip-label">{MODES.find(([id]) => id === mode)?.[1]}</span></button>
      {modes.at && <Menu label="Permissions" x={modes.at.x} y={modes.at.y} above onClose={modes.close} sections={[{ items: MODES.map(([id, label]) => ({
        label, checked: id === mode, disabled: streaming && (id === 'plan' || mode === 'plan') && id !== mode, onSelect: () => void setAgentMode(id) })) }]} />}
      <ContextMeter />
    </div>
  </div>
}
