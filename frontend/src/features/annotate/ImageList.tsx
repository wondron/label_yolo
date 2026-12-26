import { memo, useEffect, useLayoutEffect, useMemo, useRef, useState, type UIEvent } from 'react'
import { Trash2 } from 'lucide-react'
import { thumbUrl } from '../../entities/api'
import { imageId, type ImageEntry } from '../../entities/types'
import { formatCount } from '../../shared/format'

const ROW = 62
/** 屏幕外面上下各多画几行，滚动时不露白。 */
const SPARE = 6

function stateOf({ status, has_boxes }: ImageEntry): string {
  if (status === 'pending') return '未标'
  if (status === 'suggested') return '等你确认'
  if (status === 'skipped') return '跳过'
  return has_boxes ? '已标' : '无目标'
}

/** 去掉后面的内容指纹，剩下原来的文件名；视频的帧显示帧号。 */
export function shortName({ batch, name }: Pick<ImageEntry, 'batch' | 'name'>): string {
  if (name.startsWith(`${batch}_`)) return `第 ${Number(name.slice(batch.length + 1))} 帧`
  return name.replace(/_[0-9a-f]{12}$/, '')
}

const Row = memo(function Row({ projectId, image, top, current, picked, onOpen, onToggle }: {
  projectId: string
  image: ImageEntry
  top: number
  current: boolean
  /** 不在挑图片时是 null。 */
  picked: boolean | null
  onOpen: (id: string) => void
  onToggle: (id: string, range: boolean) => void
}) {
  const id = imageId(image)
  return <button type="button" className={`row is-${image.status} ${picked ? 'is-picked' : ''}`} style={{ top, height: ROW }} title={image.name}
    aria-current={current ? 'true' : undefined} {...(picked === null ? {} : { role: 'checkbox', 'aria-checked': picked })}
    onClick={event => picked === null ? onOpen(id) : onToggle(id, event.shiftKey)}>
    {picked !== null && <span className="tick" aria-hidden="true" />}
    <img src={thumbUrl(projectId, image)} alt="" loading="lazy" decoding="async" />
    <span><b>{shortName(image)}</b><small>{stateOf(image)}</small></span>
  </button>
})

/** 图片列表。几万张也只画看得见的那几行。 */
export function ImageList({ projectId, images, currentId, onOpen, onDelete }: {
  projectId: string
  images: readonly ImageEntry[]
  currentId: string | null
  onOpen: (id: string) => void
  /** 问过以后再删。 */
  onDelete: (ids: string[]) => void
}) {
  const box = useRef<HTMLDivElement>(null)
  const [scroll, setScroll] = useState({ top: 0, height: 600 })
  const [picking, setPicking] = useState(false)
  const [picked, setPicked] = useState<ReadonlySet<string>>(new Set())
  const anchor = useRef<string | null>(null)
  const ids = useMemo(() => images.map(imageId), [images])
  const at = currentId === null ? -1 : ids.indexOf(currentId)
  // 只算列表里看得到的：被筛掉、删掉的不会跟着一起删
  const chosen = useMemo(() => ids.filter(id => picked.has(id)), [ids, picked])

  useLayoutEffect(() => {
    const element = box.current!
    const observer = new ResizeObserver(() => setScroll({ top: element.scrollTop, height: element.clientHeight }))
    observer.observe(element)
    return () => observer.disconnect()
  }, [])

  // 换了图，把它滚到看得见的地方
  useEffect(() => {
    const element = box.current!
    if (at < 0) return
    const top = at * ROW
    if (top < element.scrollTop) element.scrollTop = top
    else if (top + ROW > element.scrollTop + element.clientHeight) element.scrollTop = top + ROW - element.clientHeight
  }, [at, currentId])

  function toggle(id: string, range: boolean) {
    const on = !picked.has(id)
    const next = new Set(picked)
    const from = range && anchor.current !== null ? ids.indexOf(anchor.current) : -1
    const to = ids.indexOf(id)
    // 按住 Shift：从上一次点的到这一张，整段一起
    for (const item of from >= 0 ? ids.slice(Math.min(from, to), Math.max(from, to) + 1) : [id]) {
      if (on) next.add(item)
      else next.delete(item)
    }
    anchor.current = id
    setPicked(next)
  }
  const toggleRef = useRef(toggle)
  useEffect(() => { toggleRef.current = toggle })
  const stableToggle = useMemo(() => (id: string, range: boolean) => toggleRef.current(id, range), [])

  function stopPicking() {
    setPicking(false)
    setPicked(new Set())
    anchor.current = null
  }

  const first = Math.max(0, Math.floor(scroll.top / ROW) - SPARE)
  const last = Math.min(images.length, Math.ceil((scroll.top + scroll.height) / ROW) + SPARE)
  return <>
    <div className="list-bar">
      {picking ? <>
        <button type="button" className="text-button" onClick={() => setPicked(new Set(chosen.length === ids.length ? [] : ids))}>
          {chosen.length === ids.length && ids.length > 0 ? '全不选' : '全选'}</button>
        <span className="muted">选了 {formatCount(chosen.length)} 张</span>
        <button type="button" className="text-button is-danger" disabled={chosen.length === 0} onClick={() => onDelete(chosen)}><Trash2 size={14} />删除</button>
        <button type="button" className="text-button" onClick={stopPicking}>完成</button>
      </> : <>
        <span className="muted">{formatCount(images.length)} 张</span>
        <button type="button" className="text-button" disabled={images.length === 0} title="挑几张一起删除" onClick={() => setPicking(true)}>选择</button>
      </>}
    </div>
    <div className="list" ref={box} onScroll={(event: UIEvent<HTMLDivElement>) => setScroll({ top: event.currentTarget.scrollTop, height: event.currentTarget.clientHeight })}>
      <div style={{ height: images.length * ROW }}>
        {images.slice(first, last).map((image, offset) => {
          const id = ids[first + offset]
          return <Row key={id} projectId={projectId} image={image} top={(first + offset) * ROW} current={id === currentId}
            picked={picking ? picked.has(id) : null} onOpen={onOpen} onToggle={stableToggle} />
        })}
      </div>
      {images.length === 0 && <p className="muted list-empty">没有符合条件的图片</p>}
    </div>
  </>
}
