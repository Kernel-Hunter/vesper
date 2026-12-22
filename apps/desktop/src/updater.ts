// Updates for the desktop app, without a signing certificate.
//
// electron-updater needs a Developer ID signature on macOS, which these builds do not have, so
// the app does what install.sh does: download the release file for this computer, check it
// against SHA256SUMS.txt from the same release, and put it in place of the running copy once
// the app has quit. macOS: the .app bundle is swapped. Linux: the AppImage file is replaced.
// Windows: the NSIS installer runs silently over the installed copy.
//
// The engine says which release is newest and whether updates install by themselves
// (GET /api/update); with that on, the update downloads in the background and is put in place
// the next time Vesper quits. "Restart now" does it at once.

import { spawn } from 'node:child_process'
import { createHash } from 'node:crypto'
import { constants, createWriteStream, writeFileSync } from 'node:fs'
import { access, chmod, mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { Readable } from 'node:stream'
import { pipeline } from 'node:stream/promises'
import type { ReadableStream as WebStream } from 'node:stream/web'
import { app, net } from 'electron'

const REPO = 'Kernel-Hunter/vesper'
const CHECK_EVERY_MS = 6 * 60 * 60 * 1000

export interface UpdateState {
  current: string
  latest: string | null
  /** The new version is downloaded and checked; it goes in place when Vesper quits. */
  ready: boolean
  busy: boolean
  /** Why this copy cannot update itself (for example a read-only folder), or '' when it can. */
  blocked: string
  error: string
}

interface Staged { version: string; file: string; dir: string }

export function newer(a: string, b: string): boolean {
  const parts = (v: string) => v.replace(/^v/, '').split('-')[0].split('.').map(n => Number.parseInt(n, 10) || 0)
  const [x, y] = [parts(a), parts(b)]
  for (let i = 0; i < 3; i++) if ((x[i] ?? 0) !== (y[i] ?? 0)) return (x[i] ?? 0) > (y[i] ?? 0)
  return false
}

/** The release file for this computer, or '' when there is none (an Intel Mac, an ARM Linux). */
function assetName(version: string): string {
  if (process.platform === 'darwin' && process.arch === 'arm64') return `Vesper-${version}-mac-arm64.zip`
  if (process.platform === 'linux' && process.arch === 'x64' && process.env.APPIMAGE) return `Vesper-${version}-linux-x86_64.AppImage`
  if (process.platform === 'win32' && process.arch === 'x64') return `Vesper-${version}-win-x64.exe`
  return ''
}

/** What gets replaced: the .app bundle, the AppImage file, or (Windows) nothing by hand. */
function target(): string {
  if (process.platform === 'darwin') return dirname(dirname(dirname(app.getPath('exe'))))  // …/Vesper.app
  if (process.platform === 'linux') return process.env.APPIMAGE ?? ''
  return ''
}

async function whyBlocked(): Promise<string> {
  if (!app.isPackaged) return 'This is a development build.'
  if (!assetName('0')) return 'There is no ready-made build for this computer; update from the source.'
  const place = target()
  if (process.platform === 'darwin' && place.includes('/AppTranslocation/')) {
    return 'Move Vesper to your Applications folder first; macOS runs it from a read-only copy.'
  }
  if (place) {
    try { await access(dirname(place), constants.W_OK) } catch { return `Vesper cannot write to ${dirname(place)}.` }
  }
  return ''
}

async function download(url: string, file: string): Promise<string> {
  const res = await net.fetch(url)
  if (!res.ok || !res.body) throw new Error(`Download failed (${res.status}): ${url}`)
  const hash = createHash('sha256')
  const body = Readable.fromWeb(res.body as WebStream)
  body.on('data', (chunk: Buffer) => hash.update(chunk))
  await pipeline(body, createWriteStream(file))
  return hash.digest('hex')
}

async function expectedSum(version: string, name: string): Promise<string> {
  const res = await net.fetch(`https://github.com/${REPO}/releases/download/v${version}/SHA256SUMS.txt`)
  if (!res.ok) throw new Error('The release has no SHA256SUMS.txt; nothing was installed.')
  const line = (await res.text()).split('\n').find(l => l.trim().endsWith(name))
  if (!line) throw new Error(`SHA256SUMS.txt does not list ${name}; nothing was installed.`)
  return line.trim().split(/\s+/)[0].toLowerCase()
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

  /** current: this build's version; ask: reads {latest, auto} from the engine. */
  constructor(private readonly current: string, private readonly ask: () => Promise<{ latest: string | null; auto: boolean }>) {}

  start(): void {
    void this.check(true)
    setInterval(() => void this.check(true), CHECK_EVERY_MS).unref()
  }

  state(): UpdateState {
    return { current: this.current, latest: this.latest, ready: this.staged !== null, busy: this.busy, blocked: this.blocked, error: this.error }
  }

  /** Asks the engine for the newest release; downloads it when updates install by themselves. */
  async check(background = false): Promise<UpdateState> {
    try {
      const { latest, auto } = await this.ask()
      this.latest = latest && newer(latest, this.current) ? latest : null
      this.blocked = await whyBlocked()
      if (this.latest && auto && background && !this.blocked) await this.prepare()
    } catch (err) {
      if (!background) this.error = err instanceof Error ? err.message : String(err)
    }
    return this.state()
  }

  /** Downloads and checks the newest release, ready to go in place. */
  async prepare(): Promise<void> {
    const version = this.latest
    if (!version || this.busy || this.staged?.version === version) return
    const name = assetName(version)
    this.busy = true
    this.error = ''
    let dir = ''
    try {
      // Unpack next to the app, so the swap is a rename on the same disk.
      dir = await mkdtemp(join(process.platform === 'win32' ? tmpdir() : dirname(target()), '.vesper-update-'))
      const file = join(dir, name)
      const [want, got] = await Promise.all([
        expectedSum(version, name),
        download(`https://github.com/${REPO}/releases/download/v${version}/${name}`, file),
      ])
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
    if (process.platform === 'win32') {
      // A small script waits until this app has really exited (the installer cannot replace files that
      // are in use), then runs the silent installer over the installed copy and writes a log. It is a
      // file because cmd.exe cannot be handed a quoted installer path on its command line reliably.
      const log = join(tmpdir(), 'vesper-update.log')
      const script = join(tmpdir(), 'vesper-update.cmd')
      writeFileSync(script, [
        '@echo off',
        'chcp 65001 >nul',
        'setlocal',
        `set "PID=${process.pid}"`,
        `set "SETUP=${staged.file}"`,
        `set "DIR=${staged.dir}"`,
        `set "LOG=${log}"`,
        'echo [%date% %time%] waiting for Vesper (pid %PID%) to close > "%LOG%"',
        'set N=0',
        ':wait',
        'tasklist /FI "PID eq %PID%" 2>nul | "%SystemRoot%\\System32\\find.exe" "%PID%" >nul',
        'if errorlevel 1 goto closed',
        'set /a N+=1',
        'if %N% gtr 60 goto closed',
        'ping -n 2 127.0.0.1 >nul',
        'goto wait',
        ':closed',
        'rem the engine ends when this app closes its input; make sure no copy of it is left holding files',
        'taskkill /F /T /IM vesper-engine.exe >nul 2>&1',
        'ping -n 3 127.0.0.1 >nul',
        `"%SETUP%" /S --updated${relaunch ? ' --force-run' : ''} >> "%LOG%" 2>&1`,
        'echo [%date% %time%] installer finished with exit code %ERRORLEVEL% >> "%LOG%"',
        'rd /s /q "%DIR%" >nul 2>&1',
        'exit /b 0',
      ].join('\r\n') + '\r\n')
      // /s strips the outer quotes, so the path needs its own pair (user names with spaces)
      spawn('cmd.exe', ['/d', '/s', '/c', `""${script}""`],
        { detached: true, stdio: 'ignore', windowsHide: true, windowsVerbatimArguments: true }).unref()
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
