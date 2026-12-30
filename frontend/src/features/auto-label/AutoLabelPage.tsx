import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { addClasses, deleteModel, getAutoLabel, saveChoices, settleSuggestions, startAutoLabel, uploadModel } from '../../entities/api'
import { classColor, className } from '../../entities/classes'
import { unlabelledClasses, workingClassifiers } from '../../entities/classifiers'
import { isActive, type AutoLabelChoices, type Batch, type Model } from '../../entities/types'
import { errorMessage, isAbort } from '../../shared/api'
import { ConfirmDialog } from '../../shared/dialog'
import { formatBytes, formatCount, formatTime } from '../../shared/format'
import { LoaderCircle, Trash2, Upload, WandSparkles } from '../../shared/icons'
import { formatRoute, useRoute } from '../../shared/route'
import { TipButton } from '../../shared/tip'
import { useToast } from '../../shared/toast'
import { Banner, Empty, Note, NumberField, Panel, Progress } from '../../shared/ui'
import { BatchPicker } from '../workspace/BatchPicker'
import { useClassifiers } from '../workspace/useClassifiers'
import { useProject } from '../workspace/useProject'
import { matchClasses } from './mapping'

const isConfidence = (value: number) => value >= 0.01 && value <= 0.99

export function AutoLabelPage() {
  const { project, classes, batches, images, jobs, watch, refresh, setClasses } = useProject()
  const { classifiers, failed } = useClassifiers()
  const [, navigate] = useRoute()
  const toast = useToast()
  const [models, setModels] = useState<Model[] | null>(null)
  const [choices, setChoices] = useState<AutoLabelChoices>({ model: null, confidence: 0.25, class_map: {} })
  const [confidence, setConfidence] = useState('')
  const [skipped, setSkipped] = useState<ReadonlySet<string>>(new Set())
  const [sending, setSending] = useState<number | null>(null)
  const [doomed, setDoomed] = useState<Model | null>(null)
  /** 要一次定下来的那一批：全部确认，或者全部不要。 */
  const [asking, setAsking] = useState<{ batch: Batch; accept: boolean } | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const file = useRef<HTMLInputElement>(null)
  const running = jobs.find(job => job.kind === 'auto_label' && isActive(job))
  /** 正在标、正在质检、排着队的任务用着的模型。 */
  const using = new Set(jobs.filter(job => (job.kind === 'auto_label' || job.kind === 'label_check') && isActive(job)).map(job => job.subject))
  const model = models?.find(entry => entry.name === choices.model && entry.problem === null) ?? null
  const mapping = useMemo(() => matchClasses(model?.classes ?? [], classes, choices.class_map), [model, classes, choices.class_map])

  const load = useCallback(async (signal?: AbortSignal) => {
    const info = await getAutoLabel(project.id, signal)
    setModels(info.models)
    setChoices(info.choices)
    setConfidence(String(info.choices.confidence))
    return info.choices
  }, [project.id])

  useEffect(() => {
    const controller = new AbortController()
    load(controller.signal).catch(failure => { if (!isAbort(failure)) setError(errorMessage(failure)) })
    return () => controller.abort()
  }, [load])

  /** 选了就记到项目里，不用等开始标：标注页按 A 用的也是这些，换到别的页再回来也还在。 */
  const saving = useRef(Promise.resolve())
  function choose(next: AutoLabelChoices) {
    setChoices(next)
    saving.current = saving.current.then(async () => { await saveChoices(project.id, next) }) // 一个存完再存下一个，后选的不会被先选的盖掉
      .catch(failure => setError(errorMessage(failure)))
  }

  async function send(chosen: File) {
    setError(null)
    setSending(0)
    try {
      const added = await uploadModel(project.id, chosen, new AbortController().signal, setSending)
      choose({ ...await load(), model: added.name })
      toast(`模型「${added.name}」可以用了`)
    } catch (failure) {
      setError(errorMessage(failure))
    }
    setSending(null)
  }

  const open = (batch: Batch) => batch.counts.pending + batch.counts.suggested
  const candidates = batches.filter(batch => open(batch) > 0)
  const targets = candidates.filter(batch => !skipped.has(batch.key))
  const validLevel = isConfidence(Number(confidence))
  const covered = new Set(Object.values(mapping).filter(id => id !== null))
  const working = workingClassifiers(classifiers ?? [], covered)
  const uncovered = classifiers || failed ? unlabelledClasses(classes, covered, working) : [] // 还没读到分类器时先不说：说了可能马上又要收回
  const total = targets.reduce((sum, batch) => sum + open(batch), 0)

  async function run(action: () => Promise<void>) {
    setBusy(true)
    setError(null)
    try {
      await action()
    } catch (failure) {
      setError(errorMessage(failure))
    }
    setBusy(false)
  }

  const start = () => run(async () => {
    watch(await startAutoLabel(project.id, { ...choices, batches: targets.map(batch => batch.key) }))
  })

  function review(batch: Batch) {
    const first = images.find(image => image.batch === batch.key && image.status === 'suggested')
    if (first) navigate({ tab: 'annotate', image: `${first.batch}/${first.name}` })
  }

  function level(text: string) {
    setConfidence(text)
    if (isConfidence(Number(text))) choose({ ...choices, confidence: Number(text) })
  }

  const hint = !model ? '先选一个模型'
    : covered.size === 0 ? classes.length > 0 ? '先在「类别对应」里选好要标的类别' : '项目还没有类别，先加上'
      : total === 0 ? '没有要标的图片' : null

  return <>
    {error ? <Banner kind="error" reveal onDismiss={() => setError(null)}>{error}</Banner> : failed && <Banner kind="error" reveal>{failed}</Banner>}
    <div className="columns">
      <div className="column">
        <BatchPicker title="标哪些图片" batches={candidates} skipped={skipped} onChange={setSkipped}
          detail={({ counts }) => <>
            {counts.pending > 0 && <span>没标 {formatCount(counts.pending)}</span>}
            {counts.suggested > 0 && <span className="is-waiting">待确认 {formatCount(counts.suggested)}</span>}
          </>}
          actions={batch => batch.counts.suggested > 0 && <span className="checklist-actions">
            <button type="button" className="text-button" aria-label={`一张张看「${batch.name}」`} onClick={() => review(batch)}>一张张看</button>
            <button type="button" className="text-button" aria-label={`全部确认「${batch.name}」`} onClick={() => setAsking({ batch, accept: true })}>全部确认</button>
            <button type="button" className="text-button" aria-label={`全部不要「${batch.name}」`} onClick={() => setAsking({ batch, accept: false })}>全部不要</button>
          </span>}>
          <p className="panel-body muted">{batches.some(batch => batch.counts.total > 0) ? '没有要标的图片：都已经标过或跳过了。' : '还没有图片，先到「图片」页导入。'}</p>
        </BatchPicker>

        <Panel title="用哪个模型" side={sending === null
          ? <button type="button" className={`button button-small ${models?.length === 0 ? 'button-primary' : ''}`} onClick={() => file.current?.click()}><Upload />上传模型</button>
          : <span className="muted">正在上传 {Math.floor(sending * 100)}%</span>}>
          {sending !== null && <div className="panel-body"><Progress value={sending} label="模型上传进度" /></div>}
          {models && models.length > 0 && <ul className="models">{models.map(entry => <li key={entry.name}>
            <label className="check"><input type="radio" name="model" checked={entry.name === choices.model} disabled={entry.problem !== null} onChange={() => choose({ ...choices, model: entry.name })} />
              <span><b>{entry.name}</b><small>{formatBytes(entry.size_bytes)}，{entry.classes.length} 类，{formatTime(entry.added_at)}</small>
                {entry.problem && <small className="is-error">{entry.problem}</small>}</span></label>
            <TipButton className="icon-button is-danger" label={`删除模型「${entry.name}」`} tip="删除" why={using.has(entry.name) ? '正在用它，做完才能删' : null} onClick={() => setDoomed(entry)}><Trash2 /></TipButton>
          </li>)}</ul>}
          {models?.length === 0 && <p className="panel-body">让训练过的模型先标一遍，你来确认和改错，比从头画快得多。</p>}
          <input ref={file} type="file" accept=".onnx,.pt" hidden aria-label="模型文件" onChange={event => {
            const selected = event.target.files?.[0]
            event.target.value = ''
            if (selected) void send(selected)
          }} />
          <p className="panel-foot muted">要 ultralytics 导出的 ONNX 检测模型：<code>yolo export model=best.pt format=onnx</code></p>
        </Panel>

        <Panel title="类别对应" side={model && <span className="muted">选了「不要」的不标</span>}>
          {model ? <>
            <div className="table-scroll"><table className="table mapping">
              <thead><tr><th>模型里的类别</th><th>标成项目的</th></tr></thead>
              <tbody>{model.classes.map(name => <tr key={name}>
                <td>{name}</td>
                <td><span className="class-name">
                  <i className={`swatch ${mapping[name] === null ? 'is-none' : ''}`} style={mapping[name] === null ? undefined : { background: classColor(mapping[name]) }} />
                  <select aria-label={`模型的「${name}」对应`} value={mapping[name] ?? ''}
                    onChange={event => choose({ ...choices, class_map: { ...choices.class_map, [name]: event.target.value === '' ? null : Number(event.target.value) } })}>
                    <option value="">不要</option>
                    {classes.map((other, id) => <option key={id} value={id}>{other}</option>)}
                  </select></span></td>
              </tr>)}</tbody>
            </table></div>
            {classes.length === 0 && <div className="panel-foot"><button type="button" className="button" disabled={busy}
              onClick={() => void run(async () => setClasses(await addClasses(project.id, model.classes)))}>项目还没有类别，照模型的加上</button></div>}
            {working.map(({ name, base_class, picked_class, min_side }) => <p key={name} className="panel-foot">
              标成「{className(classes, base_class)}」或「{className(classes, picked_class)}」的框，短边不小于 {min_side} 像素的，会由分类器再分成这两类。
              <a href={formatRoute({ projectId: project.id, tab: 'classifiers', image: null })}>去看分类器</a></p>)}
            {covered.size > 0 && uncovered.length > 0 && <p className="panel-foot">
              模型不会标「{uncovered.slice(0, 5).join('」「')}」{uncovered.length > 5 && `等 ${uncovered.length} 类`}：上面没有哪一行选了{uncovered.length > 1 ? '它们' : '它'}。</p>}
          </> : <Empty icon={WandSparkles} title="先选一个模型"><p>模型认得哪些类别、各自对应项目的哪一类，选好模型以后在这里看。</p></Empty>}
        </Panel>
      </div>

      <Panel title="开始标">
        <div className="panel-body">
          <NumberField label="置信度" text={confidence} min={0.01} max={0.99} step={0.01} note="低于它的框不要。调低会多标出一些：漏的少，错的多。" onChange={level} />
          <button type="button" className="button button-primary" disabled={busy || Boolean(running) || hint !== null || !validLevel} onClick={() => void start()}>
            {running ? <><LoaderCircle className="spin" />正在标，{running.done} / {running.total}</> : <><WandSparkles />{total > 0 ? `开始标 ${formatCount(total)} 张` : '开始标'}</>}</button>
          {hint && !running && models && <p className="muted">{hint}</p>}
        </div>
      </Panel>
    </div>
    <Note>你标过的、跳过的图片不会动，待确认的会重新标。模型标的框等你确认以后才算数，才会导出：到「标注」页一张张看，都对按 <kbd>S</kbd>，有错直接改。</Note>

    {doomed && <ConfirmDialog title={`删除模型「${doomed.name}」`} action="删除模型" onClose={() => setDoomed(null)}
      onConfirm={async () => { await deleteModel(project.id, doomed.name); await load() }}>
      <p>从服务器上删掉这个模型文件。它标过的图片不受影响。</p>
    </ConfirmDialog>}
    {asking && <ConfirmDialog title={asking.accept ? '不看了，全部确认' : '模型标的全部不要'} action={asking.accept ? '全部确认' : '全部不要'} onClose={() => setAsking(null)}
      onConfirm={async () => {
        const { images: count } = await settleSuggestions(project.id, [asking.batch.key], asking.accept)
        toast(asking.accept ? `确认了 ${count} 张` : `清掉了 ${count} 张`)
        await refresh()
      }}>
      <p>{asking.accept
        ? `「${asking.batch.name}」里模型标的 ${formatCount(asking.batch.counts.suggested)} 张会直接算标好，有标错的也会进数据集。`
        : `「${asking.batch.name}」里模型标的 ${formatCount(asking.batch.counts.suggested)} 张变回没标过。你自己标的不动。`}</p>
    </ConfirmDialog>}
  </>
}
