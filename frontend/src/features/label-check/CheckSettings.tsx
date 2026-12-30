import { useMemo, useRef, useState } from 'react'
import { startLabelCheck, stopJob } from '../../entities/api'
import { className } from '../../entities/classes'
import { unlabelledClasses, workingClassifiers } from '../../entities/classifiers'
import { OVERLAP } from '../../entities/labelCheck'
import type { AutoLabelInfo, Classifier, Job, LabelCheck } from '../../entities/types'
import { errorMessage } from '../../shared/api'
import { formatCount } from '../../shared/format'
import { LoaderCircle, ScanSearch, Square } from '../../shared/icons'
import { formatRoute } from '../../shared/route'
import { TipButton } from '../../shared/tip'
import { Banner, NumberField, Panel, Progress } from '../../shared/ui'
import { matchClasses } from '../auto-label/mapping'
import { ClassTag } from '../classifiers/ClassTag'
import { PickAll, PickBatch } from '../workspace/BatchPicker'
import { useProject } from '../workspace/useProject'

const inside = (text: string, min: number, max: number) => text.trim() !== '' && Number(text) >= min && Number(text) <= max

/** 拿哪个模型、查哪些图片，开始和停止。先填好的是上一次检查用的；没检查过就是自动标注用的。 */
export function CheckSettings({ info: { models, choices }, classifiers, check, job, running, flush }: {
  info: AutoLabelInfo
  /** 还没读到是空的。 */
  classifiers: readonly Classifier[]
  check: LabelCheck | null
  /** 最近一次质检的任务；后端重启过就没有了。 */
  job: Job | undefined
  running: Job | null
  /** 标注页没存完的先存上，不然查的是改之前的。 */
  flush: () => Promise<unknown>
}) {
  const { project, classes, batches, watch } = useProject()
  const usable = models.filter(entry => entry.problem === null)
  const [chosen, setChosen] = useState([running?.subject, check?.model, choices.model].find(name => usable.some(entry => entry.name === name)) ?? usable[0]?.name ?? '')
  const [confidence, setConfidence] = useState(String(check?.confidence ?? choices.confidence))
  const [overlap, setOverlap] = useState(String(check?.iou ?? OVERLAP.usual))
  const candidates = batches.filter(batch => batch.counts.done > 0)
  // 改完标注多半要重查同一批：上次没查的先不勾。上次查的都不在了，就当没查过
  const [skipped, setSkipped] = useState<ReadonlySet<string>>(() => {
    const last = running?.batches ?? check?.batches ?? []
    return new Set(candidates.some(batch => last.includes(batch.key)) ? candidates.map(batch => batch.key).filter(key => !last.includes(key)) : [])
  })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const main = useRef<HTMLButtonElement>(null)

  const model = usable.find(entry => entry.name === chosen)
  const targets = candidates.filter(batch => !skipped.has(batch.key))
  const total = targets.reduce((sum, batch) => sum + batch.counts.done, 0)
  const mapping = useMemo(() => matchClasses(model?.classes ?? [], classes, choices.class_map), [model, classes, choices.class_map])
  const covered = new Set(Object.values(mapping).filter(id => id !== null))
  const working = workingClassifiers(classifiers, covered)
  const uncovered = unlabelledClasses(classes, covered, working)
  const compared = classes.map((name, id) => ({ name, id })).filter(({ name }) => !uncovered.includes(name))
  /** 模型里叫别的名字的，写出来。 */
  const aliases = (id: number) => Object.keys(mapping).filter(name => mapping[name] === id && name.trim().toLowerCase() !== classes[id].trim().toLowerCase())
  const autoLabel = <a href={formatRoute({ projectId: project.id, tab: 'auto', image: null })}>「自动标注」页</a>

  async function start() {
    setBusy(true)
    setError(null)
    try {
      await flush()
      watch(await startLabelCheck(project.id, { model: chosen, confidence: Number(confidence), iou: Number(overlap), batches: targets.map(batch => batch.key) }))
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

  const valid = inside(confidence, 0.01, 0.99) && inside(overlap, OVERLAP.min, OVERLAP.max)
  const hint = usable.length === 0 ? <>还没有能用的模型。先到{autoLabel}上传一个</>
    : covered.size === 0 ? <>模型的类别和项目的一个也没对上，没有能比的。到{autoLabel}选好类别对应，或者换一个模型</>
      : candidates.length === 0 ? '还没有标好的图片' : targets.length === 0 ? '至少勾一批图片' : null

  return <Panel title="检查设置" className="check-settings">
    {/* 正在检查时改不了，收起来 */}
    {!running && usable.length > 0 && <div className="panel-body">
      <label className="field"><span>用哪个模型</span>
        <select value={chosen} onChange={event => setChosen(event.target.value)}>
          {models.map(({ name, problem }) => <option key={name} value={name} disabled={problem !== null}>{name}{problem !== null && '（用不了）'}</option>)}
        </select></label>
      {covered.size > 0 && <div className="check-classes-used">
        <ul className="tags" aria-label="会比的类别">{compared.map(({ id }) => <li key={id}><ClassTag id={id} />{aliases(id).length > 0 && <small className="muted">模型里叫 {aliases(id).join('、')}</small>}</li>)}</ul>
        <p className="muted">
          {uncovered.length > 0 && <>「{uncovered.slice(0, 5).join('」「')}」{uncovered.length > 5 && `等 ${uncovered.length} 类`}不比：模型标不出来。</>}
          {working.map(({ name, base_class, picked_class }) => <span key={name}>「{className(classes, base_class)}」「{className(classes, picked_class)}」由分类器再分。</span>)}
          和自动标注用同一份类别对应，要改到{autoLabel}。</p>
      </div>}
      <NumberField label="置信度" text={confidence} min={0.01} max={0.99} step={0.01} note="模型低于它的框不算。调高：只有很有把握的才算漏标。" onChange={setConfidence} />
      <NumberField label="重叠" text={overlap} min={OVERLAP.min} max={OVERLAP.max} step={0.05} note="两个框重叠到这么多才算对上。调高：画得不够准的也会算「没对齐」。" onChange={setOverlap} />
    </div>}
    {!running && candidates.length > 0 && <fieldset className="check-batches">
      <legend>查哪些图片<PickAll batches={candidates} skipped={skipped} onChange={setSkipped} /></legend>
      <ul className="checklist">{candidates.map(batch => <li key={batch.key}><PickBatch batch={batch} skipped={skipped} onChange={setSkipped} /><span className="checklist-detail">标好 {formatCount(batch.counts.done)}</span></li>)}</ul>
    </fieldset>}
    <div className={`panel-body ${running || usable.length + candidates.length === 0 ? '' : 'is-next'}`}>
      {error ? <Banner kind="error" onDismiss={() => setError(null)}>{error}</Banner>
        : job?.status === 'failed' && job.error !== check?.error && <Banner kind="error">上次没检查成：{job.error}</Banner>}
      <TipButton ref={main} className="button button-primary" disabled={busy || running !== null || hint !== null || !valid} onClick={() => void start()}>
        {running ? <><LoaderCircle className="spin" />{running.status === 'queued' ? '排队中' : '正在检查'}</> : <><ScanSearch />{check ? '重新检查' : '开始检查'}{total > 0 && ` ${formatCount(total)} 张`}</>}</TipButton>
      {running ? <div className="training">
        {running.status === 'running' && <Progress value={running.total > 0 ? running.done / running.total : null} label="检查进度" />}
        <div className="job-foot">
          <span>{running.status === 'queued' ? '用模型的任务一次只做一个，前面的做完就开始' : [`${running.done} / ${running.total}`, running.note].filter(Boolean).join('，')}</span>
          <button type="button" className="text-button" aria-label="停止检查" onClick={() => void stop(running.id)}><Square />停止</button>
        </div>
        <p className="muted">比出来的会陆续列在旁边，现在就能处理；也可以先去做别的，做完会提示。</p>
      </div> : hint && <p className="muted">{hint}</p>}
    </div>
  </Panel>
}
