# Roadmap

Vesper aims to be the most complete free coding agent: the best ideas from every popular
harness in one tool that works with any model. This list is ranked by what users gain for
the work it takes. It was drawn up in November 2026 from the public docs of Claude Code,
Codex, Gemini CLI, OpenCode, Aider, Cline, Kilo Code, Cursor, Windsurf, Zed, Goose, Crush,
Amp, Warp, GitHub Copilot and Continue.

## Done

- **Answers belong to the engine** (0.60.0): reload the window while Vesper works, or on a Mac close it, and the next one shows the answer from its beginning, with the question it waits on. Two windows can follow the same answer, and either can allow, deny, stop or add to it. A question waits up to a day.
- **Your own agents** (0.59.0): Markdown files with a name, a description, tools and instructions, in Vesper's folders, in `.claude/agents` or in a plugin. The agent hands them work, or you name one with `@`. They edit and run commands under the chat's mode and questions, several at once, with one undo for the whole answer. Settings, Your agents makes, edits and switches them.
- **Pictures and text-only models** (0.59.0): a model that refuses pictures gets the rest of the message, and a notice says so, where the answer used to end in an error.
- **Cache-friendly context** (0.44.0): when a conversation nears the model's window, older tool output is cleared in one batch, down to half the window, instead of trimming a little more on every call or summarizing. What the model gets then starts the same way for many turns, so prompt caches keep hitting, and the saved conversation keeps every output. On a local model this is most of the wait: Ollama re-read a 6,200-token conversation in 0.2 s with the same start and 12 s after one early message changed.
- **Updates** (0.43.0): a daily check for a new release; the terminal app installs it when you
  quit (`vesper update` or `/update` at once), the desktop app downloads it, checks its
  checksum and swaps itself in place (macOS, Linux AppImage, Windows installer). On by default;
  `/update auto off` or Settings → Updates turns it off.
- **Check before done** (0.43.0): with `/review on`, a read-only helper checks the turn's diff
  against the request before the agent finishes, once per turn, and hands back what is missing.
- **Fallback that keeps going** (0.43.0): a stand-in model that fails for any reason hands on to
  the next one; models that cannot chat (voice, music, images) stay out of the order; Gemini
  Flash and Gemma count as free on a free key; Gemini tool calls keep their thought signatures.
- **MCP servers** (0.10.1): `~/.vesper/mcp.json` and a project's `.mcp.json`, stdio and
  Streamable HTTP, approval for project servers, approval for tools that change things,
  and `mcp_find` / `mcp_call` instead of dozens of schemas when servers offer many tools.
- **Type while it works** (0.10.1) and **steering** (0.13.0): a message sent during an answer
  joins it before the agent's next step; one that arrives too late goes out when it ends.
- **Test and lint loop** (0.14.0): `/check pytest -q` runs after the agent's edits; failures go
  back to it until they pass or three tries are used.
- **Telegram, rebuilt** (0.23.0): guided setup inside Vesper (paste the token, tap Start, confirm), a login service, one poller at a time, no repeated or late tasks after a restart, a health view in `/telegram`, photos and files, typed yes/no approvals, and every message type checked against Telegram's own parser.
- **Windows fix** (0.23.1): the one-bot-at-a-time lock now works on Windows too, so two bots on one token can no longer fight over messages.
- **Telegram in the terminal** (0.24.0): what the bot does on Telegram shows live in any open Vesper terminal, above the prompt, and in `vesper telegram watch`. The status names whoever is paired.
- **Bot folder kept** (0.24.1): the bot's folder is saved once, so restarting it from another folder no longer moves it. `/cd` in the chat or a new setup changes it.
- **Readable on any background** (0.24.2): Vesper asks the terminal for its background color, and a theme made for the other kind (dark text on a black terminal) is swapped for one that fits, with a one-line note. `/theme` lists only themes that suit the window. Dim text is brighter in every theme.
- **Git safety net, part one** (0.25.0): `/git auto on` commits each turn's changes (only Vesper's files, the user's identity and hooks, never during a merge or on a detached HEAD); `/undo` takes the commit back. A conversation deleted in another window stops saving instead of printing errors.
- **Daylight on dark terminals** (0.25.1): Daylight keeps its exact colors in a dark terminal; only the text and diff backgrounds change so they stay readable. `/theme daylight` fits either kind of window.
- **Subagents** (0.28.0): a `subagent` tool hands a self-contained question to a helper with a fresh context and read-only tools (files and the web); only its findings come back. Up to four run at once, their steps show live, their tokens count toward the answer, and stopping the answer stops them.
- **Repo map** (0.43.0): the first message carries a ranked outline of the project (about 1,500 tokens): the files most other files use, with their top-level classes and functions, so the agent knows where things are before it searches. Built in milliseconds without a parser; `"repo_map": false` in config.json turns it off.
- **Images from tools** (0.43.0): `read_file` on a PNG, JPEG, GIF or WebP and the browser's new `screenshot` action show the image to models that read images, once, in the next step; the saved conversation keeps a note instead of the image.
- **`vesper doctor`** (0.50.0): checks the model, keys, sandbox, MCP servers, hooks and plugins, and prints how to fix each problem. It explains why Ubuntu blocks the command sandbox, and a broken hooks file is no longer ignored without a word.
- **Schedules in the app** (0.54.0): Settings → Schedules adds, changes, pauses and runs tasks at set times and opens their chats. The open app starts what is due itself, so schedules work on Windows and in an AppImage too.
- **`@` finds files** (0.54.0): type `@` and a few letters in the app or the terminal and pick from the files of the whole project.
- **A calmer window** (0.58.0): a flat side panel, a line under the message box for folder, branch, model, effort, permissions and context, a card with the files an answer edited, and a choice of when older messages are summarized ("Auto-compact at", `/context 200k`).
- **Context, counted** (0.57.0): the context panel and `/context` show the provider's own token count, the model's real window from the provider's list, and every part that takes room; a ring beside the message box shows it at a glance.
- **Revert one block** (0.56.0): the review pane puts back one block of a file's diff and keeps the others; undoing a later message does not bring it back.
- **Undo covers commands** (0.55.0): in a git repository, `/undo`, rewind and checkpoints put back files that a command changed or deleted. In the app the named file is now really attached; before, only pages and code names were.
- **A true panel and a calm sidebar** (0.53.0): the panel beside a chat shows what git sees, with commit, push, pull request and CI checks, running commands with Stop, instructions, memory and tool servers; the sidebar groups and sorts chats in one place. Panels, menus, folds, lists and messages in the corner all move the way the sidebar slides.
- **Waiting for a limit to reset** (0.53.0): when no model can take over, the turn goes on by itself once the limit ends.
- **GitHub Action** (0.53.0): reviews pull requests and answers `@vesper`, read-only, with your own key.
- **`--schema`** (0.51.0): a one-shot answer as JSON that matches a JSON Schema.
- **`/goal`** (0.51.0): Vesper works on until a separate look at the project says the goal is reached.
- **Dropped connections** (0.51.0): a lost connection or a provider that is down is tried again four times, and Vesper says so.
- **The agent asks** (0.51.0): one question with options, answered with a click, a number or your own words, in the terminal, the app, Telegram and editors.
- **Instructions everywhere** (0.50.0): your own `~/.vesper/AGENTS.md`, one file per folder of a repository, `@file` imports, and searches that follow `.gitignore`.
- **Limits for unattended runs** (0.50.0): `--max-turns`, `--max-time` and `--max-cost` stop a one-shot run between two steps and keep its work; an agent that goes in circles is told, then stopped.
- **Your own rules** (0.50.0): `/permissions never git push` and `/permissions ask npm publish`, for commands, files, sites and MCP servers, count in every mode. `cd web && npm test` no longer asks when each part is allowed.
- **Everyday commands** (0.50.0): `/copy`, `/diff`, `/context`, `/btw`, `/fork`, `/init`, `/sound`, `/compact` with what to keep, and Ctrl+G for your editor.
- **Keys stay with Vesper** (0.50.0): commands, hooks and MCP servers no longer inherit the API keys saved in `~/.vesper/.env`, the sandbox cannot read that file, and a key in any tool output is blanked before the model sees it.
- **Claude Code plugins** (0.49.0): `vesper plugin`, `/plugin` and Settings, Plugins install plugins from the official marketplace, any other, a repository or a folder. Commands, skills, hooks (with `SessionStart`, `if` filters and JSON answers) and MCP servers work; what a plugin runs is shown and approved first.
- **A general agent again** (0.42.0): the class-project limits from 0.40 to 0.41.1 are gone: no software-only refusals, no `/search`-only web. The agent has `web_search` and `web_fetch` again and the browser opens any site (it asks per site). LangSearch stays as a search backend when `LANGSEARCH_API_KEY` is set.
- **Sandboxed commands** (0.39.0): in `auto-edit` mode a command no rule covers runs without asking inside Seatbelt (macOS) or bubblewrap (Linux): writes only in the project and temp folders, no internet, servers on localhost still reachable. A command that fails there can be run outside after a yes.
- **Scheduled recipes** (0.38.0): `vesper schedule add NAME --at "weekdays 09:00"` (or `--every 2h`) runs a saved prompt in a folder on a schedule through one login job (launchd or a systemd user timer). Each run is saved as a conversation; a missed run happens once on waking; runs default to `ask` mode, where nothing is changed without an allow rule.
- **Browser tool** (0.37.0): a `browser` tool opens a page in a headless Chrome, Chromium, Edge or Brave (or one Playwright downloaded), lists the page's text and numbered controls, clicks, types and goes back, and reports uncaught errors, console errors and failed requests, so Vesper can check a web app it is building. It asks per site, only reads in plan mode, and closes the browser after five idle minutes.
- **Vim mode and keybindings** (0.36.0): `/vim` turns on vi editing in the terminal prompt and keeps it, with NORMAL or INSERT in the toolbar; `~/.vesper/keybindings.json` rebinds the prompt's actions (mode cycle, history, transcript view, new line, clear) and `/keys` lists them.
- **URL and symbol mentions** (0.35.0): `@https://...` attaches the page as text and `@Name` (or `@Class.method`) the definition found in the project's source files, in the terminal, the desktop app and over ACP. A name with no definition is left alone, so mentioning people still works.
- **Editor MCP servers** (0.34.0): over ACP, the stdio and HTTP MCP servers an editor passes in `session/new` start for that session, next to Vesper's own.
- **Checkpoint timeline** (0.33.0): `/checkpoints` and the Timeline tab of the desktop review pane list every message that changed files, with the files and line counts, and put the files back as they were before any of them while keeping the conversation.
- **Session export** (0.32.0): `/export`, `vesper sessions export` and Export in the desktop app's conversation menu save a conversation as Markdown or as a single HTML page with no scripts, with each step folded and its output cut short.
- **Editor agent over ACP** (0.31.0): `vesper acp` runs Vesper as the agent inside editors that speak the Agent Client Protocol, such as Zed: streamed answers and reasoning, every step with its diff, the task list as a plan, approvals as the editor's permission prompts, the four modes, custom commands, attached files and images, and saved sessions the editor can reopen.
- **Memory across sessions** (0.30.0): a `remember` tool keeps notes about the project or the user in `~/.vesper/memory/` (asking first, like an edit); every conversation starts with them, and `/memory` lists and forgets them.
- **Hooks** (0.29.0): `PreToolUse`, `PostToolUse`, `UserPromptSubmit` and `Stop` commands in `~/.vesper/hooks.json` or a project's `.vesper/hooks.json`, in Claude Code's format with its tool names accepted. Exit code 2 blocks or sends feedback; a project's file runs only once approved with `/hooks approve`, and the agent must ask to write either file. The installers no longer use the GitHub API, which refused them on shared networks.
- **Helpers never wait** (0.28.1): a helper that would need the user's approval to fetch a page reports the address instead, since its steps have no approval card in the app; helper progress shows under the helper's step in the desktop app.
- **Diagnostics after edits** (0.27.0): after `write_file` or `edit_file`, the errors the edit introduced come back from the project's language server (basedpyright/pyright, TypeScript 7 or typescript-language-server, gopls, clangd), with errors that were already there left out. Servers already installed only; `/diagnostics` shows and toggles it.
- **Git safety net, part two** (0.26.0): `/git worktree` gives a chat its own git worktree on a `vesper/` branch, so parallel chats in one repository never edit the same files; `/git merge` brings it back only when that is safe, `/git discard` asks before throwing it away. The desktop app has the same buttons, and shows which commit each answer made.
- **Telegram and easy history** (0.22.0): `vesper telegram` puts Vesper in a Telegram chat, with every step, diff and approval shown live; in the terminal, Ctrl+R or `/resume` opens a searchable list of past conversations, recent ones show at start, and resuming replays the conversation on screen.
- **Terminal polish** (0.21.0): solid lit wordmark with a few stars, your messages on a tinted band, a star marking each reply, keys drawn as keycaps, `/help` grouped by topic.
- **Terminal redesign** (0.20.0): a gradient wordmark, eight themes (`/theme`), a status bar with a context meter and git branch, diffs with line numbers and tinted lines, a twinkling spinner with a moving shimmer, and code blocks marked by a thin bar.
- **Automatic model switching** (0.19.0): when a model runs out of credits or hits a limit, the turn goes on with the next one: paid models first, then free models best first, then a local one (`/fallback`).
- **Pick up where you left off** (0.18.0): the app reopens the last conversation and unsent drafts, asks before quitting mid-answer, offers Continue for answers cut off by a quit or crash; incremental saving and windowed drawing for very long sessions.
- **Interface polish and studio themes** (0.17.0): depth, motion and quieter sidebar; Dusk, Graphite and Carbon themes; text size, density, width, font and message style settings.
- **Small model** (0.16.0): titles and summaries on a cheaper model you pick (`/small`).
- **Review pane** (0.15.0): every file the chat changed with its diff against the first copy,
  comments on a line that go into the next message, and revert per file.
- **Cost of each answer** (0.10.1) at list prices, and the chat's total.
- **Custom commands and skills** (0.10.1), in the `.claude/commands` and `SKILL.md` formats.
- **Notifications** (0.10.1) when an answer ends or waits for approval in the background.
- **Notifications that find you** (0.61.0): also with every window closed, not for the chat you are looking at, gone once
  you answered, and a click opens the right conversation. The app's icon shows how many chats wait.
- **Fewer tokens** (0.62.0): Claude through OpenRouter is cached, every chat has its own cache key, old tool output and file text are left out once the cache is gone, task updates ride along with real work, long skill lists have a budget, and the cost shown counts cached tokens at their own price. A chat of six file rewrites with breaks in between: 883,000 tokens before, 445,000 after.
- **From change to pull request** (0.63.0): commit the files you choose, make a branch and open a pull request from the
  side panel, with the text written by the small model when you ask for it. Review changes also shows what others changed.
- **JSON mode** (0.11.0): `vesper --json "task"` streams events for scripts and CI.
- **Quiet conversation view** (0.11.0): tool calls in a row fold into one line ("Read 3 files,
  edited a file +12 −3") that opens to show each step, a slimmer message box, and lines
  added and removed per file in the Environment panel.
- **New start screen and answers** (0.12.0): quick starts on the start screen, answers without an avatar column, and code blocks with syntax colors, the language and
  a Copy button.
- **Background commands** (0.10.1): dev servers and watchers keep running; the agent reads
  their new output and stops them.

## Next, in order

From a study in December 2026 of the docs, changelogs and issue trackers of about 40 agents:
Claude Code, Codex, Gemini CLI, Copilot, Qwen Code, Kimi, Vibe, OpenCode, Crush, Goose, Aider,
Pi, Amp, Droid, Cline, Kilo Code, Cursor, Zed, Antigravity, Kiro, Warp, Junie, Augment, Devin,
OpenHands, Jules, Replit, Manus and others. Ranked by what users gain for the work it takes.

**1. Work that runs without you.** Schedules in the app, and a status line you can set.

**2. Review and undo.** Review of a branch or pull request on request; commit, push and open a pull request from the app.

**3. The desktop app.** The `@` picker, a live preview where you click an element and say what to
change, a terminal, setup scripts for worktrees, the same request on several models with the best one kept.

**4. Reach.** Signing in to hosted MCP servers, a model and MCP tools of their own for agents, definitions and references from the language server, registries the sandbox may reach,
helpers that edit in their own worktree, a status line of your own, typing while it works in the
terminal.
