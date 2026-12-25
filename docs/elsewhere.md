# Editor, Telegram, schedules and GitHub

Vesper outside its own window.

## Use Vesper in your editor

Vesper speaks the [Agent Client Protocol](https://agentclientprotocol.com), so editors that
support it (Zed, for one) can run it as their agent. `vesper acp` is the command; it uses
the model you picked in the terminal app. In Zed, add this to `settings.json` and pick
Vesper in the agent panel:

```json
"agent_servers": {
  "Vesper": { "type": "custom", "command": "vesper", "args": ["acp"] }
}
```

The editor shows Vesper's answer, its reasoning, each step with the diff of every edit, and
its task list. Edits and commands ask in the editor first, with Allow, Always allow and
Reject; the mode picker switches between ask, auto-edit, yolo and plan. Files and images you
attach go along with the message, your custom commands show in the `/` menu, and every
conversation is saved with the others, so the editor can reopen it and `vesper sessions`
lists it. MCP servers set up in the editor (stdio or HTTP) start for that session next to
the ones in Vesper's own `mcp.json`.

## Use Vesper from Telegram

Vesper can work for you from a Telegram chat. Every message you send becomes a turn of a
normal conversation, and you see what it does while it does it: its answer as it is
written, each step (file read, search, edit, command) with its result, the diff of every
edit and the output of every command. When it needs a yes, the question comes with Yes,
Always and No buttons, or you can just type "yes". Photos go to the model as images, and
other files are saved on your computer and handed to Vesper.

**Setting it up takes about a minute.** First make a bot of your own: in Telegram, open
[@BotFather](https://t.me/BotFather) (the real one has a blue check mark), send `/newbot`,
pick a name and a username ending in `bot`, and copy the token it sends you. Then type
`/telegram` inside Vesper and follow along:

1. Paste the token. Vesper checks it with Telegram right away.
2. Open your bot and tap Start. Vesper shows your name and asks whether it is you.
3. Answer yes. The bot is now paired with your account and starts in the background.

It keeps running after a restart, so there is nothing else to start. `/telegram` shows
how it is doing at any time: whether the token works, who is paired, whether it is
running, when it last heard from Telegram, the last problem it hit and where the log is.
`/telegram off` and `/telegram on` stop and start it.

If someone else writes to your bot, they get a one-hour code and nothing more. Type
`/telegram approve CODE` in Vesper only if you want them to use it too.

In the chat, `/new` starts a new conversation, `/resume` lists the earlier ones (from the
terminal and the desktop app too) and replays the one you tap, `/stop` stops the current
answer, `/mode` sets how much Vesper asks first, `/cd` moves to another folder and
`/undo` puts back the files of the last change. A message sent while Vesper works is added
to what it is doing. You get a notification when an answer is finished or Vesper needs
you; the steps in between arrive silently.

**What the bot does also shows on your computer.** While Vesper waits for you in a terminal,
each Telegram message, step, diff, question and answer appears above the prompt as it
happens, under the name of whoever sent it; anything you were typing stays where it was.
`/telegram watch` (or `vesper telegram watch` in a terminal window) follows it on its own
until Ctrl+C. `/telegram mirror off` stops it showing at the prompt, `/telegram mirror on`
brings it back.

The same commands work in a terminal window: `vesper telegram setup`, `vesper telegram on`,
`vesper telegram off`, `vesper telegram status`, `vesper telegram watch`, and
`vesper telegram run` to keep the bot in that window instead of the background.

Some things to know:

- The bot runs on your computer and asks Telegram for new messages. Nothing is exposed to
  the internet and no server is needed, but the computer has to be on and awake to answer.
- Only one copy of the bot can run at a time; a second one says so and stops.
- A message sent while the bot was off is not run hours later. The bot tells you it was
  offline, and you send it again if you still want it.
- The token is kept in `~/.vesper/.env`, everything else in `~/.vesper/telegram/`,
  including the log (`telegram.log`).
- Messages and code pass through Telegram's servers, so keep that in mind for private work.

## Run a prompt on a schedule

A recipe is a saved prompt that runs in a folder at set times, for a morning summary of new
commits, a nightly dependency check or anything else you would otherwise ask by hand:

```bash
vesper schedule add standup -C ~/code/app --at "weekdays 09:00" "Summarize yesterday's commits"
vesper schedule add deps --every 6h --mode plan "Check for outdated dependencies and list them"
vesper schedule list
```

`--at` takes local times (`daily 09:00`, `weekdays 08:30`, `weekends 10:00`, `mon,thu 10:00`,
`hourly`) and `--every` an interval (`30m`, `2h`, `1d`). Each run is saved as a normal
conversation titled with the recipe's name, so `vesper sessions`, `vesper -r ID` and the
desktop app show it, and `vesper schedule list` shows the next run and how the last one went.
`vesper schedule run NAME` runs one now; `pause`, `resume` and `rm` do what they say.

Nobody is there to approve anything during a scheduled run, so in `ask` mode (the default)
edits and commands are refused unless an allow rule matches them. Give a recipe
`--mode auto-edit` or `--mode yolo` only when it should change files on its own. A run is
stopped after 30 minutes. If the computer was asleep at a run's time, the recipe runs once
when it wakes, without catching up on every missed run. On macOS and Linux one login job
(launchd, or a systemd user timer) checks every minute; it is added with the first recipe
and removed with the last. On Windows and with the AppImage, recipes run while the desktop app
is open; to run them always, start `vesper schedule tick` every minute from the system's task
scheduler.

In the desktop app, Settings → Schedules does all of this with a form, and opens the chat of the
last run.

## Reviews on GitHub

Vesper can review pull requests and answer `@vesper` comments, with your own key and any model.
Save the key as a repository secret and add `.github/workflows/vesper.yml`:

```yaml
name: Vesper
on:
  pull_request:
    types: [opened, ready_for_review]
  issue_comment:
    types: [created]
permissions:
  contents: read
  issues: write
  pull-requests: write
jobs:
  vesper:
    if: github.event_name == 'pull_request' || contains(github.event.comment.body, '@vesper')
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          persist-credentials: false
          ref: ${{ github.event.pull_request.head.sha || (github.event.issue.pull_request && format('refs/pull/{0}/head', github.event.issue.number)) || '' }}
      - uses: Kernel-Hunter/vesper@v0.63.0
        with:
          model: google/gemini-2.5-flash
          api_key: ${{ secrets.GEMINI_API_KEY }}
```

A review has a summary and remarks on the lines they are about. In a comment, `@vesper review` asks
for a new one and `@vesper why is this loop needed?` gets an answer. Only people who can
write to the repository can call it. Drafts and forks are not reviewed by themselves; a maintainer can ask.

Vesper only reads the checked out files. It has no commands, no web and no edits there, and the
model never gets the GitHub token or your other secrets. What it posts has no images and no links
to other sites. `instructions` adds what your project cares about, `max_time` and `max_turns` keep the
bill small, and `dry_run: "true"` writes the answer to the log only.
