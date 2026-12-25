# Help and logs

```bash
vesper doctor          # or /doctor in a conversation
vesper doctor --json   # for scripts; exits with 1 when something is broken
```

It looks at the version, settings files, model and key, command sandbox, git, browser, language
servers, MCP servers, hooks, plugins and key bindings. Each problem comes with the command or file
that fixes it. It changes nothing and never prints a key.

**Ubuntu 23.10 and newer** block bubblewrap by default, so Vesper asks before each command in
auto-edit mode instead of running it in the sandbox. `vesper doctor` prints the two commands that
allow it.

## Sessions and logs

Every conversation is stored in a SQLite database at `~/.vesper/vesper.db`: the messages,
so a session resumes exactly where it stopped, and an activity log with every prompt, tool
call, result, error and token count.

```bash
vesper -c                 # continue the last conversation in this folder
vesper -r                 # pick a conversation from a list
vesper -r 3f9a2c          # resume one by id (the first characters are enough)
vesper sessions           # list saved conversations, newest first
vesper sessions rm 2      # delete one (a number from the list or an id)
vesper sessions rename 2 "auth refactor"
vesper sessions export    # the latest conversation as Markdown, in this folder
vesper sessions export 3f9a2c --html -o ~/Desktop   # as a web page
vesper logs               # what the agent did in the latest conversation
vesper logs 3f9a2c --full # the same, with tool arguments and output
vesper logs --json        # one JSON object per event, for scripts
```

An export holds your messages, the answers and every step, folded, with its output cut
short; `--thinking` adds the model's reasoning. The HTML page is one file with no scripts
and nothing loaded from elsewhere, so it opens anywhere and is safe to send. In the
desktop app, right-click a conversation and choose Export.

Each step is saved as soon as it finishes, so stopping an answer, a crash or a force quit
loses at most the step that was running. An answer cut off half way is kept with
`[stopped]` (or `[cut off by an error]`) at the end. In long conversations the model gets a
shortened copy to fit its context, but the saved conversation keeps every turn.

The database is an ordinary SQLite file with five tables (`sessions`, `messages`,
`events`, and `checkpoints` and `command_changes` for undo), so `sqlite3 ~/.vesper/vesper.db` works on it too.
The desktop app reads and writes the same file: a conversation started in the terminal can
be continued in the app and the other way round, and one deleted or renamed in either app
is gone or renamed in the other. Inside a session, `/sessions rm N` and
`/sessions rename N title` do the same.

When a request can mean different things, Vesper asks before it starts: one question with a few
options. Pick one, write your own answer or skip it. This works in the terminal, the app, Telegram
and editors. In a one-shot run nobody is there to ask, so it decides and says what it assumed.

`/goal` is for work you want to leave alone. When Vesper stops, a separate look at the files and
the command output decides whether the goal is reached. If it is not, Vesper goes on with what is
missing, up to 15 times. It stops earlier when the goal cannot be reached or nothing moves. In a
one-shot run it works with the limits: `vesper "/goal all tests pass" --max-time 30m --max-cost 2`
ends with code 3 when the goal is not reached.

A project can tell Vesper how to work in it, with a `VESPER.md`, `AGENTS.md`, `CLAUDE.md` or
`.cursorrules` file (the first one found in a folder counts; `/init` writes one):

- `~/.vesper/AGENTS.md` is yours and counts in every project.
- In a git repository, the files from its top folder down to the working directory all count.
- The file of a subfolder is added when Vesper first reads something in it.
- A line with only `@docs/style.md` takes in that file, if it belongs to the same project.

Searches leave out what `.gitignore` leaves out. To search an ignored folder, name it.
