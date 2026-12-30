import { useEffect, useRef, useState } from 'react'
import { imageUrl } from '../../entities/api'
import { className } from '../../entities/classes'
import { KINDS, KIND_NAMES, KIND_NOTES, NO_CHECK_FILTER, isFiltered, leftText, nextOffset, pageText, totalOf, type CheckFilter, type CheckPlace } from '../../entities/labelCheck'
import { imageId, type CheckedImage, type LabelCheck } from '../../entities/types'
import { ArrowLeft, ArrowRight, LoaderCircle } from '../../shared/icons'
import { useToast } from '../../shared/toast'
import { Banner, Panel } from '../../shared/ui'
import { useProject } from '../workspace/useProject'
import { CheckedCard } from './CheckedCard'
import { CheckedZoom } from './CheckedZoom'
import { PAGE_SIZE, useCheckedImages } from './useCheckedImages'

/**
 * 和模型对不上的图片，差得多的在前。处理过的留在原来的位置。点图放大看，在那里能用键盘一张张处理下去，到了这一页的头尾接着翻页。
 */
export function CheckedList({ check, running, version, place, onPlace, flush, onCheck, onReload, onRelabelled, onAnnotate }: {
  check: LabelCheck
  running: boolean
  /** 变了就重读一遍。 */
  version: string
  place: CheckPlace
  onPlace: (change: Partial<CheckPlace>) => void
  flush: () => Promise<unknown>
  onCheck: (check: LabelCheck) => void
  /** 汇总已经旧了，要重读。 */
  onReload: () => void
  onRelabelled: (id: string) => void
  onAnnotate: (id: string) => void
}) {
  const { project, classes, batches } = useProject()
  const toast = useToast()
  const { filter, offset, focus } = place
  /** 放大看的那一张。记的是它本身：重读以后不再列了，也还显示着它。 */
  const [zoomed, setZoomed] = useState<CheckedImage | null>(null)
  /** 放大看着的时候，处理一处没成：写在弹窗里。 */
  const [error, setError] = useState<string | null>(null)
  const { page, reads, loading, unread, working, fix, reread } = useCheckedImages({
    filter, offset, version, flush, onRelabelled, onFixed: onCheck, onFailed: text => { if (zoomed) setError(text); else toast(text, 'error') },
    // 列表比汇总新：别人刚重新检查过，或者有几张在标注页改好了。正在检查时数字本来就一直在变，等下一次一起读
    onOther: (id, open) => { if (id !== check.id || !running && open !== check.open) onReload() },
  })
  const top = useRef<HTMLDivElement>(null)
  const list = useRef<HTMLUListElement>(null)
  /** 放大看的那一张最近一次排在这一页的第几个：不再列了的话，从这里接着换图。 */
  const [seat, setSeat] = useState(0)
  /** 放大看着翻了页，读到以后开新一页的第一张（往前翻的开最后一张）。 */
  const [arriving, setArriving] = useState<{ first: boolean; offset: number; after: number } | null>(null)
  /** 从标注页回来，去之前看的是哪一张。 */
  const [marked, setMarked] = useState<string | null>(null)
  const [handled, setHandled] = useState(0)

  const images = page?.images ?? []
  const at = zoomed ? images.findIndex(image => image.name === zoomed.name) : -1
  const opened = images[at] ?? zoomed
  const nextAt = at >= 0 ? at + 1 : seat
  const previousAt = at >= 0 ? at - 1 : Math.min(seat, images.length) - 1
  const more = page !== null && offset + images.length < page.total
  useEffect(() => { if (at >= 0) setSeat(at) }, [at])

  /** next：下一页从第几张开始。只看没处理的时，这一页的都处理完了就是原地再读一遍。 */
  function turn(next: number) {
    if (next === offset) reread(false)
    else onPlace({ offset: next })
  }

  function step(by: 1 | -1) {
    const target = images[by === 1 ? nextAt : previousAt]
    if (target) { setZoomed(target); return }
    const next = by === 1 ? (more ? nextOffset(offset, images, filter) : null) : offset > 0 ? Math.max(0, offset - PAGE_SIZE) : null
    if (next === null) return
    setArriving({ first: by === 1, offset: next, after: reads })
    turn(next)
  }
  useEffect(() => {
    if (!arriving || !page || reads <= arriving.after || page.offset !== arriving.offset) return
    setArriving(null)
    const target = page.images.at(arriving.first ? 0 : -1)
    if (target) setZoomed(target)
  }, [arriving, page, reads])

  // 处理完看下一张，要等处理的结果画到页面上再换：下一页从哪儿开始，得把刚处理的这张也算进去
  const stepNow = useRef(step)
  useEffect(() => { stepNow.current = step })
  useEffect(() => { if (handled > 0) stepNow.current(1) }, [handled])

  const upcoming = zoomed && images[nextAt] ? imageUrl(project.id, images[nextAt]) : null
  useEffect(() => {
    if (!upcoming) return
    const image = new Image()
    image.fetchPriority = 'low' // 不和正在看的这张抢
    image.src = upcoming
  }, [upcoming])

  // 翻过了头：只看没处理的时，别人处理掉了一些，列表变短了
  const total = page?.total ?? 0
  useEffect(() => {
    if (page && page.offset === offset && images.length === 0 && total > 0) onPlace({ offset: Math.floor((total - 1) / PAGE_SIZE) * PAGE_SIZE })
  }, [page])

  // 从标注页回来：翻到去之前看的那一张，当时放大看着的接着放大看
  useEffect(() => {
    if (!focus || !page || loading) return
    onPlace({ focus: null })
    const target = page.images.find(image => image.name === focus.name)
    // 只看没处理的时，在标注页改好了的已经不列了：接着看排到它那个位置上来的
    if (focus.zoomed) setZoomed(target ?? page.images[Math.min(focus.seat, page.images.length - 1)] ?? null)
    if (!target) return
    setMarked(target.name)
    list.current?.querySelector(`[data-image="${CSS.escape(target.name)}"]`)?.scrollIntoView({ block: 'center' })
  }, [focus, page, loading])

  function annotate(image: CheckedImage) {
    onPlace({ focus: { name: image.name, zoomed: zoomed !== null, seat: Math.max(images.findIndex(entry => entry.name === image.name), 0) } })
    onAnnotate(imageId(image))
  }

  const change = (part: Partial<CheckFilter>) => onPlace({ filter: { ...filter, ...part }, offset: 0 })
  const batchName = (key: string) => batches.find(batch => batch.key === key)?.name ?? '（这一批已经删掉了）'
  /** 有差异的类别才列；正在筛的那个一直留着。 */
  const choices = check.classes.filter(entry => totalOf(entry) > 0 || entry.class_id === filter.classId)

  return <Panel title="和模型对不上的图片" className="checked-panel" side={<span className="muted" role="status">{leftText(check)}</span>}>
    <div ref={top} className="checked-filters">
      <div className="segments" role="group" aria-label="只看哪种差异">
        <button type="button" aria-pressed={filter.kind === null} onClick={() => change({ kind: null })}>全部</button>
        {KINDS.map(kind => <button key={kind} type="button" title={KIND_NOTES[kind]} aria-pressed={filter.kind === kind} onClick={() => change({ kind })}>
          <i className={`kind-dot kind-${kind}`} />{KIND_NAMES[kind]}</button>)}
      </div>
      <select aria-label="只看哪个类别" value={filter.classId ?? ''} onChange={event => change({ classId: event.target.value === '' ? null : Number(event.target.value) })}>
        <option value="">全部类别</option>
        {choices.map(entry => <option key={entry.class_id} value={entry.class_id}>{className(classes, entry.class_id)}（{totalOf(entry)} 处）</option>)}
      </select>
      {check.batches.length > 1 && <select aria-label="只看哪一批" value={filter.batch ?? ''} onChange={event => change({ batch: event.target.value || null })}>
        <option value="">全部 {check.batches.length} 批</option>
        {check.batches.map(key => <option key={key} value={key}>{batchName(key)}</option>)}
      </select>}
      <label className="check"><input type="checkbox" checked={filter.openOnly} onChange={event => change({ openOnly: event.target.checked })} /><span>只看没处理的</span></label>
      {isFiltered(filter) && <button type="button" className="text-button" onClick={() => onPlace({ filter: NO_CHECK_FILTER, offset: 0 })}>清除筛选</button>}
      {loading && <LoaderCircle className="spin" />}
    </div>
    {unread && <div className="panel-body"><Banner kind="error">{unread} <button type="button" className="text-button" onClick={() => reread(false)}>再试一次</button></Banner></div>}
    {images.length === 0
      ? !(unread && !loading) && <p className="checked-empty muted">{!page || loading ? '正在读取…'
        : filter.openOnly && check.differing > 0 && !isFiltered({ ...filter, openOnly: false }) ? '对不上的都处理过了。去掉「只看没处理的」，能再看一遍。'
          : isFiltered(filter) ? '没有符合筛选的图片。'
            : running ? '还没有比出对不上的。' : '标注和模型全都对得上。'}</p>
      : <>
        <p className="checked-key muted">差得多的在前。图上只画对不上的框：<i />实线是标注的，<i className="is-dashed" />虚线是模型的，编号和下面的清单一样。点图放大看，能用键盘一张张处理。</p>
        <ul ref={list} className="checked-list" aria-busy={loading}>{images.map(image => <CheckedCard key={image.name} image={image}
          batchName={check.batches.length > 1 || image.batch !== check.batches[0] ? batchName(image.batch) : null}
          busy={working.has(image.name)} marked={marked === image.name}
          onZoom={() => setZoomed(image)} onAnnotate={() => annotate(image)} onFix={(action, ids) => void fix(image, action, ids)} />)}</ul>
        <div className="checked-pages">
          <span className="muted">{pageText(offset, images.length, total)}</span>
          <button type="button" className="button button-small" disabled={offset === 0 || loading} onClick={() => { turn(Math.max(0, offset - PAGE_SIZE)); top.current?.scrollIntoView({ block: 'start' }) }}><ArrowLeft />上一页</button>
          <button type="button" className="button button-small" disabled={!more || loading} onClick={() => { turn(nextOffset(offset, images, filter)); top.current?.scrollIntoView({ block: 'start' }) }}>下一页<ArrowRight /></button>
        </div>
      </>}
    {opened && <CheckedZoom image={opened} place={at >= 0 ? `第 ${offset + at + 1} / ${total} 张` : null} batchName={batchName(opened.batch)}
      busy={working.has(opened.name)} error={error} onErrorRead={() => setError(null)}
      hasPrevious={previousAt >= 0 || offset > 0} hasNext={nextAt < images.length || more}
      onFix={(action, ids, next) => { setError(null); void fix(opened, action, ids).then(done => { if (done && next) setHandled(value => value + 1) }) }}
      onStep={by => { setError(null); step(by) }} onAnnotate={() => annotate(opened)} onClose={() => { setZoomed(null); setArriving(null); setError(null) }} />}
  </Panel>
}
