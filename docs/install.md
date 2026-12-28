# Install and update

macOS and Linux:

```bash
curl -fsSL https://raw.githubusercontent.com/Kernel-Hunter/vesper/main/install.sh | bash
```

Windows (PowerShell):

```powershell
irm https://raw.githubusercontent.com/Kernel-Hunter/vesper/main/install.ps1 | iex
```

That gives you the `vesper` command. The script installs [uv](https://docs.astral.sh/uv/)
if you don't have it, and uv brings its own Python, so there is nothing else to set up.
Nothing needs admin rights.

<details>
<summary>Also install the desktop app, or install with pip</summary>

Desktop app as well as the command (Apple Silicon Mac, x86_64 Linux, Windows):

```bash
curl -fsSL https://raw.githubusercontent.com/Kernel-Hunter/vesper/main/install.sh | bash -s -- --app
```

```powershell
$env:VESPER_APP = '1'; irm https://raw.githubusercontent.com/Kernel-Hunter/vesper/main/install.ps1 | iex
```

The app download is checked against the release's `SHA256SUMS.txt` before anything is
installed. Files fetched by `curl` or PowerShell are not tagged as coming from the internet,
so macOS Gatekeeper and Windows SmartScreen do not block the app. If you download the
`.dmg` or `.exe` from the [releases page](https://github.com/Kernel-Hunter/vesper/releases/latest)
in a browser instead, the first launch shows a warning (macOS: right-click the app, then
Open; Windows: More info, then Run anyway).

With pip or uv, if you prefer to manage Python yourself (3.11 or newer):

```bash
uv tool install "vesper-agent @ https://github.com/Kernel-Hunter/vesper/archive/main.tar.gz"
# or
pip install "vesper-agent @ https://github.com/Kernel-Hunter/vesper/archive/main.tar.gz"
```

To remove the command: `uv tool uninstall vesper-agent`.

</details>

## Updates

Vesper looks for a new release once a day and updates itself, like most apps. The terminal
app tells you when one is out and installs it when you quit, so the next start runs the new
version; `vesper update` (or `/update` in a session) installs it right away. The desktop app
downloads the new build, checks it against the release's `SHA256SUMS.txt`, and puts it in
place when you quit, or at once with **Restart now**. Turn this off with `/update auto off`
or under Settings → Updates; you are still told when a new version is out. Set
`VESPER_NO_UPDATE_CHECK=1` to skip the check entirely. Copies installed with pip or from a
clone are not touched: update them the way you installed them. Versions before 0.43.0 have
no updater, so run the install command once more to get it.

From 0.64.0 on, Vesper also reads a short [list of messages](../announcements.json) from this
repository every few hours, so that you hear about a problem even when updates do not work. It sends
nothing about you, and `VESPER_NO_UPDATE_CHECK=1` turns it off as well.

On Windows, versions before 0.64.0 download an update but never install it. Close Vesper and run the
install command above once more. Later updates work by themselves.

## A request for a GitHub star

Vesper asks for a GitHub star once and then stays quiet. The desktop app shows a small card
after real use (your third launch with a little use, or about a minute of active use). It
never appears on a first launch, while an answer is streaming, over a dialog or while you are
typing, stays about nine seconds, and offers **Remind me later** (it comes back once, after
three more launches or three days). **Not now**, Esc, the star button or a second timeout end
it for good. The button opens the project page in your browser; a star can only be given on
GitHub. In the terminal there is one dim line after your fifth session, only when the output
is a terminal and never in print or JSON mode, CI or a pipe; `VESPER_NO_STAR_HINT=1` turns it
off. **Star on GitHub** stays in Settings and, on macOS, in the Help menu. The only record is
a counter on your computer (`vesper.star` in the app's local storage, `cache/star.json` for
the terminal). Nothing is sent anywhere and the card makes no network request.
