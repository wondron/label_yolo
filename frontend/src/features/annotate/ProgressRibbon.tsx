import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from 'react'
import { thumbUrl } from '../../entities/api'
import type { ImageEntry, ImageStatus } from '../../entities/types'
import { formatCount } from '../../shared/format'

const HEIGHT = 20
/** 每种状态占多高、什么颜色：标好的顶到头，跳过的矮一截，没标的只剩一条底。 */
const LOOK: Record<ImageStatus, { height: number; color: string }> = {
  done: { height: 1, color: '--bar-done' },
  skipped: { height: 0.5, color: '--bar-skipped' },
  suggested: { height: 1, color: '--bar-suggested' },
  pending: { height: 0.2, color: '--bar-pending' },
}
const NAMES: Record<ImageStatus, string> = { done: '已标', skipped: '跳过', suggested: '等你确认', pending: '未标' }

/**
 * 进度带：列表里每张图一格，从左到右就是列表的顺序。标到哪儿、中间哪一段空着、模型标的在哪儿，一眼看得出来；
 * 点一下跳过去。
 */
export function ProgressRibbon({ projectId, images, current, onJump }: {
  projectId: string
  images: readonly ImageEntry[]
  /** 正在看的是第几张，从 0 开始；不在列表里是 -1。 */
  current: number
  onJump: (index: number) => void
}) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const [width, setWidth] = useState(0)
  /** 鼠标停在第几张上。 */
  const [pointed, setPointed] = useState<number | null>(null)
  /** 键盘走到了这里：没有鼠标，就显示正在看的这一张。 */
  const [focused, setFocused] = useState(false)
  const total = images.length

  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => setWidth(Math.round(entry.contentRect.width)))
    observer.observe(canvas.current!)
    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    const element = canvas.current!
    const context = element.getContext('2d')
    if (!context || !width) return
    const ratio = window.devicePixelRatio || 1
    element.width = width * ratio
    element.height = HEIGHT * ratio
    context.scale(ratio, ratio)
    context.clearRect(0, 0, width, HEIGHT)
    const style = getComputedStyle(element)
    const colors = Object.fromEntries(Object.entries(LOOK).map(([status, look]) => [status, style.getPropertyValue(look.color)]))
    const step = width / total
    const gap = step >= 5 ? 1 : 0 // 图少的时候格子之间留条缝，数得出来
    // 图多的时候一个像素里有好几张：没标的先画、待确认的最后画，少见的不会被盖住
    for (const status of ['pending', 'skipped', 'done', 'suggested'] as const) {
      context.fillStyle = colors[status]
      const height = Math.round(HEIGHT * LOOK[status].height)
      images.forEach((image, index) => {
        if (image.status === status) context.fillRect(index * step, HEIGHT - height, Math.max(step - gap, 0.75), height)
      })
    }
    // 换了一批的地方留一道白
    context.fillStyle = style.getPropertyValue('--panel')
    images.forEach((image, index) => {
      if (index > 0 && image.batch !== images[index - 1].batch) context.fillRect(index * step - 1, 0, 2, HEIGHT)
    })
  }, [images, width, total])

  function indexAt(event: PointerEvent): number {
    const bounds = canvas.current!.getBoundingClientRect()
    return Math.min(Math.max(Math.floor(((event.clientX - bounds.left) / bounds.width) * total), 0), total - 1)
  }

  function onKeyDown(event: KeyboardEvent) {
    const page = Math.max(1, Math.round(total / 20))
    const target = { Home: 0, End: total - 1, PageUp: current - page, PageDown: current + page }[event.key]
    if (target === undefined) return
    event.preventDefault()
    onJump(Math.min(Math.max(target, 0), total - 1))
  }

  const place = (index: number) => `${((index + 0.5) / Math.max(total, 1)) * 100}%`
  const told = pointed ?? (focused && current >= 0 ? current : null)
  const image = told === null ? null : images[told]
  const now = images[current]
  return <div className="ribbon" role="slider" tabIndex={0} aria-label="进度带，跳到第几张" aria-valuemin={1} aria-valuemax={Math.max(total, 1)}
    aria-valuenow={current + 1} aria-valuetext={`第 ${current + 1} 张，共 ${total} 张${now ? `，${NAMES[now.status]}` : ''}`} onKeyDown={onKeyDown}
    onFocus={event => setFocused(event.currentTarget.matches(':focus-visible'))} onBlur={() => setFocused(false)}
    onPointerMove={event => setPointed(total > 0 ? indexAt(event) : null)} onPointerLeave={() => setPointed(null)} onPointerCancel={() => setPointed(null)}
    onPointerUp={event => { if (total > 0) onJump(indexAt(event)) }}>
    <canvas ref={canvas} style={{ height: HEIGHT }} aria-hidden="true" />
    {current >= 0 && <span className="ribbon-here" style={{ left: place(current) }} />}
    {image && <div className="ribbon-tip" aria-hidden="true" style={{ left: `clamp(80px, ${place(told!)}, calc(100% - 80px))` }}>
      <img src={thumbUrl(projectId, image)} alt="" />
      <span>第 {formatCount(told! + 1)} 张，{NAMES[image.status]}</span>
    </div>}
  </div>
}
