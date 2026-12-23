import { describe, expect, it } from 'vitest'
import { blankMsg } from '../store/history'
import { conversationChanges, editedFiles } from './changes'

describe('conversation changes', () => {
  it('omits unchanged writes, failed edits and undone answers', () => {
    const msg = blankMsg('bot')
    msg.tools = [
      { id: '1', name: 'write_file', args: { path: 'same.txt' }, at: 0, n: 0, ok: true, output: 'same.txt already has this content; nothing changed.' },
      { id: '2', name: 'edit_file', args: { path: 'failed.txt' }, at: 0, n: 1, ok: false },
      { id: '3', name: 'write_file', args: { path: 'new.txt' }, at: 0, n: 2, ok: true, output: 'Created new.txt (1 lines).' },
    ]
    expect(conversationChanges([msg])).toEqual([['new.txt', 'Written']])
    expect(conversationChanges([{ ...msg, undone: true }])).toEqual([])
  })
})

describe('the files of one answer', () => {
  const edit = (id: string, path: string, old_string: string, new_string: string) => ({ id, name: 'edit_file', args: { path, old_string, new_string }, at: 0, n: Number(id), ok: true })
  it('counts a file once, however it was named, and puts the most changed first', () => {
    const msg = blankMsg('bot')
    msg.tools = [edit('1', 'small.py', 'a', 'b'), edit('2', 'src/big.py', 'a', 'b\nc\nd'), edit('3', '/work/src/big.py', 'x', 'y'), edit('4', './src/big.py', 'x', 'y')]
    expect(editedFiles(msg, '/work')).toEqual([{ path: 'src/big.py', add: 5, del: 3 }, { path: 'small.py', add: 1, del: 1 }])
  })
  it('knows Windows paths, and a folder that only starts the same is another one', () => {
    const msg = blankMsg('bot')
    msg.tools = [edit('1', 'C:\\work\\a.py', 'a', 'b'), edit('2', 'C:\\workshop\\a.py', 'a', 'b'), edit('3', 'c:\\Work\\a.py', 'a', 'b')]
    expect(editedFiles(msg, 'C:\\work').map(f => f.path).sort()).toEqual(['C:/workshop/a.py', 'a.py'])
  })
  it('lists nothing when the answer was undone, and still lists a partly undone one', () => {
    const msg = { ...blankMsg('bot'), tools: [edit('1', 'a.py', 'a', 'b')] }
    expect(editedFiles({ ...msg, undone: true }, '')).toEqual([])
    expect(editedFiles({ ...msg, undone: 'partly' }, '')).toHaveLength(1)
  })
})
