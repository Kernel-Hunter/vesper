# The desktop app

<img src="images/commit.png" alt="A chat that fixed two failing tests. In the panel beside it the change is ready to commit, with a message Vesper wrote" width="880">

The desktop app does the same work with a window around it. It starts in your home folder;
pick a project with the folder button in the top bar. The `+` button next to the message box
attaches files, folders and images for one message without changing the working folder, and
you can also drop them on the window or paste a screenshot. Every tool call shows up inline: what the agent read, what it searched, and
a colored diff with Allow, Always allow and Deny before any change. When the agent moves
to another folder, the top bar follows it.

## Dictation

The microphone button dictates into the message box: click to record (up to one minute),
then click again to transcribe and review the text before sending. Dictation is free and
runs locally using multilingual Whisper; audio is not sent to a provider. The first use
needs an internet connection to download the model (about 500 MB); the app shows estimated
progress and download speed. Accuracy and transcription speed vary by language and computer. The installed desktop app includes the transcription engine;
for a Python install of the browser app, run `pip install "vesper-agent[dictation]"`.

## Plan, stop and steer

<img src="images/approve.png" alt="An edit waits for an answer: the diff with Allow, Always allow edits and Deny, and the task list beside it" width="880">

Plan, in the permissions menu under the message box, turns plan mode on: the answer is a plan with a
"Run this plan" button under it. The task list is drawn as a checklist inside the answer,
and an answer that changed files gets an undo button. `/undo`, `/compact` and `/plan` also
work when typed into the message box. The square Stop button ends the answer within a
second or two, even while the model is still thinking, and stops any command it started.

You can keep typing while it works. A message sent during an answer joins it before the
agent's next step, so "also update the tests" or "use the other folder" changes the work in
progress without stopping it. If the answer ends first, the message is sent as the next one.

## Notifications

When a chat needs your answer or finishes while you are somewhere else, the desktop app sends a
notification that names the chat and says what it needs. This also works on a Mac with every window
closed. A click opens that chat, and the notification leaves by itself once the question is answered.
The chat in front of you sends none. On a Mac the number on the icon is how many chats wait for you.
macOS asks once whether Vesper may send notifications; you can change it later in System Settings,
Notifications, Vesper. With them off, the Dock icon still jumps once when a chat needs you.

## Closing and coming back

Close the app whenever you like. It opens again on the conversation you had open, with any
message you had started typing still in the box. If you quit while Vesper is answering, it
asks first; what it did so far is saved either way, and the conversation shows a Continue
button that picks the work up from where it stopped (in the terminal, `vesper -c` says the
same and you type `continue`). Long conversations stay fast: only the latest 60 messages are
drawn until you scroll up, and each step saves only what changed.

## Review changes

<img src="images/review.png" alt="Review changes: the diff of a file with line numbers, removed lines in red and added lines in green" width="760">

The Review button in the top bar (`Shift+Cmd+D` or `Ctrl+Shift+D`) lists every file the
conversation changed, each compared with what it held before the conversation first touched
it. Click a file for its diff with line numbers. Hover a line and click `+` to write a
comment; "Add to message" puts it in the message box as "In app.py at line 12: ...", so you
can collect a few and send them together. Revert file puts one file back as it was, and Revert
block puts back one block of its diff and keeps the others. The agent hears about both with
your next message.

## Edit and rewind

Hover over one of your own messages for Copy, Edit and Rewind. Edit lets you change the text
and send it again; Rewind goes back to before that message and puts its text in the message
box. Both forget that message and everything after it, and both can also put back the files
the agent changed since then. `/rewind` in the message box does the same for your last
message. Settings, Agent lists the saved "always allow" rules
and has the thinking level.

## The sidebar

The sidebar lists every saved conversation, from the app and from the terminal, by project
with the most recent first. The button beside "Chats" groups them by folder, date or status,
sorts them by last use or name, and shows one folder or the archive. The `+` beside a folder
starts a chat there, and `Cmd+Shift+]` and `Cmd+Shift+[` go to the next and previous one.
Click one to open it with every step it took; your next message continues it in its folder.
Click the title above the chat to rename it.

## Model, permissions and context

<img src="images/context.png" alt="The Context popup: how full the model's window is and what fills it" width="880">

The line under the message box says where and with what Vesper works: the folder and its
branch, the model, the effort, the permissions and a small bar for the context. Click any of
them to change it. After an answer that edited files, a card lists them with the lines added
and removed, and has Undo.

The bar opens Context: how full the model's context is and what fills it, the biggest part
first. The numbers are the provider's own count after each step; `~` marks an estimate made
from the text. "Auto-compact at" sets the total at which Vesper summarizes older messages:
lower uses fewer tokens, Auto uses what the model's window allows. The lists below name every
instruction file, note, skill and tool with its size.

## The side panel

The panel beside the chat shows what it works on. Environment has the folder, the branch and
what is left to push, the separate copy, the instructions, the memory and the checks. Tool
servers says how many work. Changes lists what git sees since the last commit, whether
Vesper, a command or you changed it. Tasks has the task list, and Background tasks the commands
still running, each with a stop button.

## From a change to a pull request

You can go from a change to a pull request in that panel. Click a file to read its diff. Press
Commit…, tick the files that belong together, and commit them here or on a new branch. Pull
request… pushes the branch and opens the request with GitHub's
[`gh`](https://cli.github.com), and the panel then shows its CI checks. "Write it for me" has
your small model, or the chat's own, write the commit message or the description. The diff goes
to a model only when you press that button, without files that hold secrets. No credit line is added.

## Commands and transcript

Type `/` in the message box for commands such as
`/rename`, `/delete`, `/model`, `/undo` and `/compact`. The Transcript button in the top bar (`Cmd+O` or `Ctrl+O`) opens every
step: the model's thinking, each command line, each diff and the full output. A running
command streams its output into the chat in either view.

## Several chats at once

Several conversations can run at the same time, each in its own folder; the sidebar marks
the ones still working and the ones with a new answer. Right-click a conversation to pin,
archive, fork it (a copy of the history to try another direction) or open it in its own
window.

## Themes

<img src="images/themes.png" alt="The same chat in four themes: Light, Dusk, Synthwave and Terminal" width="880">

Themes: system, dark and light; Dusk (Vesper's own indigo-and-starlight look), Graphite and
Carbon (true black for OLED screens); six after-dark and three daylight palettes; and retro
looks such as a phosphor terminal. Every theme has its own color presets and a color studio
for exact colors. Settings, Appearance, Text and layout sets the text size, density, how wide
the conversation runs, the interface font and whether your messages show as bubbles or inline.

Start it with `vesper app`, from Launchpad or the Start menu, or with `vesper-app`.
