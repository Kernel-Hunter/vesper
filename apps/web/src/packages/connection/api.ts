import type { Catalog } from '../ui-model-selection/catalog'
import { SSEParser, type SSEEvent } from './sse'

export interface Provider {
  id: string
  label: string
  local: boolean
  key_url: string
  needs_key: boolean
  has_key: boolean
  /** How many keys are set (the main one plus extras used in rotation). */
  key_count?: number
  chat_model: string
  suggestions: string[]
}

export interface Settings {
  provider: string
  model: string
  workspace: string
  agent_mode: AgentMode
  thinking: Thinking
  small_provider: string
  small_model: string
  /** Total tokens at which older turns are summarized; 0: when the model's window asks for it. */
  compact_at: number
}

/** One model in the automatic switching order. */
export interface FallbackEntry {
  provider: string
  model: string
  label?: string
  /** True for a free model, false for a paid one, null when unknown (your own order). */
  free?: boolean | null
  why?: string
}

export interface FallbackState {
  enabled: boolean
  /** Pick the model per request (strongest for hard work, fast for quick asks). */
  routing?: boolean
  /** Your saved order, or null for the automatic one. */
  chain: FallbackEntry[] | null
  /** The order in use, when asked for (reading every model list takes a few seconds). */
  order: FallbackEntry[] | null
}

/** The newest release (from the engine, checked at most once a day) and the update setting. */
export interface UpdateInfo {
  auto: boolean
  current: string
  latest: string | null
  available: boolean
}

/** A message from the makers of Vesper, already chosen for this version and system. */
export interface Announcement {
  id: string
  title: string
  text: string
  url?: string
  link?: string
}

export type AgentMode = 'ask' | 'auto-edit' | 'yolo' | 'plan'
export type Thinking = 'off' | 'low' | 'medium' | 'high'

export interface ApprovalRequest {
  id: string
  kind: 'edit' | 'run' | 'web' | 'mcp' | 'question'
  /** A question of the agent's: what it asks, the choices (possibly none), and whether several may be picked. */
  question?: string
  options?: string[]
  multiple?: boolean
  /** MCP: which server and tool, and the arguments as indented JSON. */
  server?: string
  mcp_tool?: string
  args?: string
  tool: string
  path?: string
  diff?: string
  command?: string
  cwd?: string
  url?: string
  host?: string
  /** What "always allow" would save: a command prefix or a web host. Null: this exact command, this chat. */
  rule?: string | null
  /** Risky enough to need a yes every time: no "always allow". */
  strict?: boolean
  /** One of the user's agents asks, from this step (a tool call's id). */
  agent?: string
  call?: string
  /** The agent's own tool call that asks: one reply may call the same tool twice. */
  step?: string
}

/** For a question any text is an answer; '' skips it. */
export type ApprovalAnswer = 'yes' | 'always' | 'no' | (string & {})

export interface McpServer {
  name: string
  scope: 'user' | 'project' | 'plugin' | 'plugin'
  file: string
  status: 'ready' | 'starting' | 'failed' | 'stopped' | 'needs approval' | 'not started'
  error: string | null
  tools: string[]
  transport: 'stdio' | 'http'
}

export interface McpState {
  servers: McpServer[]
  problems: string[]
  config_path: string
  config: string
  folder: string
}

export interface ServerState {
  providers: Provider[]
  custom_base_url: string
  settings: Settings
  version: string
  /** The user's home folder: where the agent starts when no folder is open. */
  home: string
}

/** An image pasted or dropped into the composer, sent with the next message. */
export interface ImageUpload {
  name: string
  mime: string
  data: string
}

/** A conversation saved in the session database (terminal and desktop write to the same one). */
export interface SavedSession {
  id: string
  title: string
  cwd: string
  /** The project's own folder, also for a chat in a separate copy of it. */
  project?: string
  provider: string
  model: string
  source: 'terminal' | 'print' | 'desktop'
  created_at: number
  updated_at: number
  messages?: number
  pinned: number
  archived: number
  unread: number
  completed: number
  section: string
  position: number
  working?: boolean
  /** Its running answer waits for the user. */
  asks?: boolean
}

export type SidebarChanges = Partial<{ pinned: boolean; archived: boolean; unread: boolean; completed: boolean; section: string; position: number }>

export type TurnPart =
  | { type: 'reasoning'; text: string }
  | { type: 'text'; text: string }
  | { type: 'tool'; id: string; name: string; args: Record<string, unknown>; output: string | null; ok: boolean | null }

/** Messages with nothing left to undo: whether all the file changes of their answer were put back. */
export type Undone = Record<string, boolean>

export type Turn = { role: 'user'; text: string; attachments?: string[]; turn?: string } | { role: 'assistant'; parts: TurnPart[]; undone?: boolean | 'partly'; /** A finished plan. */ plan?: boolean }

/** One line of the agent's task list. */
export interface Task {
  text: string
  status: 'pending' | 'active' | 'done'
}

/** Commands and web sites that run without asking. */
export interface Permissions {
  commands: string[]
  hosts: string[]
  safe: string[]
  deny?: string[]
  ask?: string[]
}

export type ContextPart = 'system' | 'instructions' | 'memory' | 'skills' | 'agents' | 'repo_map' | 'tools' | 'mcp_tools' | 'conversation' | 'tool_results' | 'summary'

export interface ContextReport {
  used: number
  window: number
  /** Where the size comes from: the provider's list or its documentation, the local server, a setting, or nowhere. */
  window_source: 'listed' | 'documented' | 'reported' | 'requested' | 'assumed'
  /** `used` is the provider's own count, not an estimate from the text. */
  exact: boolean
  provider: string
  model: string
  history: number
  history_budget: number
  /** The total at which older turns are summarized, whether the user chose it, and what it is without a choice. */
  compact_at: number
  limited: boolean
  compact_auto: number
  /** Room left before older turns are summarized, and the part of the window kept for the answer. */
  free: number
  reserved: number
  breakdown: Record<ContextPart, number>
}

export interface Usage {
  input: number
  output: number
  cached?: number
  context: number
  seconds: number
  tools: number
  estimated?: boolean
  /** Dollars at list prices for this turn, and for the chat so far; null when the price is unknown. */
  cost?: number | null
  total_cost?: number | null
  context_report?: ContextReport
  last_call?: { input: number; output: number; estimated: boolean } | null
}

export interface ChangedFile { path: string; status: 'added' | 'modified' | 'deleted'; add: number; del: number; diff: string; binary: boolean }
export interface Checkpoint { turn: string; text: string; time: number; files: Omit<ChangedFile, 'diff' | 'binary'>[] }
export interface CheckState { folder: string; command: string; suggestion: string }
export interface GitFile { path: string; status: 'added' | 'modified' | 'deleted'; add: number | null; del: number | null; committed?: boolean; secret?: boolean }
/** Git beside a chat. `changes` is what differs from the last commit, whoever changed it (in a separate copy: from
 *  the branch it started on). `lost` is [uncommitted files, unmerged commits], `own` the commits the default branch does not have. */
export interface GitState {
  repo: string | null
  branch: string
  head: string
  upstream: boolean
  ahead: number
  behind: number
  remote: boolean
  web: string
  default_branch: string
  own: number
  subject: string
  auto: boolean
  blocked: string | null
  changes: { files: GitFile[]; count: number; add: number; del: number; uncommitted: number; failed: boolean }
  worktree: { branch: string; base: string; main: string; lost: [number, number] } | null
}
/** What the fixed parts of the context are made of. */
export type ContextItems = Record<'instructions' | 'memory' | 'skills' | 'agents' | 'mcp_tools' | 'tools', { name: string; chars: number }[]>

export interface Surroundings {
  folder: string
  exists: boolean
  instructions: { name: string; path: string; scope: 'you' | 'project' }[]
  notes: { scope: 'user' | 'project'; text: string }[]
  servers: { name: string; status: string }[]
  git: GitState | { repo: null }
  running: { number: number; command: string; seconds: number }[]
}
export interface PullRequest {
  number: number; title: string; url: string; state: 'open' | 'draft' | 'merged' | 'closed'
  checks: { pass: number; fail: number; pending: number }
}
export type GitAction = 'auto_on' | 'auto_off' | 'worktree' | 'merge' | 'discard' | 'commit' | 'push' | 'branch' | 'pull'
/** What an action needs besides its name: the files of a commit (all when left out), the text and state of a pull
 *  request, and the folder the user sees, so that nothing is done in another. */
export interface GitDetails { files?: string[]; body?: string; draft?: boolean; folder?: string }
export interface GitResult { message: string; notes?: string[]; cwd?: string; url?: string }

export type StreamEvent =
  | { event: 'token'; data: { text: string } }
  | { event: 'error'; data: { message: string } }
  | { event: 'attached'; data: { names: string[]; problems: string[] } }
  | { event: 'session'; data: { id: string; cwd: string } }
  /** First event for a window that joins a running answer: what was asked. Everything said so far follows, then 'live'. */
  | { event: 'running'; data: { question: string; attachments: string[]; turn: string; plan: boolean } }
  | { event: 'live'; data: Record<string, never> }
  | { event: 'turn'; data: { id: string } }
  | { event: 'saved'; data: { id: string; updated_at: number } }
  | { event: 'reasoning'; data: { text: string } }
  | { event: 'tool_draft'; data: { name: string; chars: number } }
  | { event: 'tool_start'; data: { id: string | null; name: string; args: Record<string, unknown> } }
  | { event: 'tool_end'; data: { id: string | null; name: string; output: string; ok: boolean; ms?: number | null } }
  | { event: 'output'; data: { line: string; call?: string; step?: string } }
  | { event: 'auto'; data: { kind: 'edit' | 'run' | 'web'; tool: string; path?: string; diff?: string; agent?: string; call?: string; step?: string } }
  | { event: 'tasks'; data: { items: Task[] } }
  | { event: 'commit'; data: { sha: string; message: string; files: string[]; skipped: string[]; error: string } }
  | { event: 'usage'; data: Usage }
  /** After every model call of a running answer. */
  | { event: 'context'; data: ContextReport }
  | { event: 'cwd'; data: { path: string } }
  | { event: 'notice'; data: { text: string; about?: string } }
  /** The model starts its step again after a failure: this text, already streamed, is void. */
  | { event: 'retract'; data: { text: string } }
  | { event: 'approval'; data: ApprovalRequest }
  | { event: 'approval_done'; data: { id: string; answer: ApprovalAnswer; timeout?: boolean } }
  | { event: 'stopped'; data: Record<string, never> }
  | { event: 'steer'; data: { id: string; texts: string[] } }
  | { event: 'unsteered'; data: { texts: string[] } }
  | { event: 'title'; data: { title: string } }
  | { event: 'model'; data: { provider: string; model: string; why?: 'limit' | 'route' } }
  | { event: 'done'; data: Record<string, never> }

/** Token from the URL hash (#token=...), kept for the session and removed from the address bar. */
const TOKEN = (() => {
  const match = location.hash.match(/token=([A-Za-z0-9_\-]+)/)
  try {
    if (match?.[1]) {
      sessionStorage.setItem('vesper.token', match[1])
      history.replaceState(null, '', location.pathname + location.search)
    }
    return sessionStorage.getItem('vesper.token') ?? match?.[1] ?? ''
  } catch {
    return match?.[1] ?? ''
  }
})()

export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message)
  }
}

async function request(path: string, init: RequestInit & { json?: unknown } = {}): Promise<Response> {
  const headers = new Headers(init.headers)
  headers.set('X-Token', TOKEN)
  let body = init.body
  if (init.json !== undefined) {
    headers.set('Content-Type', 'application/json')
    body = JSON.stringify(init.json)
  }
  const res = await fetch(path, { ...init, headers, body, cache: 'no-store' })
  if (!res.ok) {
    let message = res.statusText || `Request failed (${res.status})`
    try {
      const detail = (await res.json() as { detail?: unknown }).detail
      if (typeof detail === 'string') message = detail
      else if (Array.isArray(detail)) message = detail.map(d => (d as { msg?: string }).msg ?? String(d)).join('; ')
    } catch { /* body was not JSON */ }
    throw new ApiError(message, res.status)
  }
  return res
}

export interface DictationProgress {
  phase: 'idle' | 'loading' | 'transcribing'
  downloaded: number
  total: number
}

export interface LabStatus {
  id: string; name: string; installed: boolean; skill: boolean
  tools: Record<string, boolean>; tools_ok: number; tools_total: number
  wordlists: Record<string, boolean>; wordlists_ok: number; wordlists_total: number
  docker_image: boolean | null; os: string
}
export interface LabInfo {
  id: string; name: string; tagline?: string; description?: string; authorization?: string
  status: LabStatus | null
}

export interface LocalMachine { ram_gb: number; vram_gb: number; os: string; arch: string; has_engine: boolean }
export interface LocalModelInfo {
  id: string; name: string; summary?: string; download_gb: number; ctx: number; installed: boolean
  recommended?: boolean
  compat: { status: 'good' | 'tight' | 'no' | 'unknown'; fits: boolean | null; reason: string }
}

export interface PluginInfo {
  name: string; version: string; enabled: boolean; origin: string; description: string
  commands: string[]; skills: string[]; agents: string[]; runs: string[]
}
/** A helper with its own instructions and tools, from a file. `commands`: the only ones it may run; null for any. */
export interface OwnAgent {
  name: string; description: string; scope: 'project' | 'user' | 'plugin'; path: string; text: string
  tools: string[]; commands: string[] | null; changes: boolean; ignored: string[]; on: boolean
}
/** `at`: the hit is a definition of that name, found there, and not a file; with `agent`, one of the user's agents and what it is for. */
export interface FileHit { path: string; folder: boolean; mention: string; at?: string; agent?: boolean }
export interface ScheduleFields { prompt: string; folder: string; when: string; mode: string }
export interface Schedule extends ScheduleFields {
  name: string; next: string; next_at: number | null; paused: boolean; running: boolean; model: string | null
  result: { ok: boolean; at: number; seconds?: number; session?: string | null; error?: string | null; text?: string } | null
}
export interface ScheduleState { schedules: Schedule[]; background: boolean; note: string | null }
export interface PluginOffer { id: string; name: string; description: string; installed: boolean }
export interface PluginInstall { installed: boolean; name: string; version: string; runs: string[]; skipped: string[]; digest: string }

export const api = {
  plugins: async (): Promise<PluginInfo[]> => ((await (await request('/api/plugins')).json()) as { plugins: PluginInfo[] }).plugins,
  searchPlugins: async (q: string): Promise<{ total: number; plugins: PluginOffer[] }> =>
    (await request(`/api/plugins/search?q=${encodeURIComponent(q)}`)).json(),
  /** Without the digest of what the user saw, a plugin that runs programs is only described. */
  installPlugin: async (name: string, digest?: string): Promise<PluginInstall> =>
    (await request('/api/plugins', { method: 'POST', body: JSON.stringify({ action: 'install', name, digest }), headers: { 'Content-Type': 'application/json' } })).json(),
  changePlugin: async (action: 'enable' | 'disable' | 'remove', name: string): Promise<PluginInfo[]> =>
    ((await (await request('/api/plugins', { method: 'POST', body: JSON.stringify({ action, name }), headers: { 'Content-Type': 'application/json' } })).json()) as { plugins: PluginInfo[] }).plugins,
  dictationProgress: async (): Promise<DictationProgress> => (await request('/api/dictation/progress')).json(),
  labs: async (): Promise<LabInfo[]> => ((await (await request('/api/labs')).json()) as { labs: LabInfo[] }).labs,
  localModels: async (): Promise<{ machine: LocalMachine; models: LocalModelInfo[] }> =>
    (await request('/api/local-models')).json(),
  installLocalModel: async (id: string, onEvent: (e: SSEEvent) => void, signal?: AbortSignal): Promise<void> => {
    const res = await request(`/api/local-models/${encodeURIComponent(id)}/install`, { method: 'POST', signal })
    if (!res.body) throw new ApiError('No response stream', 0)
    const reader = res.body.getReader()
    const decoder = new TextDecoder()
    const parser = new SSEParser()
    for (;;) {
      const { value, done } = await reader.read()
      if (done) break
      for (const e of parser.push(decoder.decode(value, { stream: true }))) onEvent(e)
    }
    for (const e of parser.push(decoder.decode() + '\n\n')) onEvent(e)
  },
  installLocalEngine: async (onEvent: (e: SSEEvent) => void, signal?: AbortSignal): Promise<void> => {
    const res = await request('/api/local-engine/install', { method: 'POST', signal })
    if (!res.body) throw new ApiError('No response stream', 0)
    const reader = res.body.getReader()
    const decoder = new TextDecoder()
    const parser = new SSEParser()
    for (;;) {
      const { value, done } = await reader.read()
      if (done) break
      for (const e of parser.push(decoder.decode(value, { stream: true }))) onEvent(e)
    }
    for (const e of parser.push(decoder.decode() + '\n\n')) onEvent(e)
  },
  uninstallLab: async (id: string): Promise<{ ok: boolean; message: string }> =>
    (await request(`/api/labs/${encodeURIComponent(id)}/uninstall`, { method: 'POST' })).json(),
  installLab: async (
    id: string,
    opts: { docker?: boolean; large?: boolean },
    onEvent: (e: SSEEvent) => void,
    signal?: AbortSignal,
  ): Promise<void> => {
    const q = `?docker=${opts.docker ? 1 : 0}&large=${opts.large === false ? 0 : 1}`
    const res = await request(`/api/labs/${encodeURIComponent(id)}/install${q}`, { method: 'POST', signal })
    if (!res.body) throw new ApiError('No response stream', 0)
    const reader = res.body.getReader()
    const decoder = new TextDecoder()
    const parser = new SSEParser()
    for (;;) {
      const { value, done } = await reader.read()
      if (done) break
      for (const e of parser.push(decoder.decode(value, { stream: true }))) onEvent(e)
    }
    for (const e of parser.push(decoder.decode() + '\n\n')) onEvent(e)
  },
  transcribe: async (audio: Blob): Promise<string> =>
    ((await (await request('/api/dictation', { method: 'POST', body: audio, headers: { 'Content-Type': 'application/octet-stream' } })).json()) as { text: string }).text,
  state: async (): Promise<ServerState> => (await request('/api/state')).json(),
  settings: async (values: Record<string, unknown>): Promise<ServerState> =>
    (await request('/api/settings', { method: 'POST', json: values })).json(),
  models: async (provider: string): Promise<Catalog> =>
    (await request(`/api/models?provider=${encodeURIComponent(provider)}`)).json(),
  approve: async (id: string, answer: ApprovalAnswer): Promise<void> => {
    await request('/api/approve', { method: 'POST', json: { id, answer } })
  },
  forgetChat: async (chatId: string): Promise<void> => {
    await request(`/api/chats/${encodeURIComponent(chatId)}`, { method: 'DELETE' })
  },
  sessions: async (query = ''): Promise<SavedSession[]> =>
    ((await (await request(`/api/sessions?limit=200${query ? `&q=${encodeURIComponent(query)}` : ''}`)).json()) as { sessions: SavedSession[] }).sessions,
  session: async (id: string): Promise<SavedSession & { turns: Turn[]; context_report?: ContextReport; last_usage?: Usage | null; cut_off?: boolean }> =>
    (await request(`/api/sessions/${encodeURIComponent(id)}`)).json(),
  deleteSession: async (id: string): Promise<void> => {
    await request(`/api/sessions/${encodeURIComponent(id)}`, { method: 'DELETE' })
  },
  exportSession: async (id: string, format: 'md' | 'html'): Promise<{ name: string; text: string }> =>
    (await request(`/api/sessions/${encodeURIComponent(id)}/export?format=${format}`)).json(),
  renameSession: async (id: string, title: string): Promise<void> => {
    await request(`/api/sessions/${encodeURIComponent(id)}/rename`, { method: 'POST', json: { title } })
  },
  sidebarSession: async (id: string, changes: SidebarChanges): Promise<void> => {
    await request(`/api/sessions/${encodeURIComponent(id)}/sidebar`, { method: 'POST', json: changes })
  },
  forkSession: async (id: string): Promise<string> =>
    ((await (await request(`/api/sessions/${encodeURIComponent(id)}/fork`, { method: 'POST' })).json()) as { id: string }).id,
  /** Stops a running answer in the engine (ends its command, refuses further tools). */
  /** The check command (tests or lint after edits) of a folder, and a guess from its files. */
  check: async (folder: string): Promise<CheckState> =>
    (await (await request(`/api/check?folder=${encodeURIComponent(folder)}`)).json()) as CheckState,
  setCheck: async (folder: string, command: string): Promise<CheckState> =>
    (await (await request('/api/check', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ folder, command }),
    })).json()) as CheckState,
  /** Adds a message to the running answer of a chat; false when nothing is running there. */
  steerChat: async (chatId: string, text: string): Promise<boolean> =>
    ((await (await request(`/api/chats/${encodeURIComponent(chatId)}/steer`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text }),
    })).json()) as { accepted: boolean }).accepted,
  stopChat: async (chatId: string): Promise<boolean> =>
    ((await (await request(`/api/chats/${encodeURIComponent(chatId)}/stop`, { method: 'POST' })).json()) as { stopped: boolean }).stopped,
  /** Forgets one of the user's messages and everything after it; `files` also puts back files changed since. */
  rewindChat: async (chatId: string, sessionId: string | undefined, fromEnd: number, text: string, files: boolean, turn?: string):
    Promise<{ text: string; restored: string[]; files_known: boolean; note?: string }> =>
    (await request(`/api/chats/${encodeURIComponent(chatId)}/rewind`, {
      method: 'POST', json: { session_id: sessionId, from_end: fromEnd, text, files, turn },
    })).json(),
  /** Every file a chat changed, with a diff against what it held before (the review pane). */
  changes: async (chatId: string, sessionId?: string): Promise<ChangedFile[]> =>
    ((await (await request(`/api/chats/${encodeURIComponent(chatId)}/changes${sessionId ? `?session_id=${encodeURIComponent(sessionId)}` : ''}`)).json()) as { files: ChangedFile[] }).files,
  checkpoints: async (chatId: string, sessionId?: string): Promise<Checkpoint[]> =>
    ((await (await request(`/api/chats/${encodeURIComponent(chatId)}/checkpoints${sessionId ? `?session_id=${encodeURIComponent(sessionId)}` : ''}`)).json()) as { checkpoints: Checkpoint[] }).checkpoints,
  restoreCheckpoint: async (chatId: string, turn: string, sessionId?: string): Promise<{ restored: string[]; note?: string; undone?: Undone }> =>
    (await (await request(`/api/chats/${encodeURIComponent(chatId)}/checkpoints/restore`, { method: 'POST', json: { turn, session_id: sessionId } })).json()) as { restored: string[]; note?: string; undone?: Undone },
  /** Puts one changed file back, or one block of its diff. `undone`: messages with nothing left to undo. */
  revertFile: async (chatId: string, path: string, sessionId?: string, block?: string): Promise<{ note?: string; undone?: Undone }> =>
    (await (await request(`/api/chats/${encodeURIComponent(chatId)}/changes/revert`, { method: 'POST', json: { path, session_id: sessionId, block } })).json()) as { note?: string; undone?: Undone },
  /** Puts back the files the agent's latest edits changed. */
  undo: async (chatId: string, sessionId?: string): Promise<{ paths: string[]; note?: string; undone?: Undone }> =>
    (await (await request(`/api/chats/${encodeURIComponent(chatId)}/undo`, { method: 'POST', json: { session_id: sessionId } })).json()) as { paths: string[]; note?: string; undone?: Undone },
  surroundings: async (folder: string, chatId = ''): Promise<Surroundings> =>
    (await (await request(`/api/environment?folder=${encodeURIComponent(folder)}&chat_id=${encodeURIComponent(chatId)}`)).json()) as Surroundings,
  contextItems: async (chatId: string, folder: string): Promise<ContextItems> =>
    (await (await request(`/api/context/items?${new URLSearchParams({ chat_id: chatId, folder })}`)).json()) as ContextItems,
  context: async (chatId: string, sessionId: string, folder: string): Promise<ContextReport> =>
    (await (await request(`/api/context?${new URLSearchParams({ chat_id: chatId, session_id: sessionId, folder })}`)).json()) as ContextReport,
  pullRequest: async (folder: string): Promise<PullRequest | null> =>
    ((await (await request(`/api/pull-request?folder=${encodeURIComponent(folder)}`)).json()) as { pull: PullRequest | null }).pull,
  stopJob: async (chatId: string, number: number): Promise<void> => {
    await request(`/api/chats/${encodeURIComponent(chatId)}/jobs/${number}/stop`, { method: 'POST' })
  },
  gitAction: async (chatId: string, sessionId: string | undefined, action: GitAction, name?: string, more: GitDetails = {}): Promise<GitResult> =>
    (await (await request(`/api/chats/${encodeURIComponent(chatId)}/git`, { method: 'POST', json: { session_id: sessionId, action, name, ...more } })).json()) as GitResult,
  /** Every uncommitted change of a folder's repository, whoever made it; in a separate copy, everything since its
   *  branch began. Paths count from the repository. `failed`: git could not say. */
  gitDiff: async (folder: string): Promise<{ files: ChangedFile[]; failed: boolean }> =>
    (await (await request(`/api/git-diff?folder=${encodeURIComponent(folder)}`)).json()) as { files: ChangedFile[]; failed: boolean },
  /** The words for a commit or a pull request, written by the small model. */
  gitMessage: async (folder: string, kind: 'commit' | 'pull', files?: string[]): Promise<{ title: string; body: string }> =>
    (await (await request('/api/git-message', { method: 'POST', json: { folder, kind, files } })).json()) as { title: string; body: string },
  /** Replaces the older turns of a chat with a summary. */
  compact: async (chatId: string, sessionId?: string): Promise<{ compacted: boolean; before: number; context: number; context_report?: ContextReport }> =>
    (await request(`/api/chats/${encodeURIComponent(chatId)}/compact`, { method: 'POST', json: { session_id: sessionId } })).json(),
  schedules: async (): Promise<ScheduleState> => (await request('/api/schedules')).json(),
  changeSchedule: async (action: string, name: string, fields: Partial<ScheduleFields> = {}): Promise<ScheduleState> =>
    (await request('/api/schedules', { method: 'POST', json: { action, name, ...fields } })).json(),
  /** Files and folders that could complete an `@path` typed in a message. */
  files: async (query: string, folder: string): Promise<FileHit[]> =>
    ((await (await request(`/api/files?q=${encodeURIComponent(query)}&folder=${encodeURIComponent(folder)}`)).json()) as { files: FileHit[] }).files,
  /** The project's and the user's own slash commands, and the skills the agent can use. */
  commands: async (): Promise<{ commands: { name: string; description: string; hint: string; scope: string }[]; skills: { name: string; description: string; scope: string }[] }> =>
    (await request('/api/commands')).json(),
  agents: async (folder: string): Promise<OwnAgent[]> =>
    ((await (await request(`/api/agents?folder=${encodeURIComponent(folder)}`)).json()) as { agents: OwnAgent[] }).agents,
  changeAgent: async (folder: string, body: { action: 'switch' | 'save' | 'create'; name: string; on?: boolean; text?: string; description?: string; body?: string; can?: string; scope?: string }): Promise<OwnAgent[]> =>
    ((await (await request('/api/agents', { method: 'POST', json: { folder, ...body } })).json()) as { agents: OwnAgent[] }).agents,
  mcp: async (): Promise<McpState> => (await request('/api/mcp')).json(),
  mcpAction: async (action: 'approve' | 'restart' | 'config', body: { name?: string; text?: string } = {}): Promise<McpState> =>
    (await request(`/api/mcp/${action}`, { method: 'POST', json: body })).json(),
  fallback: async (withOrder = false): Promise<FallbackState> => (await request(`/api/fallback${withOrder ? '?order=1' : ''}`)).json(),
  saveFallback: async (body: { enabled?: boolean; chain?: FallbackEntry[] | null; routing?: boolean }): Promise<FallbackState> =>
    (await request('/api/fallback', { method: 'POST', json: body })).json(),
  update: async (check = false): Promise<UpdateInfo> => (await request(`/api/update${check ? '?check=1' : ''}`)).json(),
  announcements: async (): Promise<Announcement[]> => (await request('/api/announcements')).json().then(r => r.messages),
  closeAnnouncement: async (id: string): Promise<void> => { await request('/api/announcements', { method: 'POST', json: { close: id } }) },
  saveUpdate: async (auto: boolean): Promise<{ auto: boolean }> => (await request('/api/update', { method: 'POST', json: { auto } })).json(),
  permissions: async (): Promise<Permissions> => (await request('/api/permissions')).json(),
  addPermission: async (kind: 'deny' | 'ask', rule: string): Promise<Permissions> =>
    (await request('/api/permissions/add', { method: 'POST', json: { kind, rule } })).json(),
  removePermission: async (kind: 'commands' | 'hosts' | 'deny' | 'ask', rule: string): Promise<Permissions> =>
    (await request('/api/permissions/remove', { method: 'POST', json: { kind, rule } })).json(),

  /** Streams one answer. Calls onEvent for each event; resolves when the stream ends. */
  async chat(
    body: {
      question: string; chat_id: string; session_id?: string; workspace?: string
      attachments?: string[]; images?: ImageUpload[]; retry?: boolean
    },
    onEvent: (e: StreamEvent) => void,
    signal: AbortSignal,
  ): Promise<void> {
    await readAnswer(await request('/api/chat', { method: 'POST', json: body, signal }), onEvent)
  },
  /** The running answer of a conversation, from its beginning. No events when none is running. */
  async follow(chatId: string, sessionId: string, onEvent: (e: StreamEvent) => void, signal: AbortSignal): Promise<void> {
    await readAnswer(await request(`/api/chats/${encodeURIComponent(chatId)}/follow`, { method: 'POST', json: { session_id: sessionId }, signal }), onEvent)
  },
}

async function readAnswer(res: Response, onEvent: (e: StreamEvent) => void): Promise<void> {
  if (!res.body) throw new ApiError('No response stream', 0)
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  const parser = new SSEParser()
  let finished = false
  const emit = (e: unknown): void => {
    const ev = e as StreamEvent
    if (ev.event === 'done') finished = true
    onEvent(ev)
  }
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    for (const e of parser.push(decoder.decode(value, { stream: true }))) emit(e)
  }
  for (const e of parser.push(decoder.decode() + '\n\n')) emit(e)
  if (!finished) throw new ApiError('The answer was cut off because the engine stopped. Try again.', 0)
}
