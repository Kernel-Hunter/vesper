import { describe, expect, it } from 'vitest'
import type { ToolStep } from '../store/store'
import { argsDiff, changedFiles, diffStats, withoutChanged } from './diffStats'

const step = (over: Partial<ToolStep>): ToolStep => ({ id: '1', name: 'edit_file', args: {}, at: 0, n: 0, ok: true, output: 'ok', ...over })

describe('diffStats', () => {
  it('counts added and removed lines, not the file headers', () => {
    expect(diffStats(step({ diff: '--- a/x\n+++ b/x\n@@ -1 +1,2 @@\n-old\n+new\n+more' }))).toEqual({ add: 2, del: 1 })
  })
  it('falls back to the edit arguments', () => {
    expect(diffStats(step({ args: { old_string: 'a\nb', new_string: 'c' } }))).toEqual({ add: 1, del: 2 })
  })
  it('has nothing to say about other tools or writes that changed nothing', () => {
    expect(diffStats(step({ name: 'read_file' }))).toBeNull()
    expect(diffStats(step({ name: 'write_file', args: { content: 'x' }, output: 'x already has this content; nothing changed.' }))).toBeNull()
  })
})

describe('changedFiles', () => {
  it('knows edits, and commands that name what they changed', () => {
    const run = (output: string, ok = true): boolean => changedFiles(step({ name: 'run_command', output, ok }))
    expect(run('exit code 0 (no output) [changed: a.py, b.py]')).toBe(true)
    expect(run('exit code 0 [changed: a.py]\nformatted')).toBe(true)
    expect(run('Error: The user stopped this command. [changed: a.py]\nhalf', false)).toBe(true)
    expect(run('exit code 0\n[changed: a.py]')).toBe(false) // printed by the command, not by Vesper
    expect(run('exit code 0\nsaid\nx [changed: a.py]')).toBe(false)
    expect(changedFiles(step({ ok: false }))).toBe(false)
    expect(changedFiles(step({}))).toBe(true)
  })
})

describe('withoutChanged', () => {
  it('drops the line that lists the files and nothing else', () => {
    expect(withoutChanged('[changed: a.py +1 -0]\n\nDone.')).toBe('Done.')
    expect(withoutChanged('Error: the model failed. [changed: a.py +1 -0]\n\nmore')).toBe('Error: the model failed.\n\nmore')
    expect(withoutChanged('Interrupted by the user [changed: a.py +1 -0]')).toBe('Interrupted by the user')
    expect(withoutChanged('I wrote\n[changed: a.py +1 -0]')).toBe('I wrote\n[changed: a.py +1 -0]')
  })
})

it('does not count the lines that an edit only repeats', () => {
  const edit = (old_string: string, new_string: string): string => argsDiff({ name: 'edit_file', args: { old_string, new_string } } as never)
  expect(edit('    return a + b\n', '    return a + b\n\n\ndef sub(a, b):\n    return a - b\n')).toBe('     return a + b\n+\n+\n+def sub(a, b):\n+    return a - b')
  expect(edit('a\nb\nc', 'a\nB\nc')).toBe(' a\n-b\n+B\n c')
  expect(edit('a\na', 'a')).toBe(' a\n-a')
})
