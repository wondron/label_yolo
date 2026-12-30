import {
  useCallback, useEffect, useImperativeHandle, useLayoutEffect, useMemo, useRef, useState, type PointerEvent, type ReactNode, type Ref,
} from 'react'
import { classColor, classTextColor, className } from '../../entities/classes'
import { LoaderCircle, Maximize, Maximize2, Minimize2, Minus, Plus } from '../../shared/icons'
import { isChoosingWord } from '../../shared/keyboard'
import { TipButton } from '../../shared/tip'
import { editorBox, type EditorBox } from './editor'
import {
  HANDLES, boxAt, boxBetween, clamp, contains, fitViewport, isLargeEnough, moveBox, resizeBox, setScale, toFraction, toScreen,
  type Handle, type Point, type Size, type Viewport,
} from './geometry'

/** 按下以后要移动几个屏幕像素才算拖，不然算点一下。 */
const DRAG_THRESHOLD = 3
const DRAFT_ID = 'draft'

type Drag =
  | { kind: 'pan'; from: Point; viewport: Viewport }
  | { kind: 'draw'; from: Point; started: boolean }
  | { kind: 'move'; from: Point; started: boolean; box: EditorBox }
  | { kind: 'resize'; handle: Handle; box: EditorBox }

export interface BoxCanvasHandle {
  /** 整张图放进画布。 */
  fit: () => void
  /** 鼠标正按着：在画、在挪、在拖画面。 */
  isDragging: () => boolean
}

interface Props {
  ref?: Ref<BoxCanvasHandle>
  imageUrl: string
  boxes: readonly EditorBox[]
  /** 这些框是模型标的，还没人确认。 */
  suggested: boolean
  classes: readonly string[]
  selectedId: string | null
  /** 接下来画的框是哪一类；还没有类别时是 null。 */
  activeClassId: number | null
  /** 只能看：标注还没读到。 */
  disabled: boolean
  /** 暂时不显示框，看清被挡住的画面。 */
  hideBoxes: boolean
  onSelect: (id: string | null) => void
  /** 做完了一个改动：画好、挪好、拉好一个框。 */
  onChange: (boxes: readonly EditorBox[], selectedId: string) => void
  onClassMissing: () => void
  /** imageUrl 的画面已经显示出来了。 */
  onShown: () => void
  /** 浮在画布上面的：出错了要人处理。放在画布里，全屏时也看得到。 */
  children?: ReactNode
}

/**
 * 图片和上面的框。拖动是画框；在选中的框里拖是挪动，拖它的边角是改大小；点一下是选中。
 * 按住 Shift 拖一定是画新框。滚轮缩放，按住空格或中键拖动画面。
 */
export function BoxCanvas({
  ref, imageUrl, boxes, suggested, classes, selectedId, activeClassId, disabled, hideBoxes, onSelect, onChange, onClassMissing,
  onShown, children,
}: Props) {
  const root = useRef<HTMLDivElement>(null)
  const surface = useRef<HTMLDivElement>(null)
  const horizontal = useRef<SVGLineElement>(null)
  const vertical = useRef<SVGLineElement>(null)
  const [fullscreen, setFullscreen] = useState(false)
  const [container, setContainer] = useState<Size>({ width: 0, height: 0 })
  // 下一张读到之前留着这一张：一张张翻的时候不闪，缩放也不丢
  const [image, setImage] = useState<(Size & { url: string }) | null>(null)
  const [failedUrl, setFailedUrl] = useState<string | null>(null)
  const [viewport, setViewport] = useState<Viewport | null>(null)
  const [draft, setDraft] = useState<EditorBox | null>(null)
  const [spaceHeld, setSpaceHeld] = useState(false)
  const [panning, setPanning] = useState(false)
  const [hoveredId, setHoveredId] = useState<string | null>(null)
  const [zoomText, setZoomText] = useState<string | null>(null)
  const drag = useRef<Drag | null>(null)
  const hovering = useRef(false)
  /** 鼠标停在画布的哪儿；不在画布上，或者在改大小的方块上（点它不会换选中的框），是 null。 */
  const pointer = useRef<Point | null>(null)
  /** 人还没自己缩放、拖动过：画面跟着窗口的大小走。 */
  const fitted = useRef(true)

  const ready = image !== null && image.url === imageUrl && viewport !== null
  const active = ready && !disabled

  const fit = useCallback(() => {
    if (!image || !container.width) return
    fitted.current = true
    setViewport(fitViewport(image, container))
  }, [image, container])
  useImperativeHandle(ref, () => ({ fit, isDragging: () => drag.current !== null }), [fit])

  const imageWidth = image?.width
  const imageHeight = image?.height
  useEffect(() => { fitted.current = true }, [imageWidth, imageHeight]) // 换了一种尺寸的图：重新放好
  useEffect(() => { if (fitted.current) fit() }, [fit])

  useEffect(() => {
    const element = surface.current!
    const observer = new ResizeObserver(() => setContainer({ width: element.clientWidth, height: element.clientHeight }))
    observer.observe(element)
    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    const sync = () => setFullscreen(document.fullscreenElement === root.current)
    document.addEventListener('fullscreenchange', sync)
    return () => document.removeEventListener('fullscreenchange', sync)
  }, [])

  function toggleFullscreen() {
    const element = root.current
    if (!element) return
    void (document.fullscreenElement === element ? document.exitFullscreen() : element.requestFullscreen()).catch(() => {})
  }

  /** 最小缩到「整张图放进画布」的一半。 */
  const zoomTo = useCallback((next: (scale: number) => number, at: Point) => {
    if (!image) return
    fitted.current = false
    const smallest = fitViewport(image, container).scale / 2
    setViewport(current => current && setScale(current, at, next(current.scale), smallest))
  }, [image, container])
  const centre = { x: container.width / 2, y: container.height / 2 }

  function commitZoom() {
    const text = (zoomText ?? '').trim().replace('%', '')
    setZoomText(null)
    if (text !== '' && Number.isFinite(Number(text))) zoomTo(() => Number(text) / 100, centre)
  }

  // React 的 onWheel 拦不住页面自己的滚动和缩放
  useEffect(() => {
    const element = surface.current!
    const onWheel = (event: WheelEvent) => {
      event.preventDefault()
      const bounds = element.getBoundingClientRect()
      const distance = event.deltaMode === WheelEvent.DOM_DELTA_LINE ? event.deltaY * 30 : event.deltaY
      const speed = event.ctrlKey ? 0.01 : 0.0016 // 触摸板上捏合，来的是带 Ctrl 的很小的滚动
      const factor = clamp(Math.exp(-distance * speed), 0.5, 2)
      zoomTo(scale => scale * factor, { x: event.clientX - bounds.left, y: event.clientY - bounds.top })
    }
    element.addEventListener('wheel', onWheel, { passive: false })
    return () => element.removeEventListener('wheel', onWheel)
  }, [zoomTo])

  const cancelDrag = useCallback(() => { drag.current = null; setDraft(null); setPanning(false) }, [])

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && drag.current) { event.preventDefault(); cancelDrag() }
      if (event.code === 'Space' && hovering.current && !(event.target instanceof HTMLInputElement)) {
        event.preventDefault() // 不然会按下正有焦点的按钮
        setSpaceHeld(true)
      }
    }
    const onKeyUp = (event: KeyboardEvent) => { if (event.code === 'Space') setSpaceHeld(false) }
    const onBlur = () => setSpaceHeld(false)
    window.addEventListener('keydown', onKeyDown)
    window.addEventListener('keyup', onKeyUp)
    window.addEventListener('blur', onBlur)
    return () => {
      window.removeEventListener('keydown', onKeyDown)
      window.removeEventListener('keyup', onKeyUp)
      window.removeEventListener('blur', onBlur)
    }
  }, [cancelDrag])

  // 换了图，或者标注没了：拖到一半的不能落到别的图上
  useEffect(cancelDrag, [imageUrl, disabled, cancelDrag])

  function position(event: PointerEvent): Point {
    const bounds = surface.current!.getBoundingClientRect()
    return { x: event.clientX - bounds.left, y: event.clientY - bounds.top }
  }

  /** 直接写进 DOM：鼠标每动一下都重画全部的框会卡。 */
  function moveCrosshair(at: Point | null) {
    for (const line of [horizontal.current, vertical.current]) line?.setAttribute('visibility', at && active ? 'visible' : 'hidden')
    if (!at) return
    horizontal.current?.setAttribute('transform', `translate(0 ${at.y})`)
    vertical.current?.setAttribute('transform', `translate(${at.x} 0)`)
  }

  const shown = useMemo(() => !active || hideBoxes ? []
    : draft?.id === DRAFT_ID ? [...boxes, draft] : boxes.map(box => box.id === draft?.id ? draft : box), [active, hideBoxes, boxes, draft])

  /** 鼠标停在哪个框上，也就是这时点一下会选中哪个。正按着的时候不换，免得一路闪。 */
  const findHovered = useCallback(() => {
    if (drag.current) return
    const at = pointer.current
    setHoveredId(at && image && viewport ? boxAt(shown, toFraction(viewport, image, at))?.id ?? null : null)
  }, [shown, image, viewport])
  // 鼠标没动，下面的框却可能换了：缩放、换图、删掉一个框
  useLayoutEffect(findHovered, [findHovered])

  function onPointerDown(event: PointerEvent<SVGSVGElement>) {
    if (!image || !viewport || drag.current) return
    const pan = event.button === 1 || (event.button === 0 && spaceHeld)
    if (!pan && (event.button !== 0 || !active)) return
    event.preventDefault() // 也免得中键变成滚动
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur() // 从输入框里出来，快捷键才管用
    event.currentTarget.setPointerCapture(event.pointerId)
    const from = position(event)
    if (pan) {
      fitted.current = false
      drag.current = { kind: 'pan', from, viewport }
      setPanning(true)
      return
    }
    const selected = boxes.find(box => box.id === selectedId)
    const handle = (event.target as Element).getAttribute('data-handle') as Handle | null
    if (selected && handle) drag.current = { kind: 'resize', handle, box: selected }
    else if (selected && !event.shiftKey && contains(selected, toFraction(viewport, image, from))) {
      drag.current = { kind: 'move', from, started: false, box: selected }
    } else drag.current = { kind: 'draw', from, started: false }
  }

  function onPointerMove(event: PointerEvent<SVGSVGElement>) {
    const at = position(event)
    moveCrosshair(at)
    pointer.current = drag.current?.kind === 'resize' || (event.target as Element).hasAttribute('data-handle') ? null : at
    findHovered()
    const current = drag.current
    if (!current || !image || !viewport) return
    if (current.kind === 'pan') {
      setViewport({ ...current.viewport, x: current.viewport.x + at.x - current.from.x, y: current.viewport.y + at.y - current.from.y })
      return
    }
    const to = toFraction(viewport, image, at)
    if (current.kind === 'resize') { setDraft(resizeBox(current.box, current.handle, to, image)); return }
    if (!current.started) {
      if (Math.hypot(at.x - current.from.x, at.y - current.from.y) < DRAG_THRESHOLD) return
      if (current.kind === 'draw' && activeClassId === null) { cancelDrag(); onClassMissing(); return }
      current.started = true
    }
    const from = toFraction(viewport, image, current.from)
    if (current.kind === 'move') setDraft(moveBox(current.box, to.x - from.x, to.y - from.y))
    else setDraft({ id: DRAFT_ID, class_id: activeClassId!, ...boxBetween(from, to) })
  }

  function onPointerUp() {
    const current = drag.current
    cancelDrag()
    findHovered()
    if (!current || current.kind === 'pan' || !image || !viewport) return
    if (current.kind !== 'resize' && !current.started) {
      onSelect(boxAt(boxes, toFraction(viewport, image, current.from))?.id ?? null)
      return
    }
    if (!draft) return
    if (current.kind === 'draw') {
      if (!isLargeEnough(draft, image)) return
      const box = editorBox(draft)
      onChange([...boxes, box], box.id)
    } else onChange(boxes.map(box => box.id === draft.id ? draft : box), draft.id)
  }

  const selected = shown.find(box => box.id === (draft?.id ?? selectedId))
  const hovered = draft ? undefined : shown.find(box => box.id === hoveredId && box !== selected)
  // 存着不重画：几百个框的图上，鼠标从一个框移到另一个，只画 hovered 那一个
  const rects = useMemo(() => image && viewport && shown.map(box => {
    const color = classColor(box.class_id)
    return <rect key={box.id} {...toScreen(viewport, image, box)} data-box={box.id}
      className={`${box === selected ? 'is-selected' : ''} ${suggested ? 'is-suggested' : ''}`}
      stroke={color} fill={color} fillOpacity={box === selected ? 0.2 : 0.05} />
  }), [shown, selected, suggested, image, viewport])

  return <div className="canvas" ref={root}>
    <div className={`canvas-surface ${panning || spaceHeld ? 'is-panning' : ''}`} ref={surface}>
      <img src={imageUrl} alt="正在标注的图片" fetchPriority="high" draggable={false} className={viewport && viewport.scale >= 4 ? 'is-pixelated' : ''}
        style={image && viewport
          ? { left: viewport.x, top: viewport.y, width: image.width * viewport.scale, height: image.height * viewport.scale }
          : { visibility: 'hidden' }}
        onLoad={event => {
          const { naturalWidth: width, naturalHeight: height } = event.currentTarget
          setFailedUrl(null)
          setImage({ url: imageUrl, width, height })
          onShown()
        }}
        onError={() => setFailedUrl(imageUrl)} />
      <svg role="application" aria-label={`标注画布，${boxes.length} 个框`}
        onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={onPointerUp} onPointerCancel={cancelDrag}
        onPointerEnter={() => { hovering.current = true }}
        onPointerLeave={() => { hovering.current = false; moveCrosshair(null); pointer.current = null; findHovered() }}>
        {rects}
        {image && viewport && hovered && <rect {...toScreen(viewport, image, hovered)} className={`is-hovered ${suggested ? 'is-suggested' : ''}`}
          stroke={classColor(hovered.class_id)} fill={classColor(hovered.class_id)} fillOpacity={0.15} />}
        <line ref={horizontal} className="crosshair" x1="0" x2="100%" visibility="hidden" />
        <line ref={vertical} className="crosshair" y1="0" y2="100%" visibility="hidden" />
        {image && viewport && selected && draft?.id !== DRAFT_ID && HANDLES.map(handle => {
          const { x, y, width, height } = toScreen(viewport, image, selected)
          const left = x + (handle.includes('w') ? 0 : handle.includes('e') ? width : width / 2)
          const top = y + (handle.includes('n') ? 0 : handle.includes('s') ? height : height / 2)
          return <rect key={handle} data-handle={handle} className={`handle handle-${handle}`} x={left - 5} y={top - 5} width={10} height={10}
            stroke={classColor(selected.class_id)} />
        })}
      </svg>
      {/* 只有选中的和鼠标停着的才写字：全写上的话，挨得近的框会互相盖住 */}
      {image && viewport && [selected, hovered].map(box => {
        if (!box) return null
        const { x, y, width } = toScreen(viewport, image, box)
        const left = clamp(0, x - 1, x + width) // 框的左边在画面外：字贴着画布的边，框整个出去了才跟着出去
        const room = Math.max(container.width - left, 0) // 右边放不下就往左挪
        return <span key={box.id} className="canvas-label" aria-hidden="true" style={{
          left, top: Math.max(y, 20), translate: `min(0px, ${room}px - 100%)`,
          background: classColor(box.class_id), color: classTextColor(box.class_id),
        }}>{className(classes, box.class_id)}{suggested && typeof box.confidence === 'number' && ` ${Math.round(box.confidence * 100)}%`}</span>
      })}
      {failedUrl === imageUrl
        ? <p className="canvas-note" role="alert">这张图片打不开，文件可能被移动或删除了</p>
        : !ready && <p className="canvas-note"><LoaderCircle className="spin" />正在加载…</p>}
    </div>
    {children && <div className="canvas-alerts">{children}</div>}
    <div className="canvas-zoom" role="group" aria-label="缩放">
      <TipButton className="icon-button" label="缩小" onClick={() => zoomTo(scale => scale / 1.4, centre)}><Minus /></TipButton>
      <input type="text" inputMode="decimal" aria-label="缩放比例" title="填一个数字，例如 150" autoComplete="off" disabled={!viewport}
        value={zoomText ?? (viewport ? `${Math.round(viewport.scale * 100)}%` : '')}
        onChange={event => setZoomText(event.target.value)}
        onFocus={event => event.currentTarget.select()} onBlur={commitZoom}
        onKeyDown={event => { if (event.key === 'Enter' && !isChoosingWord(event)) event.currentTarget.blur() }} />
      <TipButton className="icon-button" label="放大" onClick={() => zoomTo(scale => scale * 1.4, centre)}><Plus /></TipButton>
      <TipButton className="icon-button" label="适应窗口" keys="F" onClick={fit}><Maximize /></TipButton>
      <TipButton className="icon-button" label={fullscreen ? '退出全屏' : '画布全屏'} onClick={toggleFullscreen}>
        {fullscreen ? <Minimize2 /> : <Maximize2 />}</TipButton>
    </div>
  </div>
}
