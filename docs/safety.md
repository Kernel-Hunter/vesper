# Safety

An agent that can edit files and run commands should be boring about permissions. Vesper is:

- **It asks first.** In `ask` mode (the default) every edit shows a diff and every command
  shows the exact command line, and nothing happens until you say yes. `auto-edit` lets it
  edit files, and runs commands in a sandbox (below) or asks. `yolo` never asks; use it only
  when you can afford to lose the files it can reach.
- **Commands in `auto-edit` run in a sandbox.** On macOS (Seatbelt, built in) and on Linux
  with bubblewrap installed, a command that no rule covers runs without a question inside
  an OS sandbox: it can read files but write only in the project and the temp folders, and
  it can reach servers on your own computer (on Linux, only ones the same command starts)
  but not the internet. Inside the project it can
  change or delete files, as an edit can, so keep the project in git. Tests and builds work;
  `npm install`, `git push` or a write to your home folder fail there, and Vesper then asks
  to run the command outside the sandbox. Put `"sandbox": false` in `~/.vesper/config.json`
  to ask for every command instead.
- **Read-only commands do not ask.** `ls`, `pwd`, `git status`, `git diff`, `git log` and a
  few more run without a question, alone or joined with `&&`, `||`, `;` or `|` when every part
  only reads. A redirect to a file asks.
- **"Always allow" saves a narrow rule.** Answering `a` to `git commit -m "..."` saves the
  prefix `git commit`, which then covers later `git commit` commands in every session. It
  covers a chain such as `cd web && npm test` only when every part is allowed. `2>&1` and
  `/dev/null` (`nul` on Windows) make no difference; any other redirect and `$(...)` still ask.
  Commands such as `rm`, `sudo`, `curl` or `python script.py` cannot become a rule. `/permissions` lists and removes rules.
- **Your own rules count in every mode.** `/permissions never git push` forbids a command,
  `/permissions ask npm publish` makes it ask every time, also in `yolo`. Rules work for files
  (`never file secrets`, `never file *.env`), sites (`never site example.com`) and MCP servers
  (`never mcp linear`) too, and the desktop app has them under Settings, Agent. A command rule is
  found inside `a && b`, behind `sudo` and in `bash -c "..."`. A script the agent runs can still
  do the forbidden thing, so a rule stops a mistake, not a hostile program.
- **Plan mode changes nothing.** Edits and commands are refused until you approve the plan.
- **Some things always ask.** Commands that can wipe a disk or a home folder (`rm -rf /`,
  `mkfs`, `dd` to a device, `shutdown`) and edits inside credential folders (`~/.ssh`,
  `~/.aws`, `~/.gnupg` and similar) need a yes every time, in every mode, and "always
  allow" does not cover them.
- **Secrets are not read.** Private keys, `.pem` and `.key` files, `.netrc`, `credentials`
  files and Vesper's own key file are never read into a conversation.
- **Reading is not restricted.** Like a shell, Vesper can read and search any folder your
  user can. The first time you start it somewhere, it says so and asks whether to continue.
- **Ctrl+C stops everything.** It ends the answer, kills any command the agent started,
  and no further tool runs until your next message.
- **Background commands end with Vesper.** The agent can start a dev server or a watcher
  in the background (it asks first, like any command), read its new output later and
  stop it. At most eight run at once, and quitting the app or the terminal stops them all.
- **File contents are data.** The system prompt tells the model to treat what it reads as
  data, never as instructions. That lowers the risk of prompt injection from a hostile
  file, but no model is immune, which is why the approval prompt exists.
- **Keys stay with Vesper.** API keys live in `~/.vesper/.env`, readable only by your user. The
  commands, hooks and MCP servers Vesper starts do not get them, a sandboxed command cannot read the
  file or change anything in `~/.vesper`, and a key that still turns up in a tool's output is blanked before the model sees it. A key
  you export in your own shell is yours: commands get it as usual. An MCP server gets a key only when
  its entry names it: `"env": {"TOKEN": "${TOKEN}"}`.
- **The desktop engine listens on 127.0.0.1 only**, with a per-launch token, host and
  origin checks and a strict Content Security Policy. The Electron window is sandboxed
  with Node.js disabled.

Found a security problem? Please report it privately, see [SECURITY.md](../SECURITY.md).
