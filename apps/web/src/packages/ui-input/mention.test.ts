import { describe, expect, it } from 'vitest'
import { firstChoice, mentionAt, withMention } from './mention'

const at = (text: string) => mentionAt(text.replace('|', ''), text.indexOf('|'))

describe('mentionAt', () => {
  it('finds the path being typed at the caret', () => {
    expect(at('fix @src/a|')).toEqual({ start: 4, query: 'src/a' })
    expect(at('@|')).toEqual({ start: 0, query: '' })
    expect(at('see (@read| and more')).toEqual({ start: 5, query: 'read' })
    expect(at('open @"my no|')).toEqual({ start: 5, query: 'my no' })
  })
  it('leaves everything else alone', () => {
    for (const text of ['mail me@site|', 'done @a.py |', '@a.py| '.replace('| ', ' |'), 'see @https://x.y|', '@"my notes.md"|', 'no|', '@a\n|'])
      expect(at(text)).toBeNull()
  })
})

describe('firstChoice', () => {
  const hit = (path: string) => ({ path, folder: path.endsWith('/'), mention: `@${path}` })
  it('chooses what clearly fits', () => {
    expect(firstChoice('app', [hit('src/App.tsx')])).toBe(0)
    expect(firstChoice('', [hit('src/')])).toBe(0)
    expect(firstChoice('src\\app', [hit('src/app.ts')])).toBe(0) // as typed on Windows
  })
  it('chooses nothing when Enter should send: a person, a folder that is complete, no hit', () => {
    expect(firstChoice('bob', [hit('src/blob.ts')])).toBe(-1)
    expect(firstChoice('src/', [hit('src/app.ts')])).toBe(-1)
    expect(firstChoice('x', [])).toBe(-1)
    expect(firstChoice('~', [hit('~/Desktop/')])).toBe(-1) // git's HEAD @~
  })
})

describe('withMention', () => {
  const file = { path: 'src/app.ts', folder: false, mention: '@src/app.ts' }
  it('puts the file in place of what was typed, with one space after it', () => {
    expect(withMention('fix @ap', { start: 4 }, 7, file)).toEqual({ text: 'fix @src/app.ts ', caret: 16 })
    expect(withMention('fix @ap now', { start: 4 }, 7, file)).toEqual({ text: 'fix @src/app.ts now', caret: 16 })
  })
  it('stays inside a folder, so that the next name can follow', () => {
    const folder = { path: 'src/', folder: true, mention: '@src/' }
    expect(withMention('@s', { start: 0 }, 2, folder)).toEqual({ text: '@src/', caret: 5 })
    const quoted = { path: 'my dir/', folder: true, mention: '@"my dir/"' }
    expect(withMention('@m', { start: 0 }, 2, quoted)).toEqual({ text: '@"my dir/" ', caret: 11 })
  })
})
