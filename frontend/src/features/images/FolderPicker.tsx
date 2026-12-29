import { useEffect, useRef, useState } from 'react'
import { browseFolder } from '../../entities/api'
import type { ServerFolder } from '../../entities/types'
import { errorMessage, isAbort } from '../../shared/api'
import { Dialog } from '../../shared/dialog'
import { formatCount } from '../../shared/format'
import { CornerLeftUp, Folder, LoaderCircle } from '../../shared/icons'
import { TipButton } from '../../shared/tip'
import { Banner } from '../../shared/ui'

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
  const list = useRef<HTMLUListElement>(null)
  const use = useRef<HTMLButtonElement>(null)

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

  // 换了一层，刚才点的那一行没了：焦点放到新的第一行，到底了就放在「用这个文件夹」上
  useEffect(() => {
    if (folder) (list.current?.querySelector('button') ?? use.current)?.focus()
  }, [folder])

  /** 正在读的时候不理会，按钮也不变灰：变灰了焦点会丢。 */
  const go = (path: string | null) => { if (!loading) setPlace({ path }) }

  return <Dialog title="选服务器上的文件夹" onClose={onClose} wide>
    <div className="picker" aria-busy={loading} tabIndex={-1} data-autofocus>
      <div className="picker-place">
        <TipButton className="icon-button" label="上一层" disabled={folder?.parent == null} onClick={() => go(folder!.parent)}><CornerLeftUp /></TipButton>
        <span role="status"><code>{folder?.path ?? '服务器'}</code></span>
        {loading && <LoaderCircle className="spin" />}
      </div>
      {error && <Banner kind="error">{error} <button type="button" className="text-button" onClick={() => go(null)}>从头开始看</button></Banner>}
      <ul ref={list} className="picker-list" aria-label="子文件夹">
        {folder?.folders.map(entry => <li key={entry.path}>
          <button type="button" onClick={() => go(entry.path)}><Folder />{entry.name}</button>
        </li>)}
        {folder && folder.folders.length === 0 && <li className="muted">里面没有子文件夹了</li>}
      </ul>
    </div>
    <footer>
      {folder?.path && <span className="muted">{folder.images > 0 ? `这一层有 ${formatCount(folder.images)} 张图片` : '这一层没有图片（子文件夹里的也会导入）'}</span>}
      <button type="button" className="button" onClick={onClose}>取消</button>
      <button ref={use} type="button" className="button button-primary" disabled={!folder?.path}
        onClick={() => { if (!loading) { onPick(folder!.path!); onClose() } }}>用这个文件夹</button>
    </footer>
  </Dialog>
}
