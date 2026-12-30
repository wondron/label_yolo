import { useCallback, useDeferredValue, useEffect, useImperativeHandle, useMemo, useRef, useState, type Ref } from 'react'
import { deleteImages, detectImage, getAnnotation, getAutoLabel, imageUrl, moveImages } from '../../entities/api'
import { shortName } from '../../entities/images'
import { imageId, imageRef, type BatchRecord, type ImageEntry, type ImageStatus } from '../../entities/types'
import { errorMessage } from '../../shared/api'
import { ConfirmDialog } from '../../shared/dialog'
import { formatCount } from '../../shared/format'
import {
  ArrowLeft, ArrowRight, Ban, Check, CloudUpload, Copy, Images, LoaderCircle, Redo2, SquareDashed, TriangleAlert, Undo2, WandSparkles,
} from '../../shared/icons'
import { useRoute } from '../../shared/route'
import { TipButton } from '../../shared/tip'
import { Banner, Empty } from '../../shared/ui'
import { useProject } from '../workspace/useProject'
import { BoxCanvas, type BoxCanvasHandle } from './BoxCanvas'
import { ClassPanel } from './ClassPanel'
import { FilterBar } from './FilterBar'
import { ImageList } from './ImageList'
import { ProgressRibbon } from './ProgressRibbon'
import { addBoxes, confirmSuggestion, replaceWithDetection, toggleSkipped, withBoxes, type Snapshot } from './editor'
import { NO_FILTER, countByStatus, filterImages, isNarrowed, nextAfterDelete, type Filter } from './filter'
import { countIn, movedText } from './move'
import type { SaveState } from './saver'
import { useSession } from './useSession'

const SAVE_TEXT: Record<SaveState['kind'], string> = { saved: '已保存', unsaved: '等一下就存', saving: '正在保存…', failed: '没存上' }

/** 画布下面那一行，没有别的要说时说这张图现在算什么。 */
const STATUS_TEXT: Record<ImageStatus, string> = {
  pending: '还没标：按住拖动画框，没有目标就按 N',
  suggested: '模型标的，等你确认：都对按 S，有错直接改，改完就算标好',
  done: '标好了',
  skipped: '这张跳过了，不会导出',
}

/** 确认、无目标、跳过都会接着去下一张：连按两下时，第二下不能把还没看清的下一张也定了。 */
const MIN_LOOK_MS = 250

const isOpen = (image: ImageEntry) => image.status === 'pending' || image.status === 'suggested'

function isTyping(target: EventTarget | null): boolean {
  return target instanceof HTMLInputElement || target instanceof HTMLTextAreaElement || target instanceof HTMLSelectElement
}

/** 这一页藏起来的时候，别的页要它做的。 */
export interface AnnotateHandle {
  /** 没存完的改动先存上。 */
  flush: () => Promise<boolean>
  /** 这张图的标注在别的页上改过了：正开着它的话，换成改过的。 */
  relabelled: (id: string) => void
}

export function AnnotatePage({ ref, visible, onBack }: {
  ref?: Ref<AnnotateHandle>
  /** 切到别的页时它还留着，只是藏起来，这时不理会按键。 */
  visible: boolean
  /** 从标注质检页过来改一张的，改完回去；不是从那里来的是 null。 */
  onBack: (() => void) | null
}) {
  const { project, classes, batches, images, refresh, patchImage, dropImages, relocateImages, setClasses, needClassIds } = useProject()
  const [{ image: asked }, navigate] = useRoute()
  const [filter, setFilter] = useState<Filter>(NO_FILTER)
  // 几万张图时重新筛一遍要一会儿：列表晚一拍跟上，打字和按钮不卡
  const listFilter = useDeferredValue(filter)
  const [lastId, setLastId] = useState(asked)
  const [chosenClass, setChosenClass] = useState<number | null>(null)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [modelError, setModelError] = useState<string | null>(null)
  const [detecting, setDetecting] = useState(false)
  const [hideBoxes, setHideBoxes] = useState(false)
  /** 问过「真的删吗」才删的图片。 */
  const [doomed, setDoomed] = useState<string[] | null>(null)
  const canvas = useRef<BoxCanvasHandle>(null)
  const search = useRef<HTMLInputElement>(null)
  const classSearch = useRef<HTMLInputElement>(null)
  /** 正要去哪张：先等手上的存完。这期间屏幕上还是旧的那张，但按键已经不是冲着它来的了。 */
  const movingTo = useRef<string | null>(null)
  /** 屏幕上显示的是哪张，从什么时候开始的。 */
  const shownSince = useRef({ id: '', at: 0 })
  /** 刚换图就按了 C，标注还没读到：读到了再复制。 */
  const copyWhenLoaded = useRef<string | null>(null)
  const busy = useRef(false)

  const byId = useMemo(() => new Map(images.map(image => [imageId(image), image])), [images])
  const wanted = (visible ? asked : null) ?? lastId
  // 不在原来那一批了，可能是挪走了：图片名全项目不重复，按名字找。
  // 地址里没说看哪张，或者那张不在了：从第一张还没定的开始
  const current = (wanted === null ? undefined : byId.get(wanted) ?? images.find(image => image.name === imageRef(wanted).name))
    ?? images.find(isOpen) ?? images[0] ?? null
  const id = current && imageId(current)

  useEffect(() => {
    if (!visible || id === null) return
    setLastId(id)
    if (asked !== id) navigate({ image: id }, { replace: true })
  }, [visible, id, asked, navigate])

  const shown = useMemo(() => filterImages(images, listFilter, id), [images, listFilter, id])
  const counts = useMemo(() => countByStatus(images, listFilter), [images, listFilter])
  const at = useMemo(() => shown.findIndex(image => imageId(image) === id), [shown, id])
  const next = at >= 0 ? shown[at + 1] : undefined
  const batchNames = useMemo(() => batches.length > 1 && listFilter.batch === null ? new Map(batches.map(({ key, name }) => [key, name])) : null, [batches, listFilter.batch])

  const session = useSession(project.id, id, (savedId, now) => patchImage(savedId, {
    status: now.status, has_boxes: now.boxes.length > 0, class_ids: [...new Set(now.boxes.map(box => box.class_id))].sort((a, b) => a - b),
  }))
  const { snapshot, saveState, flush, reload, canUndo, canRedo } = session
  useImperativeHandle(ref, () => ({
    flush,
    // 手上还有没存上的改动就不换：换了就丢了。它再去存的时候会发现冲突，由人来定
    relabelled: changed => { if (id !== null && imageRef(changed).name === imageRef(id).name && saveState.kind === 'saved') reload() },
  }), [flush, reload, id, saveState.kind])
  const boxes = snapshot?.boxes ?? []
  const selected = boxes.find(box => box.id === selectedId) ?? null
  const activeClassId = chosenClass !== null && chosenClass < classes.length ? chosenClass : classes.length > 0 ? 0 : null

  useEffect(() => { if (filter.classIds.length > 0) needClassIds() }, [filter.classIds, needClassIds])

  useEffect(() => {
    if (!notice) return
    const timer = window.setTimeout(() => setNotice(null), 4000)
    return () => window.clearTimeout(timer)
  }, [notice])

  // 后台的模型标到了正开着的这张，或者别人改了它：人还没动过的话，换成新的
  const listedStatus = current?.status
  const adopt = useRef(() => {})
  useEffect(() => {
    adopt.current = () => {
      const untouched = snapshot !== null && !canUndo && !canRedo && saveState.kind === 'saved' && !canvas.current?.isDragging()
      if (untouched && listedStatus !== snapshot.status) reload()
    }
  })
  useEffect(() => adopt.current(), [listedStatus])

  // 下一张多半用得到，先让浏览器取回来
  const nextUrl = snapshot && next ? imageUrl(project.id, next) : null
  useEffect(() => {
    if (!nextUrl) return
    const image = new Image()
    image.fetchPriority = 'low' // 不和正在看的这张抢
    image.src = nextUrl
  }, [nextUrl])

  // -- 换图 ----------------------------------------------------------------------------------

  /** 读不到、存不上，也可能是别的窗口把这张图挪走了：列表重新读过，就知道它现在在哪儿。 */
  const lookAgain = () => void refresh().catch(() => {})

  /** 先把手上的存完；没存上就留在原地，让人看到为什么。 */
  const open = useCallback(async (target: string) => {
    if (movingTo.current || target === id) return
    movingTo.current = target
    let left = false
    try {
      if (await flush()) {
        setSelectedId(null)
        setNotice(null)
        setModelError(null)
        navigate({ image: target }, { replace: true })
        left = true
      }
    } finally {
      if (!left) movingTo.current = null // 去成了的话，等页面真的换过去再放开，见下面
    }
  }, [id, flush, navigate])
  // 换过去了才放开：不然页面重画之前按下的键会落在刚离开的那张上
  useEffect(() => { movingTo.current = null }, [id, asked])

  function step(delta: 1 | -1) {
    const target = at >= 0 ? shown[at + delta] : undefined
    if (target) void open(imageId(target))
    else setNotice(`已经是${delta > 0 ? '最后' : '第'}一张${isNarrowed(filter) ? '了（按现在的筛选）' : '了'}`)
  }

  function changeFilter(value: Filter, jump: boolean) {
    setFilter(value)
    if (!jump) return
    const first = filterImages(images, value, null)
    if (first.length > 0 && !first.some(image => imageId(image) === id)) void open(imageId(first[0]))
  }

  function openFirstFound() {
    const [first] = filterImages(images, filter, null)
    if (first) void open(imageId(first))
    else setNotice('没有找到符合条件的图片')
  }

  // -- 改标注 --------------------------------------------------------------------------------

  function pickClass(classId: number) {
    setChosenClass(classId)
    if (selected && selected.class_id !== classId) {
      session.apply(withBoxes(boxes.map(box => box === selected ? { ...box, class_id: classId } : box)))
    }
  }

  function remove(boxId: string | null) {
    if (!boxes.some(box => box.id === boxId)) return
    session.apply(withBoxes(boxes.filter(box => box.id !== boxId)))
    setSelectedId(null)
  }

  /** 这张图已经显示出来、人看得清了，而且不是正要去别的图。 */
  const wasSeen = () => !movingTo.current && shownSince.current.id === id && performance.now() - shownSince.current.at >= MIN_LOOK_MS

  function settle(value: Snapshot) {
    session.apply(value)
    step(1)
  }

  function confirm() {
    if (snapshot?.status === 'suggested' && wasSeen()) settle(confirmSuggestion(snapshot))
  }

  function markEmpty() {
    if (!snapshot || !wasSeen()) return
    // 模型标的框不是人的劳动，不用问；人画的要先删掉，免得按错
    if (boxes.length > 0 && snapshot.status !== 'suggested') setNotice('这张图上有框。真的没有目标的话，先把框删掉')
    else settle({ status: 'done', boxes: [] })
  }

  function skip() {
    if (!snapshot || !wasSeen()) return
    if (snapshot.status === 'skipped') session.apply(toggleSkipped(snapshot))
    else settle(toggleSkipped(snapshot))
  }

  async function copyPrevious() {
    if (!current || id === null) return
    if (movingTo.current || !snapshot) { copyWhenLoaded.current = movingTo.current ?? id; return }
    const index = images.indexOf(current)
    const previous = images[index - 1]
    if (!previous || previous.batch !== current.batch) { setNotice('这是这一批的第一张，前面没有可以复制的'); return }
    try {
      const { boxes: copied } = await getAnnotation(project.id, previous)
      const result = addBoxes(snapshot, copied)
      if (copied.length === 0) setNotice('上一张没有框')
      else if (result === snapshot) setNotice('上一张的框这里都已经有了')
      else session.apply(result)
    } catch (error) {
      setNotice(errorMessage(error))
    }
  }
  const copyRef = useRef(copyPrevious)
  useEffect(() => { copyRef.current = copyPrevious })
  useEffect(() => {
    const early = copyWhenLoaded.current
    if (!snapshot || !early) return
    copyWhenLoaded.current = null
    if (early === id) void copyRef.current()
  }, [snapshot, id])

  const here = useRef(id)
  useEffect(() => { here.current = id }, [id])

  /** 换成模型找到的框，等人确认。Ctrl+Z 能回到原来的。 */
  async function labelWithModel() {
    if (!current || !snapshot || busy.current || movingTo.current) return
    const target = id
    busy.current = true
    setDetecting(true)
    setModelError(null)
    try {
      const { choices } = await getAutoLabel(project.id)
      if (!choices.model) { setNotice('还没有模型。到「自动标注」页上传一个 ONNX 模型就能用了'); return }
      const { boxes: found } = await detectImage(project.id, current, choices)
      if (here.current !== target || movingTo.current) return // 人已经去别的图了
      let had = false
      session.update(now => { had = now.boxes.length > 0; return replaceWithDetection(now, found) })
      setSelectedId(null)
      const undo = had ? '，原来的框换掉了，Ctrl+Z 能恢复' : ''
      setNotice(found.length > 0 ? `模型找到 ${found.length} 个${undo}。都对就按 S` : `模型什么也没找到${undo}`)
    } catch (error) {
      if (here.current === target) setModelError(errorMessage(error))
    } finally {
      busy.current = false
      setDetecting(false)
    }
  }

  // -- 删图片 --------------------------------------------------------------------------------

  /** 删掉这些图。正在看的那张也在里面时，它没存的改动一起不要，删完去列表里的下一张。 */
  async function deleteNow(ids: string[]) {
    const gone = new Set(ids)
    const openGone = id !== null && gone.has(id)
    const target = openGone ? nextAfterDelete(shown.map(imageId), gone, id) : null
    if (openGone) {
      movingTo.current = target ?? '（没有了）'
      await session.abandon() // 图删了以后，不能再有它的标注写进来
    }
    try {
      const { deleted } = await deleteImages(project.id, ids.map(imageRef))
      setNotice(`删除了 ${formatCount(deleted)} 张图片`)
    } catch (error) {
      if (openGone) { movingTo.current = null; reload() }
      throw error
    }
    if (openGone) {
      setSelectedId(null)
      setLastId(target)
      navigate({ image: target }, { replace: true })
    }
    dropImages(gone)
  }

  function deleteCurrent() {
    if (id === null || busy.current || !wasSeen()) return
    busy.current = true
    deleteNow([id]).catch(error => setNotice(errorMessage(error))).finally(() => { busy.current = false })
  }

  // -- 挪图片 --------------------------------------------------------------------------------

  /**
   * 把这些图挪到 choose 给的那一批，要新建的话它这时候才去建。正在看的那张也在里面时，先把没存的存好。
   *
   * 正在看的那张挪走以后，和删除一样去列表里的下一张：挪走的排到了别处，跟过去的话，手上这一批看到哪儿就找不着了。
   * 列表里一张也不剩了，才接着看它。
   */
  async function moveNow(ids: string[], choose: () => Promise<BatchRecord>): Promise<BatchRecord> {
    const holding = id !== null && ids.includes(id)
    if (holding) movingTo.current = '（正在挪）'
    let left = false
    try {
      if (holding && !await flush()) throw new Error('正在看的这张有改动没存上，所以一张也没有挪。先点「取消」，照画布上面写的处理好再来挪')
      const to = await choose()
      const going = new Set(ids.filter(item => imageRef(item).batch !== to.key))
      const there = countIn(to.key, ids, images)
      const { moved } = await moveImages(project.id, ids.map(imageRef), to.key).catch(async error => {
        await refresh().catch(() => {}) // 可能已经过去了几张
        throw error
      })
      if (holding && going.has(id)) {
        const target = nextAfterDelete(shown.map(imageId), going, id) ?? imageId({ batch: to.key, name: imageRef(id).name })
        setSelectedId(null)
        setLastId(target)
        navigate({ image: target }, { replace: true })
        left = true
      }
      await relocateImages(going, to.key)
      setNotice(movedText(to.name, { moved, there, gone: Math.max(0, ids.length - there - moved) }))
      return to
    } finally {
      if (holding && !left) movingTo.current = null
    }
  }

  // -- 键盘 ----------------------------------------------------------------------------------

  function onKey(event: KeyboardEvent) {
    if (!visible || event.defaultPrevented || isTyping(event.target) || document.querySelector('dialog[open]')) return
    const key = event.key.toLowerCase()
    const command = event.ctrlKey || event.metaKey
    const run = (action: () => void) => { event.preventDefault(); action() }
    if (movingTo.current && !(key === 'c' && !command)) return // 会改到正要离开的那张
    if (command) {
      if (key === 'z') run(event.shiftKey ? session.redo : session.undo)
      else if (key === 'y') run(session.redo)
      else if (key === 's') run(() => void flush())
      return
    }
    if (event.altKey) return
    if (key === 'arrowright' || key === 'w') run(() => step(1))
    else if (key === 'arrowleft' || key === 'q') run(() => step(-1))
    else if (key === 'delete' && event.shiftKey) run(() => { if (!event.repeat) deleteCurrent() })
    else if (key === 'delete' || key === 'backspace') run(() => remove(selectedId))
    else if (key === 'escape') setSelectedId(null)
    else if (event.repeat) return // 下面这些按住不放时，不能一路跑过去
    else if (key === 's') run(confirm)
    else if (key === 'n') run(markEmpty)
    else if (key === 'x') run(skip)
    else if (key === 'c') run(() => void copyPrevious())
    else if (key === 'a') run(() => void labelWithModel())
    else if (key === 'f') run(() => canvas.current?.fit())
    else if (key === 'h') run(() => setHideBoxes(true))
    else if (key === '/') run(() => search.current?.focus())
    else if (key === 'e') run(() => classSearch.current?.focus())
    else if (/^[1-9]$/.test(key) && Number(key) <= classes.length) run(() => pickClass(Number(key) - 1))
  }
  const keyRef = useRef(onKey)
  useEffect(() => { keyRef.current = onKey })
  useEffect(() => {
    const down = (event: KeyboardEvent) => keyRef.current(event)
    const up = (event: KeyboardEvent) => { if (event.key.toLowerCase() === 'h') setHideBoxes(false) }
    const blur = () => setHideBoxes(false)
    window.addEventListener('keydown', down)
    window.addEventListener('keyup', up)
    window.addEventListener('blur', blur)
    return () => {
      window.removeEventListener('keydown', down)
      window.removeEventListener('keyup', up)
      window.removeEventListener('blur', blur)
    }
  }, [])

  // -- 画面 ----------------------------------------------------------------------------------

  if (!current || id === null) {
    return <div className="page"><section className="panel"><Empty icon={Images} title="这个项目还没有图片">
      <p>导入图片、视频或者整个文件夹，就可以在这里画框了。</p>
      <div className="actions"><button type="button" className="button button-primary" onClick={() => navigate({ tab: 'images', image: null })}><CloudUpload />去导入图片</button></div>
    </Empty></section></div>
  }

  // 换图的那一瞬间标注还没读到，先用列表里记的：按钮和下面的字不会闪一下
  const status = snapshot?.status ?? current.status
  const batchName = batches.find(batch => batch.key === current.batch)?.name ?? ''
  const settledText = status === 'done' && snapshot && boxes.length === 0 ? '标好了：没有目标，作为负样本' : STATUS_TEXT[status]
  return <div className="annotate">
    <aside className="images" aria-label="图片">
      <FilterBar filter={filter} counts={counts} batches={batches} classes={classes} searchRef={search} onChange={changeFilter} onSubmit={openFirstFound} />
      <ImageList projectId={project.id} images={shown} batchNames={batchNames} currentId={id} onOpen={open} onDelete={setDoomed} onMove={moveNow} />
    </aside>

    <section className="work" aria-label="画布">
      <div className="toolbar">
        {onBack && <button type="button" className="button button-small" onClick={onBack}><ArrowLeft />回到标注质检</button>}
        <TipButton className="icon-button" label="上一张" keys="Q" onClick={() => step(-1)}><ArrowLeft /></TipButton>
        <TipButton className="icon-button" label="下一张" keys="W" onClick={() => step(1)}><ArrowRight /></TipButton>
        <p className="toolbar-name" title={`${batchName}\n${current.name}`}><b>{shortName(current)}</b><small>{batchName}</small></p>
        {status === 'suggested' && <TipButton className="button button-small tool-confirm" hint="都对，去下一张" keys="S" disabled={!snapshot} onClick={confirm}><Check />确认</TipButton>}
        <span className="toolbar-group">
          <TipButton className="icon-button" label="撤销" keys="Control+Z" disabled={!canUndo} onClick={session.undo}><Undo2 /></TipButton>
          <TipButton className="icon-button" label="重做" keys="Control+Y" disabled={!canRedo} onClick={session.redo}><Redo2 /></TipButton>
        </span>
        <span className="toolbar-group">
          <TipButton className="button button-small tool" hint="把上一张的框复制过来" keys="C" disabled={!snapshot} onClick={() => void copyPrevious()}><Copy /><span>复制上一张</span></TipButton>
          <TipButton className="button button-small tool" hint="图里没有目标，作为负样本" keys="N" disabled={!snapshot} onClick={markEmpty}><SquareDashed /><span>无目标</span></TipButton>
          <TipButton className="button button-small tool" hint="不放进数据集" keys="X" disabled={!snapshot} onClick={skip}><Ban /><span>{status === 'skipped' ? '取消跳过' : '跳过'}</span></TipButton>
          <TipButton className="button button-small tool" hint="让模型标这一张" keys="A" disabled={!snapshot || detecting} aria-busy={detecting} onClick={() => void labelWithModel()}>
            {detecting ? <LoaderCircle className="spin" /> : <WandSparkles />}<span>模型标注</span></TipButton>
        </span>
        {/* 每画一个框都要存一次：正在存的时候不念，免得一直在说话 */}
        <span className={`save is-${saveState.kind}`} role="status" aria-busy={saveState.kind === 'unsaved' || saveState.kind === 'saving'}>
          {saveState.kind === 'saved' ? <Check /> : saveState.kind === 'failed' ? <TriangleAlert /> : null}{SAVE_TEXT[saveState.kind]}</span>
      </div>
      <BoxCanvas ref={canvas} imageUrl={imageUrl(project.id, current)} boxes={boxes} suggested={status === 'suggested'} classes={classes}
        selectedId={selectedId} activeClassId={activeClassId} disabled={!snapshot} hideBoxes={hideBoxes} onSelect={setSelectedId}
        onChange={(changed, boxId) => { session.apply(withBoxes(changed)); setSelectedId(boxId) }}
        onClassMissing={() => setNotice('先在右边加一个类别，再画框')}
        onShown={() => { shownSince.current = { id, at: performance.now() } }}>
        {(saveState.kind === 'failed' || session.loadError || modelError) && <>
          {saveState.kind === 'failed' && <Banner kind="error">{saveState.message}{' '}
            {saveState.conflict
              ? <button type="button" className="text-button" onClick={reload}>重新加载（这里没存的改动不要了）</button>
              : <button type="button" className="text-button" onClick={() => { void flush(); lookAgain() }}>再试一次</button>}</Banner>}
          {session.loadError && <Banner kind="error">{session.loadError} <button type="button" className="text-button" onClick={() => { reload(); lookAgain() }}>再试一次</button></Banner>}
          {modelError && <Banner kind="error" onDismiss={() => setModelError(null)}>{modelError}</Banner>}
        </>}
      </BoxCanvas>
      {/* 一直占着这一行：有话说时才冒出来的话，会把正在看的图顶一下 */}
      <div className="work-foot">
        <p className={`status is-${notice ? 'notice' : status}`} role="status">{notice ?? settledText}</p>
        <span className="progress-place"><b>{formatCount(at + 1)}</b> / {formatCount(shown.length)}</span>
        <ProgressRibbon projectId={project.id} images={shown} current={at} onJump={index => void open(imageId(shown[index]))} />
      </div>
    </section>

    <ClassPanel projectId={project.id} classes={classes} boxes={boxes} suggested={status === 'suggested'} activeClassId={activeClassId}
      selectedId={selectedId} searchRef={classSearch} onPick={pickClass} onSelect={setSelectedId} onRemove={remove}
      onAdded={names => { setClasses(names); setChosenClass(names.length - 1) }} />

    {doomed && <ConfirmDialog title={`删除 ${formatCount(doomed.length)} 张图片`} action="删除" onClose={() => setDoomed(null)}
      onConfirm={() => deleteNow(doomed)}>
      <p>图片和它们的标注会一起从服务器上删掉，不能恢复。你电脑里原来的文件不受影响。</p>
    </ConfirmDialog>}
  </div>
}
