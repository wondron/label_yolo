import { memo, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { thumbUrl } from '../../entities/api'
import { imageId, type ImageEntry, type ImageStatus } from '../../entities/types'
import { formatCount } from '../../shared/format'
import { Ban, Check, CircleAlert, CircleDashed, ListChecks, SquareDashed, Trash2, type Icon } from '../../shared/icons'
import { textScale } from '../../shared/page'

/** 一行多高，按平常的字号算。 */
const ROW = 70
/** 屏幕外面上下各多画几行，滚动时不露白。 */
const SPARE = 6

const STATES: Record<ImageStatus, { icon: Icon; text: string }> = {
  pending: { icon: CircleDashed, text: '未标' },
  suggested: { icon: CircleAlert, text: '等你确认' },
  done: { icon: Check, text: '已标' },
  skipped: { icon: Ban, text: '跳过' },
}
const NO_TARGET = { icon: SquareDashed, text: '无目标' }

/** 去掉后面的内容指纹，剩下原来的文件名；视频的帧显示帧号。 */
export function shortName({ batch, name }: Pick<ImageEntry, 'batch' | 'name'>): string {
  if (name.startsWith(`${batch}_`)) return `第 ${Number(name.slice(batch.length + 1))} 帧`
  return name.replace(/_[0-9a-f]{12}$/, '')
}

const Row = memo(function Row({ projectId, image, batchName, top, height, current, picked, onOpen, onToggle }: {
  projectId: string
  image: ImageEntry
  /** 只有一批、或者只看一批的时候不用写。 */
  batchName: string | null
  top: number
  height: number
  current: boolean
  /** 不在挑图片时是 null。 */
  picked: boolean | null
  onOpen: (id: string) => void
  onToggle: (id: string, range: boolean) => void
}) {
  const id = imageId(image)
  const name = shortName(image)
  // 一行放不下时从中间省略，最后几个字一直留着：同一台相机拍的，往往只有那几个字不一样
  const [, head, tail] = /^(.+)(.{6})$/su.exec(name) ?? [null, '', name]
  const { icon: Icon, text } = image.status === 'done' && !image.has_boxes ? NO_TARGET : STATES[image.status]
  return <button type="button" className={`row is-${image.status} ${picked ? 'is-picked' : ''}`} style={{ top, height }} title={image.name}
    aria-current={current ? 'true' : undefined} {...(picked === null ? {} : { role: 'checkbox', 'aria-checked': picked })}
    onClick={event => picked === null ? onOpen(id) : onToggle(id, event.shiftKey)}>
    {picked !== null && <span className="tick" aria-hidden="true">{picked && <Check />}</span>}
    <img src={thumbUrl(projectId, image)} alt="" loading="lazy" decoding="async" />
    {/* 拆成两截是给眼睛看的，直接念的话中间会断开 */}
    <span className="visually-hidden">{name}</span>
    <span className="row-text"><b aria-hidden="true"><span>{head}</span>{tail}</b>{batchName !== null && <small>{batchName}</small>}<small className="row-state"><Icon />{text}</small></span>
  </button>
})

/** 图片列表。几万张也只画看得见的那几行。 */
export function ImageList({ projectId, images, batchNames, currentId, onOpen, onDelete }: {
  projectId: string
  images: readonly ImageEntry[]
  /** 每一批叫什么；列表里只有一批的是 null。 */
  batchNames: ReadonlyMap<string, string> | null
  currentId: string | null
  onOpen: (id: string) => void
  /** 问过以后再删。 */
  onDelete: (ids: string[]) => void
}) {
  const box = useRef<HTMLDivElement>(null)
  const [scroll, setScroll] = useState({ top: 0, height: 600 })
  const [row, setRow] = useState(() => ROW * textScale())
  const [picking, setPicking] = useState(false)
  const [picked, setPicked] = useState<ReadonlySet<string>>(new Set())
  const anchor = useRef<string | null>(null)
  const ids = useMemo(() => images.map(imageId), [images])
  const at = currentId === null ? -1 : ids.indexOf(currentId)
  // 只算列表里看得到的：被筛掉、删掉的不会跟着一起删
  const chosen = useMemo(() => ids.filter(id => picked.has(id)), [ids, picked])

  useLayoutEffect(() => {
    const element = box.current!
    const observer = new ResizeObserver(() => {
      setScroll({ top: element.scrollTop, height: element.clientHeight })
      setRow(ROW * textScale())
    })
    observer.observe(element)
    return () => observer.disconnect()
  }, [])

  // 换了图，把它滚到看得见的地方
  useEffect(() => {
    const element = box.current!
    if (at < 0) return
    const top = at * row
    if (top < element.scrollTop) element.scrollTop = top
    else if (top + row > element.scrollTop + element.clientHeight) element.scrollTop = top + row - element.clientHeight
  }, [at, currentId, row])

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

  const first = Math.max(0, Math.floor(scroll.top / row) - SPARE)
  const last = Math.min(images.length, Math.ceil((scroll.top + scroll.height) / row) + SPARE)
  return <>
    <div className="list-bar">
      {picking ? <>
        <button type="button" className="text-button" onClick={() => setPicked(new Set(chosen.length === ids.length ? [] : ids))}>
          {chosen.length === ids.length && ids.length > 0 ? '全不选' : '全选'}</button>
        <button type="button" className="text-button is-danger" disabled={chosen.length === 0} onClick={() => onDelete(chosen)}>
          <Trash2 />删除 {formatCount(chosen.length)} 张</button>
        <button type="button" className="text-button" onClick={stopPicking}>完成</button>
      </> : <>
        <span className="muted">{formatCount(images.length)} 张</span>
        <button type="button" className="text-button" disabled={images.length === 0} onClick={() => setPicking(true)}><ListChecks />选择</button>
      </>}
    </div>
    <div className="list" ref={box} onScroll={event => setScroll({ top: event.currentTarget.scrollTop, height: event.currentTarget.clientHeight })}>
      <div style={{ height: images.length * row }}>
        {images.slice(first, last).map((image, offset) => {
          const id = ids[first + offset]
          return <Row key={id} projectId={projectId} image={image} batchName={batchNames?.get(image.batch) ?? null} top={(first + offset) * row} height={row}
            current={id === currentId} picked={picking ? picked.has(id) : null} onOpen={onOpen} onToggle={stableToggle} />
        })}
      </div>
      {images.length === 0 && <p className="muted list-empty">没有符合条件的图片</p>}
    </div>
  </>
}
