import { describe, expect, it } from 'vitest'
import { markUndone, parseTasks, turnsToMessages } from './history'

describe('turnsToMessages', () => {
  it('knows which answer is a plan', () => {
    const parts = [{ type: 'text' as const, text: '1. Do it' }]
    expect(turnsToMessages([{ role: 'assistant', parts, plan: true }, { role: 'assistant', parts }]).map(m => m.plan)).toEqual([true, undefined])
  })
  it('rebuilds a saved conversation in order: thinking, tool calls, text', () => {
    const msgs = turnsToMessages([
      { role: 'user', text: 'fix it' },
      {
        role: 'assistant',
        parts: [
          { type: 'reasoning', text: 'look first' },
          { type: 'tool', id: 'c1', name: 'read_file', args: { path: 'a.py' }, output: '1\tx', ok: true },
          { type: 'text', text: 'Found it.' },
          { type: 'tool', id: 'c2', name: 'run_command', args: { command: 'pytest' }, output: null, ok: null },
          { type: 'text', text: 'Done.' },
        ],
      },
    ])
    expect(msgs.map(m => m.role)).toEqual(['user', 'bot'])
    const bot = msgs[1]!
    expect(bot.text).toBe('Found it.\n\nDone.')
    expect(bot.thoughts).toEqual([{ at: 0, n: 0, text: 'look first' }])
    expect(bot.tools.map(t => [t.name, t.at, t.n, t.ok])).toEqual([['read_file', 0, 1, true], ['run_command', 9, 2, false]])
    expect(bot.tools[1]!.output).toMatch(/Stopped/)
  })

  it('says a stopped answer the way it was said live', () => {
    const text = (t: string) => turnsToMessages([{ role: 'assistant', parts: [{ type: 'text', text: t }] }])[0]!.text
    expect(text('one two\n\n[stopped]')).toBe('one two\n\n_Stopped._')
    expect(text('one\n\n[cut off by an error]')).toBe('one\n\n_Cut off by an error._')
    expect(text('it printed [stopped]')).toBe('it printed [stopped]')
  })
})

describe('parseTasks', () => {
  it('reads a mark whose first bracket is missing', () => {
    expect(parseTasks('>] fix\nx] read\n ] test\n] ship\n> quoted').map(t => [t.text, t.status])).toEqual([['fix', 'active'], ['read', 'done'], ['test', 'pending'], ['ship', 'pending'], ['> quoted', 'pending']])
  })
  it('reads the marks a model writes', () => {
    expect(parseTasks('[x] read the code\n- [>] fix the bug\n2. [ ] run the tests\nplain line')).toEqual([
      { text: 'read the code', status: 'done' },
      { text: 'fix the bug', status: 'active' },
      { text: 'run the tests', status: 'pending' },
      { text: 'plain line', status: 'pending' },
    ])
    expect(parseTasks(undefined)).toEqual([])
  })
})

describe('markUndone', () => {
  it('marks only the answers to those messages', () => {
    const msgs = turnsToMessages([
      { role: 'user', text: 'a', turn: 'vesper-turn-1' }, { role: 'assistant', parts: [] },
      { role: 'user', text: 'b', turn: 'vesper-turn-2' }, { role: 'assistant', parts: [], undone: true },
      { role: 'user', text: 'c' }, { role: 'assistant', parts: [] },
    ])
    expect(msgs.map(m => !!m.undone)).toEqual([false, false, false, true, false, false])
    expect(markUndone(msgs, { 'vesper-turn-1': false }).map(m => m.undone ?? false)).toEqual([false, 'partly', false, true, false, false])
  })
})
