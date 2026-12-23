import { useCallback, useState, type MouseEvent, type ReactNode } from 'react'
import { isDesktop, openFolderIn, pickFolder, toast } from '../store/store'
import { Menu } from '../ui-primitives/Menu'

/** Opens a menu at the button that was clicked, below or `above` it; a second click closes it. */
export function useMenuAt(above = false) {
  const [at, setAt] = useState<{ x: number; y: number } | null>(null)
  const close = useCallback(() => setAt(null), [])
  const toggle = (e: MouseEvent<HTMLButtonElement>): void => {
    if (at) return close()
    const r = e.currentTarget.getBoundingClientRect()
    setAt({ x: r.left, y: above ? r.top - 6 : r.bottom + 4 })
  }
  return { at, close, button: { 'aria-haspopup': 'menu' as const, 'aria-expanded': !!at, onClick: toggle } }
}

export function FolderMenu({ workspace, at, above, onClose }: { workspace: string; at: { x: number; y: number } | null; above?: boolean; onClose: () => void }): ReactNode {
  const mac = /Mac/.test(navigator.userAgent)
  return at && <Menu label="Folder" x={at.x} y={at.y} above={above} onClose={onClose} sections={[{ items: [
    { label: 'Work in another folder…', onSelect: () => void pickFolder() },
    ...(isDesktop() ? [
      { label: mac ? 'Show in Finder' : 'Show in the file manager', onSelect: () => void openFolderIn(workspace, 'finder') },
      { label: 'Open in VS Code', onSelect: () => void openFolderIn(workspace, 'vscode') }] : []),
    { label: 'Copy path', onSelect: () => { void navigator.clipboard.writeText(workspace).then(() => toast('Path copied'), () => toast('Could not copy the path.', 'error')) } },
  ] }]} />
}
