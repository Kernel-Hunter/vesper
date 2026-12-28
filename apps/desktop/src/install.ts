// What the updater decides, kept apart from Electron so it can be tested on its own.

export function newer(a: string, b: string): boolean {
  const parts = (v: string) => v.replace(/^v/, '').split('-')[0].split('.').map(n => Number.parseInt(n, 10) || 0)
  const [x, y] = [parts(a), parts(b)]
  for (let i = 0; i < 3; i++) if ((x[i] ?? 0) !== (y[i] ?? 0)) return (x[i] ?? 0) > (y[i] ?? 0)
  return false
}

/** The version an earlier update should have put in place and did not, or ''. `note` is the file
 *  written as Vesper quit for that update. Without this a broken install starts again with every
 *  launch: download, close, still the old version, download. */
export function failedUpdate(note: string, current: string): string {
  try {
    const to = (JSON.parse(note) as { to?: unknown }).to
    return typeof to === 'string' && /^\d+\.\d+\.\d+/.test(to) && newer(to, current) ? to : ''
  } catch { return '' }
}

/** Starts the Windows installer over the installed copy. The installer itself waits until Vesper
 *  has closed, and closes what is left of it, but only when its parent is not Vesper: hence `start`.
 *  No pipe in here: `tasklist | find` never ended in a process without a console, and the installer
 *  behind it never ran. The path travels in the environment, so any user name survives. */
export function windowsInstall(setup: string, relaunch: boolean): { args: string[]; env: Record<string, string> } {
  return {
    args: ['/d', '/s', '/c', `"start "" "%VESPER_SETUP%" /S --updated${relaunch ? ' --force-run' : ''}"`],
    env: { VESPER_SETUP: setup },
  }
}

/** The Windows installer's names in a release. It was renamed in 0.64.0 on purpose: older versions
 *  download the old name for ever and never install it, and without it they stop with an error. */
export const windowsFiles = (version: string): string[] => [`Vesper-${version}-windows-x64.exe`, `Vesper-${version}-win-x64.exe`]

/** The first of `names` that SHA256SUMS.txt lists, with its checksum. */
export function listedFile(sums: string, names: string[]): { name: string; sum: string } | null {
  const lines = sums.split('\n').map(l => l.trim().split(/\s+\*?/))
  for (const name of names) {
    const line = lines.find(([sum, file]) => file === name && /^[0-9a-f]{64}$/i.test(sum))
    if (line) return { name, sum: line[0].toLowerCase() }
  }
  return null
}
