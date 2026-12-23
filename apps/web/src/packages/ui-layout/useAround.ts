import { useCallback, useEffect, useRef } from 'react'
import { api, type PullRequest } from '../connection/api'
import { currentBusy, currentChat, getState, noteAround, notePull, useStore } from '../store/store'

/** The folder a chat works in. */
export const useWorkspace = (): string => {
  const home = useStore(s => s.server?.home ?? '')
  return useStore(s => currentChat(s)?.cwd ?? s.server?.settings.workspace ?? '') || home
}

/** Keeps `around` and `pull` in the store up to date for the open chat. Mounted once; asks again and again only while `watching`. */
export function useWatchAround(watching: boolean): void {
  const workspace = useWorkspace()
  const chatId = useStore(s => currentChat(s)?.id ?? '')
  const busy = useStore(currentBusy)
  const connected = useStore(s => s.connected)
  const turn = useRef(0)
  const load = useCallback(async (): Promise<void> => {
    if (!workspace) return
    const mine = ++turn.current
    try { const got = await api.surroundings(workspace, chatId); if (mine === turn.current) noteAround(got) } catch { /* the engine is starting or away: keep what is known */ }
  }, [workspace, chatId])
  const place = useRef(workspace)
  place.current = workspace
  const loadPull = useCallback((): void => {
    const show = (p: PullRequest | null): void => { if (place.current === workspace) notePull(p) } // a slow answer may be about the folder before
    api.pullRequest(workspace).then(show, () => show(null))
  }, [workspace])
  useEffect(() => { noteAround(null); notePull(null) }, [workspace])
  useEffect(() => { const now = getState().around; if (now) noteAround({ ...now, running: [] }) }, [chatId]) // commands belong to their chat, and so do their numbers
  useEffect(() => {
    if (!connected) return
    void load()
    if (watching) loadPull()
    // Commands and other programs change files too: look again while an answer runs, and when the window comes back.
    let timer: ReturnType<typeof setTimeout> | undefined
    let live = true
    const tick = (): void => { timer = setTimeout(() => { void (document.hidden ? Promise.resolve() : load()).then(() => { if (live) tick() }) }, busy ? 4000 : 20000) }
    if (watching) tick()
    const back = (): void => { void load(); if (watching) loadPull() }
    window.addEventListener('focus', back)
    window.addEventListener('vesper:git-changed', back)
    return () => { live = false; clearTimeout(timer); window.removeEventListener('focus', back); window.removeEventListener('vesper:git-changed', back) }
  }, [load, loadPull, busy, connected, watching])
}
