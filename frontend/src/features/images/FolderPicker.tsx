import { useEffect, useState } from 'react'
import { CornerLeftUp, Folder, LoaderCircle } from 'lucide-react'
import { browseFolder } from '../../entities/api'
import type { ServerFolder } from '../../entities/types'
import { errorMessage, isAbort } from '../../shared/api'
import { formatCount } from '../../shared/format'
import { Banner, Dialog } from '../../shared/ui'

/** 一层一层地看服务器上的文件夹，选一个。能看到哪些由服务器的设置决定。 */
export function FolderPicker({ start, onPick, onClose }: {
  /** 从哪个文件夹开始看；打不开就从最上面开始。 */
  start: string | null
  onPick: (path: string) => void
  onClose: () => void
}) {
  // 放在对象里：打不开时再点一次同一个地方，也会重新去读
  const [place, setPlace] = useState({ path: start })
  const [folder, setFolder] = useState<ServerFolder | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    setLoading(true)
    browseFolder(place.path, controller.signal).then(found => {
      setFolder(found)
      setError(null)
      setLoading(false)
    }).catch(failure => {
      if (isAbort(failure)) return
      setError(errorMessage(failure))
      setLoading(false)
    })
    return () => controller.abort()
  }, [place])

  return <Dialog title="选服务器上的文件夹" onClose={onClose} wide>
    <div className="picker">
      <div className="picker-place">
        <button type="button" className="icon-button" aria-label="上一层" title="上一层" disabled={folder?.parent == null || loading}
          onClick={() => setPlace({ path: folder!.parent })}><CornerLeftUp size={17} /></button>
        <code className="path">{folder?.path ?? '服务器'}</code>
        {loading && <LoaderCircle size={16} className="spin" />}
      </div>
      {error && <Banner kind="error">{error} <button type="button" className="text-button" onClick={() => setPlace({ path: null })}>从头开始看</button></Banner>}
      <ul className="picker-list" aria-label="子文件夹">
        {folder?.folders.map(entry => <li key={entry.path}>
          <button type="button" disabled={loading} onClick={() => setPlace({ path: entry.path })}><Folder size={16} />{entry.name}</button>
        </li>)}
        {folder && folder.folders.length === 0 && <li className="muted">里面没有子文件夹了</li>}
      </ul>
    </div>
    <footer>
      {folder?.path && <span className="footer-left muted">{folder.images > 0 ? `这一层有 ${formatCount(folder.images)} 张图片` : '这一层没有图片（子文件夹里的也会导入）'}</span>}
      <button type="button" className="button" onClick={onClose}>取消</button>
      <button type="button" className="button button-primary" disabled={!folder?.path || loading}
        onClick={() => { onPick(folder!.path!); onClose() }}>用这个文件夹</button>
    </footer>
  </Dialog>
}
