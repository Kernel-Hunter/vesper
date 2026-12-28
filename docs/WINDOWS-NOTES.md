# Notes for whoever tests Vesper on Windows

The code is written and tested on macOS and Linux, and CI runs the test suite on Windows. This file
lists what CI cannot see and needs a person or an agent at a real Windows computer. Newest first.

When you have checked an item, tick it and add what you saw. Fix what is broken in a pull request,
with a test that fails without the fix. Use Windows Terminal, and repeat the starred items in plain
`cmd.exe` and in the desktop app.

## 0.64.0: updates

Until 0.63.0 no update ever went in place on Windows. The script that waited for Vesper to close used
`tasklist | find`, and `find` never ends in a process without a console, so the installer behind it
never started: Vesper closed, the old version came back, and it downloaded the update again. The same
happened to `vesper update`. Now the desktop app starts the installer directly
(`apps/desktop/src/install.ts`), and the terminal's script has a hidden console (`src/vesper/updates.py`).

The installer is now called `Vesper-<version>-windows-x64.exe`. Versions before 0.64.0 look for
`-win-x64.exe`, so they show an error instead of closing and downloading again and again.

`apps/desktop/tests/update-e2e.mjs` presses the button in the packaged app and `tour.mjs` uses the app
for a small job. Both run before every release
on Windows Server, macOS and Linux (`release.yml`). Please look at what they cannot see:

- [ ] * Install 0.64.0 once by hand over your copy (0.63.0 cannot do it by itself). Your chats and settings are still there.
- [ ] In a 0.63.0 that is still installed, press Update: a message says the file was not found. It does not close.
- [ ] * When the release after it is out: press Restart now. Vesper closes, comes back within a minute, and Settings → Updates shows the new version. No console window flashes.
- [ ] The same by only closing Vesper: it does not come back by itself, and the next start is the new version.
- [ ] The same on a computer with an antivirus other than Defender. If the installer is blocked, the card says the last try did not install it, and Vesper does not download it again by itself.
- [ ] `vesper update` in Windows Terminal: close it, wait a minute, `vesper --version` is the new one.
- [ ] Messages from us (`docs/announcements.md`): start the app with `VESPER_ANNOUNCEMENTS_FILE` set to a file with one message. The card shows, the link opens in the browser, Close keeps it away after a restart. The terminal says it once.
- [ ] The side panel is made of rounded cards again. Look at it in a light and a dark theme, and at 125% and 150% scaling.
- [ ] Ask for two edits of one file in a single message ("change line 1 and line 2 of notes.txt with two edits"): both questions must show, one after the other. Before 0.64.0 the second one never appeared and the chat waited for it.

## 0.64.0: redirects that write no file

- [ ] Save the rule `git fetch` with "always", then have Vesper run `git fetch 2>&1` and `git fetch 2>nul`.
      Neither asks. `git fetch > out.txt` asks, and so does `git fetch 2>/dev/null`, which names a file in cmd.

## 0.63.0

The Changes part of the side panel can commit chosen files, make a branch and open a pull request
(`src/vesper/surroundings.py`, `apps/web/src/packages/ui-layout/GitChanges.tsx`).

- [ ] * Change three files, press Commit…, take one out, commit: `git show --stat` lists the other two. The third is still changed.
- [ ] The same with a file in a folder, a name with a space and an accent, a deleted file, and a file with CRLF line ends.
- [ ] New branch… in the commit form: the commit lands on the new branch and `main` stays where it was.
- [ ] * Commit and push, then Pull request… with GitHub's `gh` signed in: the request opens on GitHub with your title and text, and shows up in the panel. Without `gh` installed the message says where to get it.
- [ ] Write it for me fills in the message, for a commit and for a pull request.
- [ ] A new `.env` starts unticked in the commit form. Tick it and commit: Vesper refuses and the form stays open.
- [ ] A click on a file in the panel opens Review changes at that file, under Uncommitted. Switch to This chat: the same file stays selected.

## 0.62.0

Only the engine changed (what is sent to the model), and CI runs those tests on Windows.

- [ ] In a chat where Vesper wrote two or three long files, change the model, then ask for another change in one of the first files: it reads the file again and edits it correctly.
- [ ] Settings, Context: with several skills installed the list of skills is complete.

## 0.61.0

Notifications come from the desktop app now (`apps/desktop/src/notices.ts` and `main.ts`), not from the page.
None of it could be tried on Windows.

- [ ] * Install with the setup file (the Start menu shortcut matters). Ask for an edit in "Ask first", switch to another program: a notification names the chat and what it waits for. Click it: Vesper comes to the front with that chat.
- [ ] The same click after the notification has moved to the notification center. If nothing happens, Electron's `Notification.handleActivation` is the way to add it.
- [ ] Answer the question in Vesper: its notification leaves the notification center too.
- [ ] Look at the chat when it asks: no notification. Look at another chat in Vesper: there is one.
- [ ] An answer that ends while you are in another program: "Done:" and its first words. After Stop: nothing.
- [ ] The taskbar button flashes while a chat waits and stops when you go to Vesper.
- [ ] Turn notifications for Vesper off in Windows Settings: no error window, the taskbar still flashes.

## 0.60.0

- [ ] * The top: one line runs under the sidebar's bar, the chat's bar and above the side panel, all at one height. The panel now starts below that line. The three window buttons sit in the bar with the panel open and closed, at 100%, 125% and 150% scaling, and cover no Vesper button.
- [ ] * In a window narrower than 1100 pixels the panel lies over the chat, below the bar. The button that opened it closes it.
- [ ] * Ask for an edit in "Ask first" and leave the question open. Right-click the chat, open it in a new window: the question is there too. Allow it there, and both windows go on.
- [ ] Do the same with Stop from the second window.
- [ ] The second window opens a step to the right and below the first, not exactly on top of it.
- [ ] While Vesper answers or waits for you, open Review changes: it lists the files changed so far.
- [ ] * With a question open, close the only window and choose "Keep working": a window opens again with the chat and its question. Starting Vesper a second time also shows it.
- [ ] Start seven chats that all wait for an answer. Allow and Stop still react at once.
- [ ] Quit Vesper with a question open: it asks first, then quits, and no `vesper` process is left in Task Manager.

## 0.59.0

- [ ] * Settings, Your agents: make one that may "Edit and run". It lands in `%USERPROFILE%\.vesper\agents`. Open its row, change a line, Save, and open the file in Notepad.
- [ ] * Type `@` and the first letters of its name: it is the first choice. Ask it for an edit and a command in "Ask first": both questions name the agent, and the answer's card lists the file. Undo takes it back.
- [ ] Ask for two agents at once that edit different files. Only one question shows at a time, and both files are in the card.
- [ ] * While an agent runs a long command (`ping -n 60 localhost`), press Stop. Task Manager shows no `ping` left, and Undo is offered for what it had edited.
- [ ] An agent with `tools: Read, Bash(npm test:*)` runs `npm test` but not `del file.txt`. Files saved by Notepad with a BOM and CRLF are read too.
- [ ] `/agents` in the terminal shows the paths with `~`; `/agents off NAME` and `/agents on NAME` work.
- [ ] With a model that cannot see (most local ones), attach a screenshot: a notice says so, and the answer goes on without it.

## 0.58.1

- [ ] In plan mode, ask for a plan, quit the app and open the chat again: "Run this plan" is still under the answer, and it works.

## 0.58.0

- [ ] * Click each item under the message box: folder, model, effort, permissions, and the small context bar. Each opens
      above the line, inside the window; a second click, Escape and a click elsewhere close it.
- [ ] * In Context, "Auto-compact at" with a model that has a large window: pick 50K. The total now reads "of 50K". Pick Auto again.
- [ ] The dropdown lists (effort, "Auto-compact at") are readable in a dark theme: Windows draws them itself.
- [ ] * Have Vesper edit two files, one by its full path (`C:\...`): the card says "Edited 2 files", each file once. Undo in the card puts both back.
- [ ] The side panel in a window about 1000 pixels wide and at 125% and 150% display scaling: nothing is cut off, the close button is reachable.
- [ ] `/context 200k` and `/context auto` in the terminal; the desktop app shows the same choice after its next answer.

## 0.57.0

- [ ] * Click the small bar under the message box (0.57.0: the ring beside the microphone): the Context details open above the message box, inside the window, also
      in a narrow window. Escape and a click elsewhere close them.
- [ ] * Send a message with your usual model: during the answer the numbers move, and after it there is no `~` before the total.
- [ ] The same with a local server (LM Studio, llama.cpp or Colibri). If the total keeps its `~`, note which server and version.
- [ ] Pick another model in an open chat: the size of the window changes at once.
- [ ] `/context` in Windows Terminal and in `cmd.exe`: the bars line up.

## 0.56.0

- [ ] * Have Vesper change one file in three places far apart, in a file with CRLF line endings. Open Review and click
      "Revert block" on the middle one: only that block goes back, and `git diff` shows no line-ending changes.
      Revert the others too: `git status` is clean, and the answer says "Changes undone".
- [ ] Revert a block while an editor holds the file open: it works, or the message says why.
- [ ] After an undo or a timeline restore, close and reopen the app: the answer still says "Changes undone".

## 0.55.0

- [ ] * In a git repository, ask Vesper to run `del README.md`, then to run a formatter or a script that rewrites
      a few files. The first line of each result ends with `[changed: ...]`, the answer gets the undo button, and undo brings the
      files back byte for byte: compare with `git status` and `git diff`, with `core.autocrlf` true and false.
- [ ] The same with a name that has a space or é, in a deep folder, and with a path over 200 characters.
- [ ] Undo after a command made a new file: the message names a folder in `~/.vesper/undone`, and the file is in it.
- [ ] A command that moves an old file into the project (`move ..\old.txt .`): the file is not in `[changed: ...]`, a
      notice says that undo does not cover it, and undo leaves it where it is.
- [ ] Undo while an editor or a server holds one of the files open: the message names the file and the
      folder with its old version, and every other file is back.
- [ ] No console window flashes before or after a command in the desktop app, and commands do not feel slower.

## 0.54.0

- [ ] * `@` in the message box of the app and in the terminal: a list of files of the project appears while you
      type. Try a name in a deep folder, `@src\` and `@src/`, `@C:\Users\`, a name with spaces and one with é.
      The file you pick is attached (its name shows under your message).
- [ ] * Settings, Schedules: add a task for two minutes from now and leave the app open. It runs by itself, no
      console window flashes, and its chat appears in the sidebar. Run now, Pause, Edit and Delete work. Close
      the app during a run: the run ends or is saved, and nothing named `vesper-engine.exe` is left later.
- [ ] `vesper-engine.exe --cli schedule list` in the app's `resources\engine` folder prints the list.
- [ ] The arrow keys, Tab, Enter and a click choose; Escape closes the list and does not stop a running answer.
- [ ] In a big folder with `node_modules`, typing stays smooth in both.
- [ ] "Work in a separate copy" on an empty chat, then a first message: the chat takes the message as its
      name and is listed under its project at once. "Delete copy…" asks in the panel, with no system dialog,
      and the "Keep it" button has the focus.

## 0.53.0

- [ ] * The panel beside a chat (desktop app): the folder row shows `~\...` for a folder in your user
      folder, and its menu opens Explorer and VS Code. The branch and "to push" are right.
- [ ] Changes: edit a file in Notepad while the chat is open. It appears within 20 seconds or when the
      window gets the focus back, with the right line counts, also for a CRLF file and a name with é or
      spaces. Review, Commit, Push and Open pull request work. A new `.env` file stops the commit.
- [ ] Tasks: ask for a command in the background (`ping -n 600 127.0.0.1`). Stop ends it, and no
      `ping.exe` is left.
- [ ] "Work in a separate copy", then Merge and Delete copy. The chat stays under its project in the
      sidebar. Delete also works while an editor has a file of the copy open, or says why not.
- [ ] Sidebar: Group and sort, the `+` beside a folder, `Ctrl+Shift+]` and `Ctrl+Shift+[`, archive on
      hover, a click on the title above the chat to rename it.
- [ ] * Movement (desktop app): the panel, review, settings, menus, folds, sidebar groups and the messages in
      the corner slide in and out without flicker or a flash of scroll bars. With "Animation effects" off in
      Windows settings nothing moves and everything still opens and closes.
- [ ] Model picker: arrow keys go from the search box into the list and back. `/model groq/openai/gpt-oss-120b`
      in the message box changes the model.
- [ ] Stop while a message waits above the message box: the message goes back into the box. The chat is free
      at once, and closing Vesper then asks nothing.
- [ ] Stop also ends the model's work, not only the display: with a local model (LM Studio, Ollama) the
      processor goes quiet within a second. A message stopped before the first word shows "Stopped.", also
      after a restart.
- [ ] * Windows in dark mode, a light theme in Vesper, and the other way round: the minimize, maximize and
      close buttons stay readable. Back on the System theme they follow Windows again.
- [ ] A hosted model that sends nothing for 90 seconds: Vesper says so and goes on with the next model.
- [ ] `vesper --model google/gemini-3.8-flash "hi"` with a saved switching order uses that model.
- [ ] A limit with a reset time and no other model: the answer waits, says until when, and goes on by
      itself. Esc or Stop ends the wait at once.
- [ ] `vesper --read-only "read C:\Windows\win.ini"` refuses, and so do `..\` paths, another drive
      (`D:\`), a UNC path (`\\localhost\c$`) and a junction made with `mklink /J out C:\Windows`.
- [ ] `git diff | vesper "what changed?"` in PowerShell and `cmd.exe`: an `@name` in the diff is not
      attached as a file, and accents in the diff arrive intact.
- [ ] The GitHub Action (`action.yml`) on a `windows-latest` runner with `dry_run: "true"`: CI runs it on
      Linux only.

## 0.50.0 and 0.51.0

- [ ] `vesper doctor`: every line is right for this computer. The sandbox line should say there is
      no command sandbox on this system, with no advice to install bubblewrap.
- [ ] * The marks at the start of each line show as signs, not as boxes or question marks.
- [ ] `vesper doctor --json | python -m json.tool` works, and exits with 1 with a wrong API key.
- [ ] Saved keys stay with Vesper: with a key saved through `/key`, ask Vesper in yolo mode to run
      `set` and `powershell -c "Get-ChildItem Env:"`. No saved key may show. A variable you set
      with `$env:NAME` before starting Vesper must still show.
- [ ] The desktop app: when an approval card appears while you type a message, Enter must not
      approve it.
- [ ] Rules: `/permissions never git push`, then ask for `git push`, `cmd /c git push`,
      `git.exe push` and `powershell -Command "git push"` in yolo mode. All must be refused, `git status`
      must run. `/permissions never file secrets` must close `secrets\a.txt`. Remove the rules after.
- [ ] `cd web && git status` runs without a question in ask mode; `git status & del x` asks.
- [ ] `/copy` with an answer that has é, 你 and an emoji: paste it in Notepad. `Ctrl+G` opens Notepad,
      and the text is back in the message box after closing it. `/sound on` plays a sound.
- [ ] `vesper --max-time 5 --mode yolo "run: ping -n 60 127.0.0.1"` ends after about 5 seconds, no
      `ping.exe` is left, and `echo %ERRORLEVEL%` says 3.
- [ ] `/goal hello.txt contains the word hi` in the terminal and the app: a "Goal" check runs at the end and
      says it is reached.
- [ ] Read-only git commands: in Ask mode have it run `git log --out^put=x.txt`. It must ask.
- [ ] Dropped connection: turn Wi-Fi off during an answer. Vesper says it tries again in 2 s; turn Wi-Fi on
      and the answer comes.
- [ ] Questions: say "ask me which database to use, with three options". In the terminal a number, own words
      and Enter (skip) each work; in the app a click, own words and Skip; in Telegram a button and a typed answer.
- [ ] Instructions: a `web\AGENTS.md` below the project is shown to Vesper when it first reads a file in
      `web`. A search leaves out what `.gitignore` leaves out, also with a `\`-path given.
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
