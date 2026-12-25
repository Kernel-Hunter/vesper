# The terminal app

```bash
cd ~/projects/my-app
vesper
```

<img src="images/terminal.gif" alt="The terminal app: Vesper finds why two tests fail, shows the edits, waits for a yes, and /undo puts the file back" width="760">

The first run asks which model to use and, for cloud providers, your API key (typed
hidden and stored only on your computer). Then describe what you want:

```text
❯ explain how this project is organized
❯ the login test fails, find out why and fix it
❯ summarize the PDFs in ./papers
❯ add a --verbose flag to cli.py and update the README
❯ go to ~/projects/api and run its tests
```

Vesper looks around before it answers: it lists folders, reads files, searches the code,
and asks you before it changes a file or runs a command. It starts in the folder where you
ran it and is free to leave: absolute paths and `~` work, and "go to the api project" or
`/cd ../api` moves the whole session there.

While it works you see what it is doing, live: the model's thinking as it is written (for
models that show it), the tool call it is preparing, the output of a running command as it
arrives, and a diff for every edit. Each answer ends with a line such as
`✓ 12s · 3 tool calls · 4.1k in, 320 out · context 18%`.

Press `Ctrl+O` for transcript view. It keeps the thinking on screen in full and shows every
command line and all tool output, where the normal view prints one summary line per step.
`/transcript` prints the whole conversation that way, including earlier turns.

| In a session | |
|---|---|
| `@path` | attach a file, folder or image to your message. A few letters of its name are enough: a list shows what fits, from the whole project. Paths with spaces go in quotes: `@"my notes.pdf"` |
| `@https://...` | attach a web page as text |
| `@Name` | attach the definition of a function, class or type found in the project (`@Parser.run` for a method) |
| `!command` | run a shell command yourself; `!cd folder` moves Vesper too |
| `/agents` | your own agents and what each may do; `/agents off NAME` puts one aside |
| `/cd folder` | go to another folder or project |
| `/new` | start a new conversation (the old one is saved) |
| `/resume`, `/sessions` | go back to an earlier conversation, or list them |
| `/logs` | what the agent did in this conversation (`/logs full` adds arguments and output) |
| `/verbose` or `Ctrl+O` | transcript view: thinking and full tool output while it works |
| `/transcript` | print the whole conversation in detail: thinking, commands, edits, output |
| `/export` | save the conversation as a Markdown file here (`/export html [path]` for a web page) |
| `/btw` | a quick question on the side, answered from the conversation and not added to it |
| `/copy` | copy the last answer; `/copy code` its last code block, `/copy code 2` the second |
| `/diff` | what this conversation changed in your files; `/diff NAME` for one file |
| `/context` | what fills the model's context window: system prompt, instructions, memory, skills, tools, messages, and the room left; `/context 200k` summarizes older turns at that size, `/context auto` lets the model's window decide |
| `/fork` | continue in a copy of the conversation; the original stays as it is |
| `/goal all tests pass` | work on until that is true |
| `/init` | look at the project and write an `AGENTS.md` for it |
| `/sound` | a sound when a long answer ends or Vesper waits for you: `/sound on`, `/sound off` |
| `Ctrl+G` | write the message in your editor (`$VISUAL` or `$EDITOR`) |
| `/status` | model, folder, session id, tokens used and how full the context is |
| `/doctor` | checks the model, keys, sandbox, MCP servers, hooks and plugins, and says how to fix what is wrong |
| `/plan` | plan mode on or off: Vesper reads and proposes a plan, and works after you approve it |
| `/undo` | put files back to how they were before Vesper's last changes |
| `/git` | the git safety net: `/git auto on` commits each turn's changes; `/git worktree` gives this chat its own copy |
| `/rewind` | go back to before one of your messages to change it; can also put files back |
| `/checkpoints` | the files each of your messages changed; `/checkpoints N` puts them back as they were before it |
| `/compact` | replace the older part of the conversation with a summary to free context; `/compact WHAT TO KEEP` steers it |
| `/plugin` | Claude Code plugins: `/plugin search`, `/plugin install NAME`, `/plugin list` |
| `/mcp` | MCP servers, their status and tools; `/mcp approve`, `/mcp restart` |
| `/permissions` | what runs without asking, always asks or is never allowed: `/permissions never git push`, `/permissions ask npm publish`, `/permissions remove N` |
| `/think` | how hard reasoning models think: `off`, `low`, `medium`, `high` |
| `/model`, `/key` | switch provider and model, set the API key |
| `/mode` or `Shift+Tab` | cycle `ask`, `auto-edit`, `yolo`, `plan` |
| `/vim` | vi editing in the message box on or off (the toolbar shows NORMAL or INSERT) |
| `/keys` | the prompt's key bindings; change them in `~/.vesper/keybindings.json` |
| `/app` | open the desktop app |
| `/help`, `/exit` | help, quit (`Ctrl+D` works too) |
| `Ctrl+C` | stop the answer and any command it started |

## Plan, tasks and undo

For a change you want to review first, turn on plan mode with `/plan` (or `Shift+Tab`).
Vesper can still read, search and run read-only commands such as `git status`, but every
edit and every other command is refused. It answers with a numbered plan and asks
`Carry out this plan?`. Say yes and it goes back to the mode you were in and does the work.

On a job with several steps Vesper keeps a task list and updates it as it goes:

```text
  ✔ Read the failing test
  ▸ Fix the date parsing in utils.py
  ☐ Run the tests
```

Before Vesper changes a file it keeps a copy of the old content. `/undo` puts back every
file the last round of edits touched, including files it created, and tells the model on
your next message.

In a git repository this includes files that a command changed: a formatter, a script, an
`rm`, a `git checkout -- .` over your uncommitted work. The first line of the command's result
names them: `exit code 0 [changed: src/app.py, notes.txt]`. A file that changed again after the command is left
alone and named. Undo goes by what changed while the command ran, so a file you saved in your
editor during a long command counts as part of it.

Undo destroys nothing. Whatever it replaces or removes goes to a new folder in `~/.vesper/undone/`
first and stays there for 30 days; so does an old version it could not put back.

Undo does not cover files that git ignores, caches, files that look like secrets (Vesper says so
when a command changes one), links, files over 5 MB, background commands, a command that changed more than 500 files, or a command that moved git itself (a
commit, a checkout of another branch, a stash). In a repository so large that looking at it takes
more than a second, commands are not covered either. What a command did outside the repository, a
database migration for example, stays as it is.

In a git repository, `/git auto on` adds a commit after every turn that changed files, so
each step Vesper takes is its own entry in `git log`. It commits only the files Vesper wrote
in that turn, with your own git name and your hooks; a file you had already changed before
the turn is left out, so your unfinished work never lands in its commit. It does nothing
during a merge or rebase, on a detached HEAD or without a git identity, and says why. A
failing pre-commit hook is reported, not skipped. `/undo` takes the commit back as well,
as long as it is still the latest one. `/git` shows the repository, the setting and the
commits of this conversation; `/git auto off` turns it off. The setting is kept per folder.

To run two conversations on one repository at once, give one of them its own copy:
`/git worktree login fix` makes a git worktree on a new branch (`vesper/login-fix`) under
`~/.vesper/worktrees/` and moves the conversation there, so its edits never touch your
checkout or another chat. Settings and trust carry over from the main folder. When the work
is done, `/git merge` commits what is left, merges the branch into the branch it started
from and removes the copy; it stops if your checkout has uncommitted changes, is on another
branch, or the merge conflicts, and then leaves everything as it was. `/git discard` deletes
the copy and its branch after saying how many changed files and commits would be lost. In
the desktop app the same actions are in the panel beside the chat, under Environment.

`/rewind` goes further back. It lists your last ten messages; pick one and Vesper forgets
it and everything after it, then puts its text back in the prompt so you can change it and
send it again. It asks whether to also put back the files changed since then (this works
for the last 20 messages).

`/checkpoints` shows the same history from the files' side: each of your messages that led
to changes, newest first, with the files it touched and lines added and removed.
`/checkpoints N` puts every file back as it was before message N and keeps the
conversation, so you can try another way without retyping anything; Vesper is told before
your next message. In the desktop app it is the Timeline tab of Review changes, with a
"Restore to before this" button on each message.

## Pick up an earlier conversation

Press **Ctrl+R** at the prompt, or type `/resume`. A list of your conversations opens,
newest first. Type a few words to narrow it down, move with the arrow keys and press
Enter. Vesper then shows the whole conversation again (your messages, its answers and
the steps it took), draws a "you are here" line, and you carry on from there.
The last few conversations are also listed each time Vesper starts, so the one you want
is often already on screen. You can ask Vesper itself too: "show me my old
conversations" gets you the same instructions.

## Themes

The terminal comes in eight color themes, named after the desktop app's: Dusk (the
default), Graphite, Carbon, Ember, Ocean, Forest, Rosewood and Daylight for light
terminals. `/theme` shows each one in its own colors; `/theme ocean` switches at once and
keeps the choice for next time. If your terminal reports a light background through
`COLORFGBG`, Vesper starts in Daylight. The status bar under the prompt shows the model,
the mode, how full the context is, the folder and the git branch, and drops the less
important parts when the window is narrow.
Your messages sit on a tinted band, Vesper's replies start with a small star, and keys
you can press are drawn as keys.
