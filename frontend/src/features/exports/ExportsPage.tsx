import { useCallback, useEffect, useState } from 'react'
import { deleteExport, downloadUrl, listExports, startExport } from '../../entities/api'
import { classColor, className } from '../../entities/classes'
import { isIntact, mergedClasses } from '../../entities/classifiers'
import { isActive, type DatasetExport, type SplitMode } from '../../entities/types'
import { errorMessage } from '../../shared/api'
import { copyText } from '../../shared/clipboard'
import { ConfirmDialog } from '../../shared/dialog'
import { formatCount, formatTime } from '../../shared/format'
import { Copy, Download, LoaderCircle, PackageCheck, Trash2 } from '../../shared/icons'
import { TipButton } from '../../shared/tip'
import { useToast } from '../../shared/toast'
import { Banner, Empty, Note, NumberField, Panel } from '../../shared/ui'
import { BatchPicker } from '../workspace/BatchPicker'
import { useClassifiers } from '../workspace/useClassifiers'
import { useProject } from '../workspace/useProject'

const SPLITS: readonly { value: SplitMode; name: string; what: string }[] = [
  { value: 'tail', name: '每批取最后一段', what: '适合视频：相邻的帧几乎一样，这样分不会一张在训练集、下一张在验证集' },
  { value: 'batch', name: '整批整批地分', what: '最能看出模型对没见过的场景怎么样，批次多的时候用' },
  { value: 'random', name: '随机', what: '适合互不相干的照片；视频用它，验证的分数会虚高' },
]

export function ExportsPage() {
  const { project, classes, batches, jobs, watch } = useProject()
  const { classifiers, failed } = useClassifiers()
  const [skipped, setSkipped] = useState<ReadonlySet<string>>(new Set())
  /** 哪几个分类器的两个类别不要并成一类：默认都并。 */
  const [separate, setSeparate] = useState<ReadonlySet<string>>(new Set())
  const [split, setSplit] = useState<SplitMode | null>(null)
  const [ratio, setRatio] = useState('20')
  const [exports, setExports] = useState<DatasetExport[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const candidates = batches.filter(batch => batch.counts.done > 0)
  const targets = candidates.filter(batch => !skipped.has(batch.key))
  const total = targets.reduce((sum, batch) => sum + batch.counts.done, 0)
  // 一张都没确认、上面没列出来的批次也算：人想知道的是还差多少
  const waiting = batches.filter(batch => !skipped.has(batch.key)).reduce((sum, batch) => sum + batch.counts.suggested, 0)
  const mode = split ?? (candidates.some(batch => batch.kind === 'video') ? 'tail' : 'random')
  const percentage = Number(ratio)
  const valid = Number.isFinite(percentage) && percentage >= 1 && percentage <= 50
  const running = jobs.find(job => job.kind === 'export' && isActive(job))
  const finished = jobs.filter(job => job.kind === 'export' && job.status === 'finished').length
  const pairs = (classifiers ?? []).filter(entry => isIntact(entry, classes))

  const load = useCallback(() => listExports(project.id).then(setExports).catch(failure => setError(errorMessage(failure))), [project.id])
  useEffect(() => { void load() }, [load, finished])

  async function start() {
    setBusy(true)
    setError(null)
    try {
      watch(await startExport(project.id, {
        batches: targets.map(batch => batch.key), split: mode, val_ratio: percentage / 100, merge_classes: mergedClasses(classifiers ?? [], classes, separate),
      }))
    } catch (failure) {
      setError(errorMessage(failure))
    }
    setBusy(false)
  }

  function merge(name: string, wanted: boolean) {
    const next = new Set(separate)
    if (wanted) next.delete(name)
    else next.add(name)
    setSeparate(next)
  }

  return <>
    {error ? <Banner kind="error" reveal onDismiss={() => setError(null)}>{error}</Banner> : failed && <Banner kind="error" reveal>{failed}</Banner>}
    <div className="columns">
      <BatchPicker title="导出哪些图片" batches={candidates} skipped={skipped} onChange={setSkipped} detail={({ counts }) => <>标好 {formatCount(counts.done)}</>}>
        <Empty icon={PackageCheck} title="还没有标好的图片"><p>标好几张，就能在这里变成 YOLO 数据集。{waiting > 0 && `模型标的 ${formatCount(waiting)} 张，确认了才算标好。`}</p></Empty>
      </BatchPicker>

      <Panel title="导出设置">
        <div className="panel-body">
          <fieldset className="splits"><legend>怎么分训练集和验证集</legend>
            {SPLITS.map(({ value, name, what }) => <label key={value} className="check">
              <input type="radio" name="split" checked={mode === value} onChange={() => setSplit(value)} /><span><b>{name}</b><small>{what}</small></span></label>)}
          </fieldset>
        </div>
        {pairs.length > 0 && <div className="panel-body is-next">
          <fieldset className="splits"><legend>合并类别</legend>
            {pairs.map(({ name, base_class, picked_class }) => <label key={name} className="check">
              <input type="checkbox" checked={!separate.has(name)} onChange={event => merge(name, event.target.checked)} />
              <span><b>把「{className(classes, picked_class)}」并进「{className(classes, base_class)}」</b>
                <small>检测模型不用分这两类时勾上：导出来的数据集里就只有「{className(classes, base_class)}」。项目里的标注不变</small></span></label>)}
          </fieldset>
        </div>}
        <div className="panel-body is-next">
          <NumberField label="验证集占" unit="%" text={ratio} min={1} max={50} step={1} note="验证集不拿来训练，用来看模型准不准。" onChange={setRatio} />
          {waiting > 0 && candidates.length > 0 && <p className="is-waiting">还有 {formatCount(waiting)} 张模型标的等你确认，这次不会导出。</p>}
          <button type="button" className="button button-primary" disabled={busy || Boolean(running) || total < 2 || !valid || classes.length === 0 || !classifiers && !failed} onClick={() => void start()}>
            {running ? <><LoaderCircle className="spin" />正在导出，{running.done} / {running.total}</> : <><PackageCheck />{total > 0 ? `导出 ${formatCount(total)} 张` : '导出'}</>}</button>
          {total < 2 && !running && <p className="muted">至少要有 2 张标好的，才分得出训练集和验证集。</p>}
        </div>
      </Panel>

      {exports && exports.length > 0 && <Panel title="导出过的" side={<span className="muted">最近的在前</span>}>
        <ul className="exports">{exports.map(entry => <ExportRow key={entry.name} entry={entry} onDeleted={load} />)}</ul>
      </Panel>}
    </div>
    <Note>只导出标好的图片。得到标准的 YOLO 目录（data.yaml、images、labels、classes.txt），解压就能训练。</Note>
  </>
}

function ExportRow({ entry, onDeleted }: { entry: DatasetExport; onDeleted: () => Promise<void> }) {
  const { project, classes } = useProject()
  const toast = useToast()
  const [asking, setAsking] = useState(false)
  const ids = [...new Set([...Object.keys(entry.train.boxes), ...Object.keys(entry.val.boxes)])].map(Number).sort((a, b) => a - b)
  // 验证集里一个也没有的类别，训练时看不到它的精度
  const unseen = entry.classes.map((_, id) => id).filter(id => entry.train.boxes[id] && !entry.val.boxes[id])
  const merged = Object.entries(entry.merged)
  /** 导出来的第几个类别，在项目里是几号。并过类别的编号往前挪了，要按名字找；后来改过名就找不到了。 */
  const idOf = (id: number) => merged.length === 0 ? id : classes.indexOf(entry.classes[id])
  const yaml = `${entry.path}${entry.path.includes('\\') ? '\\' : '/'}data.yaml`

  return <li>
    <div className="export-head">
      <h3>{entry.name}</h3><time dateTime={entry.created_at}>{formatTime(entry.created_at)}</time>
      <a className="button button-small" href={downloadUrl(project.id, entry.name)} download><Download />下载 zip</a>
      <TipButton className="icon-button is-danger" label={`删除「${entry.name}」`} tip="删除" onClick={() => setAsking(true)}><Trash2 /></TipButton>
    </div>
    <div className="table-scroll"><table className="table">
      <thead><tr><th /><th>图片</th><th>没有目标的</th>{ids.map(id => <th key={id}><span className="class-name">
        <i className={`swatch ${idOf(id) < 0 ? 'is-none' : ''}`} style={idOf(id) < 0 ? undefined : { background: classColor(idOf(id)) }} />{className(entry.classes, id)}</span></th>)}</tr></thead>
      <tbody>{([['训练', entry.train], ['验证', entry.val]] as const).map(([name, subset]) => <tr key={name}>
        <th scope="row">{name}</th><td>{formatCount(subset.images)}</td><td>{formatCount(subset.backgrounds)}</td>
        {ids.map(id => <td key={id}>{formatCount(subset.boxes[id] ?? 0)}</td>)}</tr>)}</tbody>
    </table></div>
    {merged.length > 0 && <p className="export-note">导出时{merged.map(([from, into]) => `「${from}」并进了「${into}」`).join('，')}。</p>}
    {unseen.length > 0 && <p className="export-note">验证集里没有「{unseen.map(id => className(entry.classes, id)).join('」「')}」，看不出模型对它们准不准。多标一些，或者换一种分法。</p>}
    <p className="export-path"><span className="muted">在服务器上</span><code>{yaml}</code>
      <TipButton className="icon-button" label="复制 data.yaml 的路径"
        onClick={() => void copyText(yaml).then(copied => toast(copied ? '复制好了' : '没复制成，请手动选中复制', copied ? 'done' : 'error'))}><Copy /></TipButton></p>
    {asking && <ConfirmDialog title="删除这次导出" action="删除" onClose={() => setAsking(false)}
      onConfirm={async () => { await deleteExport(project.id, entry.name); await onDeleted() }}>
      <p>只删服务器上导出的这一份，项目里的图片和标注都在，随时能再导出。</p>
    </ConfirmDialog>}
  </li>
}
