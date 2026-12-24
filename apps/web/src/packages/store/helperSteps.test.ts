import { describe, expect, it } from 'vitest'
import type { ToolStep } from './store'
import { stepOf } from './helperSteps'

const step = (id: string, name: string, more: Partial<ToolStep> = {}): ToolStep => ({ id, name, args: {}, at: 0, n: 0, ...more })

describe('which step an event belongs to', () => {
  it('is the helper that asks, even while the agent edits a file of its own', () => {
    const tools = [step('s0', 'subagent'), step('s1', 'subagent'), step('m', 'edit_file')]
    expect(stepOf(tools, { tool: 'edit_file', call: 's0' })).toBe(0)
    expect(stepOf(tools, { tool: 'edit_file' })).toBe(2)
  })
  it('takes the second question of a helper once the first is answered, and never two at once', () => {
    const asked = { id: 'a', kind: 'edit' as const, tool: 'edit_file' }
    expect(stepOf([step('s0', 'subagent', { approval: { ...asked, answer: 'yes' } })], { tool: 'run_command', call: 's0' }, true)).toBe(0)
    expect(stepOf([step('s0', 'subagent', { approval: asked })], { tool: 'run_command', call: 's0' }, true)).toBe(-1)
    expect(stepOf([step('m', 'edit_file', { approval: { ...asked, answer: 'yes' } })], { tool: 'edit_file' }, true)).toBe(-1)
  })
  it('is none when the step has ended', () => {
    expect(stepOf([step('s0', 'subagent', { output: 'done' })], { tool: 'edit_file', call: 's0' })).toBe(-1)
  })
})
