import { useEffect, useRef, useState } from 'react'
import { countBoxes, stopJob, trainClassifier } from '../../entities/api'
import { className } from '../../entities/classes'
import { MIN_SIDE, latestTraining, parseMinSide, sumBoxes } from '../../entities/classifiers'
import { isActive, type BoxCount, type BoxCounts, type Classifier } from '../../entities/types'
import { errorMessage, isAbort } from '../../shared/api'
import { formatCount } from '../../shared/format'
import { LoaderCircle, Split, Square } from '../../shared/icons'
import { TipButton } from '../../shared/tip'
import { Banner, Empty, NumberField, Panel, Progress } from '../../shared/ui'
import { PickAll, PickBatch } from '../workspace/BatchPicker'
import { useProject } from '../workspace/useProject'
import { CheckPanel } from './CheckPanel'
import { ClassTag } from './ClassTag'

/** 改最小边时，停手这么久才去数。 */
const PAUSE_MS = 400

/** 一个分类器：训练得怎么样，和（重新）训练。 */
export function ClassifierDetail({ classifier, trainingProblem, onThreshold }: {
  classifier: Classifier
  /** 这台机器训练不了的原因。 */
  trainingProblem: string | null
  onThreshold: (threshold: number) => void
}) {
  const { project, classes, batches, jobs, watch } = useProject()
  const { name, base_class, picked_class, training } = classifier
  const latest = latestTraining(jobs, classifier)
  const running = latest && isActive(latest) ? latest : null
  // 训练到一半回到这一页的，勾着的还是这次用的那几批
  const [skipped, setSkipped] = useState<ReadonlySet<string>>(() => new Set(running ? batches.map(batch => batch.key).filter(key => !running.batches.includes(key)) : []))
  const [minSide, setMinSide] = useState(String(classifier.min_side))
  const [flip, setFlip] = useState(classifier.flip)
  const [counts, setCounts] = useState<BoxCounts | null>(null)
  const [countFailed, setCountFailed] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const main = useRef<HTMLButtonElement>(null)

  const side = parseMinSide(minSide)
  const candidates = batches.filter(batch => batch.counts.done > 0)
  const targets = candidates.filter(batch => !skipped.has(batch.key))
  const waiting = batches.reduce((sum, batch) => sum + batch.counts.suggested, 0)

  // 训练完了：接着用这次的设置。训练到一半回来的，到这时才知道这次填的是多少
  useEffect(() => { setMinSide(String(classifier.min_side)); setFlip(classifier.flip) }, [training?.trained_at])

  // 标好的图片多了少了、挪到别的批次去了，数字也要跟着变
  const done = candidates.map(batch => `${batch.key} ${batch.counts.done}`).join('\n')
  const asked = useRef(false)
  useEffect(() => {
    if (side === null) return
    const controller = new AbortController()
    const timer = window.setTimeout(() => {
      asked.current = true
      countBoxes(project.id, name, side, controller.signal).then(found => { setCounts(found); setCountFailed(null) })
        .catch(failure => { if (!isAbort(failure)) setCountFailed(errorMessage(failure)) })
    }, asked.current ? PAUSE_MS : 0)
    return () => { window.clearTimeout(timer); controller.abort() }
  }, [project.id, name, side, done])

  const boxesOf = (key: string) => counts?.batches.find(entry => entry.batch === key)
  /** 改了最小边、还没数出新的来：够大的有几个先不说。 */
  const fresh = counts !== null && counts.min_side === side
  const sum = counts && sumBoxes(counts.batches.filter(entry => targets.some(batch => batch.key === entry.batch)))
  const short = sum && fresh ? ([[base_class, sum.base], [picked_class, sum.picked]] as const).filter(([, { large }]) => large < counts.needed) : []

  async function start() {
    if (side === null) return
    setBusy(true)
    setError(null)
    try {
      watch(await trainClassifier(project.id, name, { batches: targets.map(batch => batch.key), min_side: side, flip }))
    } catch (failure) {
      setError(errorMessage(failure))
    }
    setBusy(false)
  }

  async function stop(id: string) {
    main.current?.focus() // 停下来以后「停止」就没了，焦点先放回大按钮上
    try {
      watch(await stopJob(project.id, id))
    } catch (failure) {
      setError(errorMessage(failure))
    }
  }

  const cell = (boxes: BoxCount | undefined) => boxes && <><b>{fresh ? formatCount(boxes.large) : '…'}</b> / {formatCount(boxes.total)}</>
  /** 现在为什么不能训练。 */
  const hint = candidates.length === 0 ? '还没有标好的图片'
    : targets.length === 0 ? '至少勾一批图片'
      : side === null ? `最小边要填 ${MIN_SIDE.min} 到 ${MIN_SIDE.max} 的整数`
        : short.length > 0 ? `够大的框不够，每类至少要 ${counts!.needed} 个：${short.map(([id, { large }]) => `「${className(classes, id)}」只有 ${large} 个`).join('，')}。请多标一些，或者把最小边调小。`
          : null

  return <div className="columns">
    <div className="column">
      {training && <CheckPanel classifier={classifier} training={training} onThreshold={onThreshold} />}
      <Panel title="拿哪些图片训练" side={<PickAll batches={candidates} skipped={skipped} onChange={setSkipped} disabled={running !== null} />}>
        {candidates.length === 0
          ? <Empty icon={Split} title="还没有标好的图片"><p>先给「{className(classes, base_class)}」和「{className(classes, picked_class)}」各标一些框，再回来训练。{waiting > 0 && `模型标的 ${formatCount(waiting)} 张，确认了才算标好。`}</p></Empty>
          : <>
            <div className="panel-body">
              {countFailed && <Banner kind="error">{countFailed}</Banner>}
              <p>勾上的批次，要已经把里面够大的「{className(classes, picked_class)}」都标出来了：还标着「{className(classes, base_class)}」的框，训练时一律当成不是「{className(classes, picked_class)}」。没标完的批次先别勾。只想拿一部分图片训练的话，到「标注」页把它们挪到单独的一批，训练时只勾那一批。</p>
            </div>
            <div className="table-scroll"><table className="table count-table">
              <thead><tr><th>批次</th>{[base_class, picked_class].map(id => <th key={id}><ClassTag id={id} /><small>够大的 / 标好的</small></th>)}</tr></thead>
              <tbody>{candidates.map(batch => <tr key={batch.key}>
                <td><PickBatch batch={batch} skipped={skipped} onChange={setSkipped} disabled={running !== null} /></td>
                <td>{cell(boxesOf(batch.key)?.base) ?? '…'}</td><td>{cell(boxesOf(batch.key)?.picked) ?? '…'}</td>
              </tr>)}</tbody>
              <tfoot><tr><th scope="row">勾上的一共</th>{(['base', 'picked'] as const).map(kind => <td key={kind}>{cell(sum?.[kind]) ?? '…'}
                {sum && fresh && sum[kind].large < counts.needed && <span className="pill">还差 {counts.needed - sum[kind].large} 个</span>}</td>)}</tr></tfoot>
            </table></div>
            <p className="panel-foot muted">够大的：短边不小于{side === null ? '最小边' : ` ${side} 像素`}。只算标好的图片，没确认的、跳过的不算。</p>
          </>}
      </Panel>
    </div>

    <Panel title={training ? '重新训练' : '训练'}>
      {/* 正在训练时改不了，收起来。刷新过的话，也不知道这次填的是多少 */}
      {!running && <div className="panel-body">
        <NumberField label="最小边" unit="像素" integer text={minSide} {...MIN_SIDE} note="短边不到这么多像素的框，不拿来训练，自动标注时也不判。" onChange={setMinSide} />
        <label className="check"><input type="checkbox" checked={flip} onChange={event => setFlip(event.target.checked)} />
          <span><b>左右翻转</b><small>训练时把一些小图左右翻过来，学得更全。两个类别要靠左右来分的时候关掉（比如「朝左」「朝右」），别的时候开着。</small></span></label>
      </div>}
      <div className={`panel-body ${running ? '' : 'is-next'}`}>
        {trainingProblem && <Banner kind="info">{trainingProblem}</Banner>}
        {error ? <Banner kind="error" onDismiss={() => setError(null)}>{error}</Banner>
          : latest?.status === 'failed' && <Banner kind="error">上次没训练成：{latest.error}</Banner>}
        <TipButton ref={main} className="button button-primary" disabled={busy || running !== null || trainingProblem !== null || hint !== null} onClick={() => void start()}>
          {running ? <><LoaderCircle className="spin" />{running.status === 'queued' ? '排队中' : '正在训练'}</> : <><Split />{training ? '重新训练' : '开始训练'}</>}</TipButton>
        {running ? <div className="training">
          {running.status === 'running' && <Progress value={running.total > 0 ? running.done / running.total : null} label="训练进度" />}
          <div className="job-foot">
            <span>{running.status === 'queued' ? '自动标注和训练一次只做一个，前面的做完就开始' : [`${running.done} / ${running.total}`, running.note].filter(Boolean).join('，')}</span>
            <button type="button" className="text-button" aria-label="停止训练" onClick={() => void stop(running.id)}><Square />停止</button>
          </div>
          <p className="muted">可以先去做别的，做完会提示。{training && '停掉的话，原来训练好的照常能用。'}</p>
        </div> : !trainingProblem && !countFailed && <p className="muted">{hint ?? (sum && fresh
          ? `勾上的图片里，够大的「${className(classes, base_class)}」${formatCount(sum.base.large)} 个、「${className(classes, picked_class)}」${formatCount(sum.picked.large)} 个。每批最后两成的图片不拿来训练，留作检验。`
          : '正在数有多少个框…')}</p>}
      </div>
    </Panel>
  </div>
}
