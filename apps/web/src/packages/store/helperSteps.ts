import type { ToolStep } from './store'

/** The step an event is about: the helper's call it names, else the newest step of that tool that still runs. -1 for none.
 *  `asks`: it is a question, which a step takes only when no other one waits there. */
export function stepOf(tools: ToolStep[], event: { tool: string; call?: string }, asks = false): number {
  return tools.map(t => t.output === undefined && (event.call
    ? t.id === event.call && !(asks && t.approval && t.approval.answer === undefined)
    : t.name === event.tool && !(asks && t.approval))).lastIndexOf(true)
}
