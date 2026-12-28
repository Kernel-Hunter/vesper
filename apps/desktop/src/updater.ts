// Updates for the desktop app, without a signing certificate.
//
// electron-updater needs a Developer ID signature on macOS, which these builds do not have, so
// the app does what install.sh does: download the release file for this computer, check it
// against SHA256SUMS.txt from the same release, and put it in place of the running copy once
// the app has quit. macOS: the .app bundle is swapped. Linux: the AppImage file is replaced.
// Windows: the NSIS installer runs silently over the installed copy.
// As Vesper quits it notes which version should be there next time. When it is not, that version is
// no longer fetched by itself, and the window says so.
//
// The engine says which release is newest and whether updates install by themselves
// (GET /api/update); with that on, the update downloads in the background and is put in place
// the next time Vesper quits. "Restart now" does it at once.

import { spawn } from 'node:child_process'
import { createHash } from 'node:crypto'
import { constants, createWriteStream, writeFileSync } from 'node:fs'
import { access, chmod, mkdtemp, readdir, readFile, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { Readable } from 'node:stream'
import { pipeline } from 'node:stream/promises'
import type { ReadableStream as WebStream } from 'node:stream/web'
import { app, net } from 'electron'
import { failedUpdate, listedFile, newer, windowsFiles, windowsInstall } from './install.js'

const REPO = 'Kernel-Hunter/vesper'
const CHECK_EVERY_MS = 6 * 60 * 60 * 1000
const QUIET_MS = 60_000

export interface UpdateState {
  current: string
  latest: string | null
  /** The new version is downloaded and checked; it goes in place when Vesper quits. */
  ready: boolean
  busy: boolean
  /** Why this copy cannot update itself (for example a read-only folder), or '' when it can. */
  blocked: string
  error: string
  /** The version the last update should have put in place and did not, or ''. */
  failed: string
}

interface Staged { version: string; file: string; dir: string }

/** The names the release file for this computer can have; none for an Intel Mac or an ARM Linux. */
function assetNames(version: string): string[] {
  if (process.platform === 'darwin' && process.arch === 'arm64') return [`Vesper-${version}-mac-arm64.zip`]
  if (process.platform === 'linux' && process.arch === 'x64' && process.env.APPIMAGE) return [`Vesper-${version}-linux-x86_64.AppImage`]
  if (process.platform === 'win32' && process.arch === 'x64') return windowsFiles(version)
  return []
}

/** What gets replaced: the .app bundle, the AppImage file, or (Windows) nothing by hand. */
function target(): string {
  if (process.platform === 'darwin') return dirname(dirname(dirname(app.getPath('exe'))))  // …/Vesper.app
  if (process.platform === 'linux') return process.env.APPIMAGE ?? ''
  return ''
}

async function whyBlocked(): Promise<string> {
  if (!app.isPackaged) return 'This is a development build.'
  if (!assetNames('0').length) return 'There is no ready-made build for this computer; update from the source.'
  const place = target()
  if (process.platform === 'darwin' && place.includes('/AppTranslocation/')) {
    return 'Move Vesper to your Applications folder first; macOS runs it from a read-only copy.'
  }
  if (place) {
    try { await access(dirname(place), constants.W_OK) } catch { return `Vesper cannot write to ${dirname(place)}.` }
  }
  return ''
}

/** Where downloads go: next to the app, so the swap is a rename on the same disk. */
const workFolder = (): string => process.platform === 'win32' ? tmpdir() : dirname(target())
const WORK = '.vesper-update-'
const notePath = (): string => join(app.getPath('userData'), 'update.json')

async function download(url: string, file: string): Promise<string> {
  // A connection that goes silent must end, or the button says "Downloading" until the next start.
  const stop = new AbortController()
  let quiet = setTimeout(() => stop.abort(), QUIET_MS)
  try {
    const res = await net.fetch(url, { signal: stop.signal })
    if (!res.ok || !res.body) throw new Error(`Download failed (${res.status}): ${url}`)
    const hash = createHash('sha256')
    const body = Readable.fromWeb(res.body as WebStream)
    body.on('data', (chunk: Buffer) => {
      hash.update(chunk)
      clearTimeout(quiet)
      quiet = setTimeout(() => stop.abort(), QUIET_MS)
    })
    await pipeline(body, createWriteStream(file))
    return hash.digest('hex')
  } catch (err) {
    throw stop.signal.aborted ? new Error('The download stopped. Check the connection and try again.') : err
  } finally {
    clearTimeout(quiet)
  }
}

/** The file to download from a release and its checksum. */
async function releaseFile(version: string): Promise<{ name: string; sum: string }> {
  const res = await net.fetch(`https://github.com/${REPO}/releases/download/v${version}/SHA256SUMS.txt`, { signal: AbortSignal.timeout(QUIET_MS) })
  if (!res.ok) throw new Error('The release has no SHA256SUMS.txt; nothing was installed.')
  const names = assetNames(version), found = listedFile(await res.text(), names)
  if (!found) throw new Error(`SHA256SUMS.txt does not list ${names[0]}; nothing was installed.`)
  return found
}

function run(command: string, args: string[]): Promise<void> {
  return new Promise((resolve, reject) => {
    const child = spawn(command, args, { stdio: 'ignore' })
    child.on('error', reject)
    child.on('exit', code => code === 0 ? resolve() : reject(new Error(`${command} exited with ${code}`)))
  })
}

export class Updater {
  private latest: string | null = null
  private staged: Staged | null = null
  private busy = false
  private error = ''
  private blocked = ''
  private failed = ''
  private preparing: Promise<void> | null = null

  /** current: this build's version; ask: reads {latest, auto} from the engine. */
  constructor(private readonly current: string, private readonly ask: () => Promise<{ latest: string | null; auto: boolean }>) {}

  start(): void {
    void this.lookBack().finally(() => void this.check(true))
    setInterval(() => void this.check(true), CHECK_EVERY_MS).unref()
  }

  /** Reads how the last update ended, and removes what it left behind. */
  private async lookBack(): Promise<void> {
    if (!app.isPackaged) return
    this.failed = failedUpdate(await readFile(notePath(), 'utf8').catch(() => ''), this.current)
    if (!this.failed) await rm(notePath(), { force: true }).catch(() => {})
    try {
      for (const name of await readdir(workFolder())) {
        // Windows keeps the installer that is just ending; the next start removes it.
        if (name.startsWith(WORK)) await rm(join(workFolder(), name), { recursive: true, force: true }).catch(() => {})
      }
    } catch { /* nothing to remove */ }
  }

  state(): UpdateState {
    return { current: this.current, latest: this.latest, ready: this.staged !== null, busy: this.busy, blocked: this.blocked, error: this.error, failed: this.failed && this.failed === this.latest ? this.failed : '' }
  }

  /** Asks the engine for the newest release; downloads it when updates install by themselves. */
  async check(background = false): Promise<UpdateState> {
    try {
      const { latest, auto } = await this.ask()
      this.latest = latest && newer(latest, this.current) ? latest : null
      this.blocked = await whyBlocked()
      if (this.latest && this.latest !== this.failed && auto && background && !this.blocked) await this.prepare()
    } catch (err) {
      if (!background) this.error = err instanceof Error ? err.message : String(err)
    }
    return this.state()
  }

  /** Downloads and checks the newest release, ready to go in place. */
  prepare(): Promise<void> {
    // Someone who presses the button while it downloads by itself waits for that download.
    this.preparing ??= this.fetchNewest().finally(() => { this.preparing = null })
    return this.preparing
  }

  private async fetchNewest(): Promise<void> {
    const version = this.latest
    if (!version || this.staged?.version === version) return
    this.busy = true
    this.error = ''
    let dir = ''
    try {
      dir = await mkdtemp(join(workFolder(), WORK))
      const { name, sum: want } = await releaseFile(version)
      const file = join(dir, name)
      const got = await download(`https://github.com/${REPO}/releases/download/v${version}/${name}`, file)
      if (want !== got) throw new Error('The download does not match its checksum; nothing was installed.')
      if (process.platform === 'darwin') {
        await run('/usr/bin/ditto', ['-x', '-k', file, dir])
        await rm(file, { force: true })
      } else if (process.platform === 'linux') {
        await chmod(file, 0o755)
      }
      if (this.staged) await rm(this.staged.dir, { recursive: true, force: true })
      this.staged = { version, file: process.platform === 'darwin' ? join(dir, 'Vesper.app') : file, dir }
    } catch (err) {
      if (dir) await rm(dir, { recursive: true, force: true })
      this.error = err instanceof Error ? err.message : String(err)
      throw err
    } finally {
      this.busy = false
    }
  }

  /** Puts the staged version in place once this process has exited, then (relaunch) starts
   *  it. Returns false when nothing is staged. Call it as Vesper quits. */
  apply(relaunch: boolean): boolean {
    const staged = this.staged
    if (!staged) return false
    this.staged = null
    try { writeFileSync(notePath(), JSON.stringify({ to: staged.version })) } catch { /* only the reminder is lost */ }
    if (process.platform === 'win32') {
      const { args, env } = windowsInstall(staged.file, relaunch)
      spawn('cmd.exe', args, { detached: true, stdio: 'ignore', windowsHide: true, windowsVerbatimArguments: true, env: { ...process.env, ...env } })
        .on('error', () => {}).unref()
      return true
    }
    const script = [
      'while kill -0 "$PID" 2>/dev/null; do sleep 0.3; done',
      'rm -rf "$APP.old"',
      // Keep the old copy until the new one is in place; put it back if the move fails.
      'if mv "$APP" "$APP.old" && mv "$NEW" "$APP"; then rm -rf "$APP.old"; else [ -e "$APP" ] || mv "$APP.old" "$APP"; fi',
      process.platform === 'darwin' ? 'xattr -dr com.apple.quarantine "$APP" 2>/dev/null' : 'true',
      'rm -rf "$DIR"',
      relaunch ? (process.platform === 'darwin' ? 'open "$APP"' : '"$APP" >/dev/null 2>&1 &') : 'true',
    ].join('\n')
    spawn('/bin/sh', ['-c', script], {
      detached: true, stdio: 'ignore',
      env: { ...process.env, PID: String(process.pid), APP: target(), NEW: staged.file, DIR: staged.dir },
    }).unref()
    return true
  }
}
