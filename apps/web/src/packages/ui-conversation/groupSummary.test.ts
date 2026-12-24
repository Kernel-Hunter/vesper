import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ToolStep } from '../store/store'

const step = (name: string, path: string): ToolStep => ({ id: path + name, name, args: { path }, at: 0, n: 0, output: 'ok', ok: true })

describe('groupSummary', () => {
  afterEach(() => { vi.unstubAllGlobals(); vi.resetModules() })

  it('counts files, not edits', async () => {
    vi.stubGlobal('location', { hash: '', pathname: '/', search: '' })
    vi.stubGlobal('document', { hidden: true, addEventListener: vi.fn() })
    vi.stubGlobal('window', { addEventListener: vi.fn() })
    const { groupSummary, summary } = await import('./ToolRow')
    expect(groupSummary([step('edit_file', 'a.py'), step('edit_file', 'a.py'), step('read_file', 'a.py')])).toBe('Edited a file, read a file')
    expect(groupSummary([step('edit_file', 'a.py'), step('write_file', 'b.py')])).toBe('Edited 2 files')
    const helper = (output: string): ToolStep => ({ ...step('subagent', ''), output })
    expect(groupSummary([helper('[changed: a.py +1 -0, b.py +2 -2]\n\nDone.\n\n(helper 1: 3 steps.)'), step('edit_file', 'a.py')])).toBe('Edited 2 files')
    expect(groupSummary([helper('Found it.\n\n(helper 1: 3 steps.)')])).toBe('Searched once')
    const own = { ...helper('Fine.'), args: { task: 't', agent: 'writer' } }
    expect(groupSummary([own, step('read_file', 'a.py')])).toBe('Asked an agent, read a file')
    expect(groupSummary([own, own])).toBe('Asked 2 agents')
    const text = 'Interrupted by the user before this finished. [changed: a.py +1 -0]'
    expect(summary({ ...helper(text), ok: false })).toBe('Stopped')
    expect(summary({ ...helper('Error: the model failed. [changed: a.py +1 -0]'), ok: false })).toBe('the model failed.')
    expect(groupSummary([step('run_command', ''), step('run_command', '')])).toBe('Ran 2 commands')
  })
})
