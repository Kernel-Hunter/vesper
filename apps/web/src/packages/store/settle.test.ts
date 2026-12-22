import { describe, expect, it, vi } from 'vitest'

// The store reads browser globals when it loads.
vi.stubGlobal('location', { hash: '', pathname: '/', search: '' })
vi.stubGlobal('document', { hidden: true, addEventListener: vi.fn() })
vi.stubGlobal('window', { addEventListener: vi.fn() })
const { settleTools } = await import('./store')

const step = { id: '1', name: 'run_command', args: {}, at: 0, n: 0 }

describe('settleTools', () => {
  it('closes a command that was stopped before it printed anything', () => {
    const t = settleTools([step])[0]!
    expect(t.output).toBe('(stopped)')
    expect(t.ok).toBe(false)
  })

  it('keeps what a stopped command had printed', () => {
    const t = settleTools([{ ...step, live: 'half way' }])[0]!
    expect(t.output).toBe('half way\n(stopped)')
    expect(t.live).toBeUndefined()
  })

  it('leaves a finished step alone and refuses a waiting approval', () => {
    const [done, waiting] = settleTools([
      { ...step, output: 'ok', ok: true },
      { ...step, id: '2', approval: { id: 'a' } as never },
    ])
    expect(done).toMatchObject({ output: 'ok', ok: true })
    expect(waiting!.approval?.answer).toBe('no')
  })
})
