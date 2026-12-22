# Notes for whoever tests Vesper on Windows

The code is written and tested on macOS and Linux, and CI runs the test suite on Windows. This file
lists what CI cannot see and needs a person or an agent at a real Windows computer. Newest first.

When you have checked an item, tick it and add what you saw. Fix what is broken in a pull request,
with a test that fails without the fix. Use Windows Terminal, and repeat the starred items in plain
`cmd.exe` and in the desktop app.

## 0.50.0 (in work)

- [ ] `vesper doctor`: every line is right for this computer. The sandbox line should say there is
      no command sandbox on this system, with no advice to install bubblewrap.
- [ ] * The marks at the start of each line show as signs, not as boxes or question marks.
- [ ] `vesper doctor --json | python -m json.tool` works, and exits with 1 with a wrong API key.
- [ ] Saved keys stay with Vesper: with a key saved through `/key`, ask Vesper in yolo mode to run
      `set` and `powershell -c "Get-ChildItem Env:"`. No saved key may show. A variable you set
      with `$env:NAME` before starting Vesper must still show.
- [ ] The desktop app: when an approval card appears while you type a message, Enter must not
      approve it.
- [ ] Two changes at once: run `vesper plugin install superpowers --yes` in one window while you
      turn another plugin off in the app. Both changes must be there afterwards.

## 0.49.0: plugins

- [ ] `vesper plugin search review`, then `vesper plugin install superpowers`. It lists what the
      plugin runs and asks first.
- [ ] * Start `vesper` and type `/superpowers:`. The menu offers its skills, and one of them works.
- [ ] The start hook of superpowers runs `hooks/run-hook.cmd`. Ask "which skills system are you told
      to use?"; the answer should name superpowers. No console window may flash up.
- [ ] A plugin with an MCP server started by `npx` (for example `playwright`) starts, and its tools
      show in `/mcp`.
- [ ] Update and remove that plugin while Vesper is open. Windows locks files in use: either it
      works, or the message says what to close. The plugin must never be left half there.
- [ ] A user name with a space or an accent (`C:\Users\Jean Pierre`): install, run and remove.
- [ ] Settings, Plugins in the desktop app: search, install with the question, turn off, remove.
- [ ] A `.vesper\hooks.json` of your own that blocks a command still blocks it with plugins installed.
