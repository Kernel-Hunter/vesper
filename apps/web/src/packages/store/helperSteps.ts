import type { ToolStep } from './store'

/** The step an event is about: the helper's call or the agent's own one it names, else the newest step of that tool
 *  that still runs. -1 for none. `asks`: it is a question, which a step takes only when no other one waits there. */
export function stepOf(tools: ToolStep[], event: { tool: string; call?: string; step?: string }, asks = false): number {
  const newest = (fits: (t: ToolStep) => boolean): number => tools.map(t =>
    t.output === undefined && fits(t) && !(asks && t.approval && t.approval.answer === undefined)).lastIndexOf(true)
  if (event.call) return newest(t => t.id === event.call)
  const named = event.step ? newest(t => t.id === event.step) : -1
  if (named >= 0) return named
  const fresh = newest(t => t.name === event.tool && !(asks && t.approval))
  return fresh >= 0 ? fresh : newest(t => t.name === event.tool) // a question must show somewhere: the answer waits for it
}
