import { memo, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { thumbUrl } from '../../entities/api'
import { shortName, splitName } from '../../entities/images'
import { imageId, imageRef, isActive, type BatchRecord, type ImageEntry, type ImageStatus } from '../../entities/types'
import { formatCount } from '../../shared/format'
import { Ban, Check, CircleAlert, CircleDashed, FolderInput, ListChecks, SquareDashed, Trash2, type Icon } from '../../shared/icons'
import { textScale } from '../../shared/page'
import { TipButton } from '../../shared/tip'
import { useProject } from '../workspace/useProject'
import { MoveDialog } from './MoveDialog'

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
  const [head, tail] = splitName(name)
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
export function ImageList({ projectId, images, batchNames, currentId, onOpen, onDelete, onMove }: {
  projectId: string
  images: readonly ImageEntry[]
  /** 每一批叫什么；列表里只有一批的是 null。 */
  batchNames: ReadonlyMap<string, string> | null
  currentId: string | null
  onOpen: (id: string) => void
  /** 问过以后再删。 */
  onDelete: (ids: string[]) => void
  /** 真的去挪，返回挪到了哪一批。没挪成就抛出来。 */
  onMove: (ids: string[], choose: () => Promise<BatchRecord>) => Promise<BatchRecord>
}) {
  const { jobs } = useProject()
  const box = useRef<HTMLDivElement>(null)
  const [scroll, setScroll] = useState({ top: 0, height: 600 })
  const [row, setRow] = useState(() => ROW * textScale())
  const [picking, setPicking] = useState(false)
  const [picked, setPicked] = useState<ReadonlySet<string>>(new Set())
  const anchor = useRef<string | null>(null)
  /** 选好了，正在选挪到哪儿的图片。 */
  const [moving, setMoving] = useState<string[] | null>(null)
  /** 上次挪到了哪一批：一次挑不完的，接着挪不用再选。 */
  const lastTo = useRef<string | null>(null)
  const ids = useMemo(() => images.map(imageId), [images])
  const at = currentId === null ? -1 : ids.indexOf(currentId)
  // 只算列表里看得到的：被筛掉、删掉的不会跟着一起删
  const chosen = useMemo(() => ids.filter(id => picked.has(id)), [ids, picked])
  const homes = useMemo(() => new Set(chosen.map(id => imageRef(id).batch)), [chosen])
  const working = jobs.find(job => isActive(job) && job.batches.some(key => homes.has(key)))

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

  function clear() {
    setPicked(new Set())
    anchor.current = null
  }

  const first = Math.max(0, Math.floor(scroll.top / row) - SPARE)
  const last = Math.min(images.length, Math.ceil((scroll.top + scroll.height) / row) + SPARE)
  return <>
    <div className="list-bar">
      {picking ? <b role="status">已选 {formatCount(chosen.length)} 张</b> : <span className="muted">{formatCount(images.length)} 张</span>}
      {picking && <button type="button" className="text-button" onClick={() => setPicked(new Set(chosen.length === ids.length ? [] : ids))}>
        {chosen.length === ids.length && ids.length > 0 ? '全不选' : '全选'}</button>}
      {/* 进去、出来是同一个按钮：键盘按完，焦点还在原处 */}
      <TipButton className="text-button" hint={picking ? undefined : '勾几张，一起挪到另一批或者删掉。按住 Shift 点，中间的一起勾上'}
        disabled={!picking && images.length === 0} onClick={() => { setPicking(!picking); clear() }}>{picking ? '完成' : <><ListChecks />选择</>}</TipButton>
    </div>
    {picking && <div className="list-actions">
      <TipButton className="button button-small" disabled={chosen.length === 0} why={working && `选中的图片所在的批次正在${working.title}，做完才能挪`}
        onClick={() => setMoving(chosen)}><FolderInput />挪到另一批</TipButton>
      <TipButton className="text-button is-danger" disabled={chosen.length === 0} onClick={() => onDelete(chosen)}><Trash2 />删除</TipButton>
    </div>}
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
    {moving && <MoveDialog ids={moving} suggested={lastTo.current} onClose={() => setMoving(null)}
      onMove={async choose => { lastTo.current = (await onMove(moving, choose)).key; clear() }} />}
  </>
}
