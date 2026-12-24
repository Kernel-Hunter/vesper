// The page gets native pickers, explicit folder/window actions and dropped-file paths;
// it gets no general Node.js or Electron access.

import { contextBridge, ipcRenderer, webUtils } from 'electron'

contextBridge.exposeInMainWorld('vesperDesktop', {
  pickFolder: (): Promise<string | null> => ipcRenderer.invoke('vesper:pick-folder'),
  pickFiles: (): Promise<string[]> => ipcRenderer.invoke('vesper:pick-files'),
  openSessionWindow: (id: string): Promise<boolean> => ipcRenderer.invoke('vesper:open-session-window', id),
  openFolder: (path: string, target: 'finder' | 'vscode'): Promise<boolean> => ipcRenderer.invoke('vesper:open-folder', path, target),
  pathForFile: (file: File): string => webUtils.getPathForFile(file),
  updateState: (check = false): Promise<unknown> => ipcRenderer.invoke('vesper:update-state', check),
  setScheme: (scheme: 'system' | 'light' | 'dark'): void => ipcRenderer.send('vesper:scheme', scheme),
  /** Tells the app which saved chat this window shows, so that it sends no notification for it. */
  showing: (id: string | null): void => ipcRenderer.send('vesper:showing', id),
  /** Called with a chat's id when the user clicks its notification. */
  onOpenSession: (open: (id: string) => void): void => { ipcRenderer.on('vesper:open-session', (_event, id: string) => open(id)) },
  installUpdate: (): Promise<{ ok: boolean; error?: string }> => ipcRenderer.invoke('vesper:update-install'),
})
