import { useId, useRef, useState, type DragEvent, type FormEvent } from 'react'
import { deleteBatch, importFolder, renameBatch, thumbUrl } from '../../entities/api'
import { isActive, type Batch } from '../../entities/types'
import { errorMessage } from '../../shared/api'
import { ConfirmDialog, Dialog, SubmitButton } from '../../shared/dialog'
import { formatCount, formatDuration, formatTime, percent } from '../../shared/format'
import { ArrowRight, CircleAlert, CircleCheck, CloudUpload, Film, FolderOpen, ImagePlus, Images, Pencil, RotateCw, Square, Trash2, X } from '../../shared/icons'
import { useRoute } from '../../shared/route'
import { TipButton } from '../../shared/tip'
import { useToast } from '../../shared/toast'
import { Banner, CountsBar, CountsText, Empty, Metrics, Note, Panel, Progress } from '../../shared/ui'
import { useProject } from '../workspace/useProject'
import { FolderPicker } from './FolderPicker'
import { collect, fromDrop, fromInput, type FoundFile } from './collect'
import type { UploadGroup, Uploads } from './useUploads'

const KINDS: Record<Batch['kind'], string> = { images: '上传的图片', video: '视频抽帧', folder: '服务器文件夹' }

export function ImagesPage({ uploads }: { uploads: Uploads }) {
  const { batches, images } = useProject()
  const sum = (key: 'done' | 'suggested' | 'pending') => batches.reduce((all, batch) => all + batch.counts[key], 0)
  return <>
    {images.length > 0 && <Metrics items={[
      { name: '图片', value: images.length, note: `一共 ${batches.length} 批`, icon: Images },
      { name: '已标', value: sum('done'), note: `占 ${percent(sum('done'), images.length)}%，还有 ${formatCount(sum('pending'))} 张没标`, icon: CircleCheck },
      { name: '待确认', value: sum('suggested'), note: '模型标的，等你看过才算数', icon: CircleAlert, waiting: sum('suggested') > 0 },
    ]} />}
    <div className="imports">
      <UploadBox uploads={uploads} />
      <ServerFolderForm />
    </div>
    <Panel title="已经导入的" side={batches.length > 0 && <span className="muted">最近的在前</span>}>
      {batches.length === 0
        ? <Empty icon={Images} title="还没有图片"><p>从上面选一种办法导入。导入一批，这里就多一张卡片，看得到标到哪儿了。</p></Empty>
        : <ul className="cards batches">{batches.toReversed().map(batch => <BatchCard key={batch.key} batch={batch} />)}</ul>}
    </Panel>
    <Note>内容一样的图片只留一份。同一个视频再传一次，只补没抽到的帧，已经标好的不动；想抽得更密，就用更小的间隔再传一次。</Note>
  </>
}

// -- 从自己的电脑上传 --------------------------------------------------------------------------

function UploadBox({ uploads }: { uploads: Uploads }) {
  const { settings } = useProject()
  const toast = useToast()
  const [interval, setInterval] = useState<string | null>(null)
  const [over, setOver] = useState(false)
  const images = useRef<HTMLInputElement>(null)
  const folder = useRef<HTMLInputElement>(null)
  const videos = useRef<HTMLInputElement>(null)
  const id = useId()
  const seconds = Number(interval ?? settings.default_interval_seconds)
  const valid = Number.isFinite(seconds) && seconds >= 0.01 && seconds <= 3600

  function start(found: FoundFile[]) {
    const collected = collect(found, settings.image_extensions, settings.video_extensions, `上传的图片 ${formatTime(new Date().toISOString())}`)
    if (collected.videos.length > 0 && !valid) { toast('抽帧间隔要在 0.01 到 3600 秒之间', 'error'); return }
    if (collected.images.length === 0 && collected.videos.length === 0) {
      toast(`没有能用的文件。图片可以是 ${settings.image_extensions.join('、')}，视频可以是 ${settings.video_extensions.join('、')}`, 'error')
      return
    }
    if (collected.ignored > 0) toast(`有 ${collected.ignored} 个文件不是图片也不是视频，没有上传`)
    uploads.add(collected, seconds)
  }

  function choose(input: HTMLInputElement) {
    if (input.files?.length) start(fromInput(input.files))
    input.value = '' // 同一个文件夹还能再选一次
  }

  async function drop(event: DragEvent) {
    event.preventDefault()
    setOver(false)
    try {
      start(await fromDrop(event.dataTransfer.items))
    } catch {
      toast('拖进来的文件读不出来，请用按钮选', 'error')
    }
  }

  return <section className={`panel upload ${over ? 'is-over' : ''}`} aria-labelledby={`${id}-title`}
    onDragOver={event => { event.preventDefault(); setOver(true) }}
    onDragLeave={event => { if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setOver(false) }}
    onDrop={event => void drop(event)}>
    <header className="panel-head"><h2 id={`${id}-title`}>从这台电脑上传</h2></header>
    <div className="panel-body">
      <div className="drop">
        <CloudUpload />
        <div><b>把图片、视频或者整个文件夹拖到这里</b><p>选文件夹时，里面的图片（包括子文件夹）一起上传，算一批。</p></div>
        <div className="actions">
          <button type="button" className="button button-primary" onClick={() => folder.current?.click()}><FolderOpen />选择文件夹</button>
          <button type="button" className="button" onClick={() => images.current?.click()}><ImagePlus />选择图片</button>
          <button type="button" className="button" onClick={() => videos.current?.click()}><Film />选择视频</button>
        </div>
      </div>
      <div className="interval">
        <label htmlFor={`${id}-interval`}>视频每隔</label>
        <input id={`${id}-interval`} type="text" inputMode="decimal" autoComplete="off" value={interval ?? String(settings.default_interval_seconds)}
          aria-label="视频每隔几秒抽一张" aria-invalid={!valid} aria-describedby={`${id}-interval-note`} onChange={event => setInterval(event.target.value)} />
        <span>秒抽一张</span>
        <span id={`${id}-interval-note`} className={valid ? 'muted' : 'is-error'}>{valid ? '动作快就调小，画面变得慢就调大' : '要在 0.01 到 3600 之间'}</span>
      </div>
      <input ref={folder} type="file" hidden multiple aria-label="选择文件夹" {...{ webkitdirectory: '' }} onChange={event => choose(event.currentTarget)} />
      <input ref={images} type="file" hidden multiple aria-label="选择图片" accept={settings.image_extensions.map(item => `.${item}`).join(',')} onChange={event => choose(event.currentTarget)} />
      <input ref={videos} type="file" hidden multiple aria-label="选择视频" accept={settings.video_extensions.map(item => `.${item}`).join(',')} onChange={event => choose(event.currentTarget)} />
      {uploads.groups.length > 0 && <UploadList uploads={uploads} />}
    </div>
  </section>
}

const STATUS_TEXT: Record<UploadGroup['status'], string> = {
  waiting: '排队中', uploading: '正在上传', done: '传完了', broken: '断了', stopped: '停止了',
}

function UploadList({ uploads }: { uploads: Uploads }) {
  return <ul className="upload-list" aria-label="上传进度">
    {uploads.groups.map(group => {
      const { id, kind, name, total, done, fraction, duplicates, failures, status, problem } = group
      const live = status === 'uploading' || status === 'waiting'
      return <li key={id}>
        <div className="upload-head">
          <b title={name}>{name}</b>
          <span>{kind === 'video' ? `${STATUS_TEXT[status]}${status === 'uploading' ? ` ${Math.floor(fraction * 100)}%` : ''}`
            : `${STATUS_TEXT[status]}，${formatCount(done)} / ${formatCount(total)} 张`}{duplicates > 0 && `，${duplicates} 张已经有了`}</span>
          {status === 'broken' && <button type="button" className="text-button" onClick={() => uploads.retry(id)}><RotateCw />接着传</button>}
          {live ? <button type="button" className="text-button" onClick={() => uploads.stop(id)}><Square />停止</button>
            : <TipButton className="icon-button" label="不再显示" onClick={() => uploads.dismiss(id)}><X /></TipButton>}
        </div>
        {status === 'uploading' && <Progress value={kind === 'video' ? fraction : done / total} label={`${name} 的上传进度`} />}
        {problem && <p className="is-error">{problem}</p>}
        {failures.length > 0 && <details><summary>{failures.length} 张没有传成</summary>
          <ul>{failures.slice(0, 100).map((failure, index) => <li key={index}><b>{failure.name}</b>：{failure.reason}</li>)}</ul></details>}
      </li>
    })}
  </ul>
}

// -- 用服务器上已经有的 ------------------------------------------------------------------------

function ServerFolderForm() {
  const { project, settings, watch } = useProject()
  const [path, setPath] = useState('')
  const [addClasses, setAddClasses] = useState(true)
  const [picking, setPicking] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const id = useId()

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      watch(await importFolder(project.id, path, addClasses ? 'add' : 'drop'))
      setPath('')
    } catch (failure) {
      setError(errorMessage(failure))
    }
    setBusy(false)
  }

  return <Panel title="从服务器文件夹导入">
    <form className="panel-body" onSubmit={submit}>
      <div className="field">
        <label htmlFor={id}>服务器上的文件夹</label>
        <div className="input-row">
          <input id={id} value={path} required placeholder={settings.path_example} autoComplete="off" spellCheck={false} aria-describedby={`${id}-note`} onChange={event => setPath(event.target.value)} />
          <button type="button" className="button" onClick={() => setPicking(true)}>浏览…</button>
          <SubmitButton busy={busy} disabled={!path.trim()}>导入</SubmitButton>
        </div>
      </div>
      <label className="check"><input type="checkbox" checked={addClasses} onChange={event => setAddClasses(event.target.checked)} />
        <span>标注里有项目没有的类别时，加到项目里（不勾就不要这些框）</span></label>
      {error && <Banner kind="error">{error}</Banner>}
      <p id={`${id}-note`} className="muted">图片已经在服务器上时用这个，不用经过你的电脑。里面有 YOLO 标注（labels 文件夹，或者和图片放在一起的 txt）会一起带进来。图片是复制进项目的，原来的文件夹不动。</p>
    </form>
    {picking && <FolderPicker start={path || null} onPick={setPath} onClose={() => setPicking(false)} />}
  </Panel>
}

// -- 一批批图片 --------------------------------------------------------------------------------

function BatchCard({ batch }: { batch: Batch }) {
  const { project, jobs, images, refresh } = useProject()
  const [, navigate] = useRoute()
  const [dialog, setDialog] = useState<'rename' | 'delete' | null>(null)
  const working = jobs.find(job => isActive(job) && job.batches.includes(batch.key))
  const { video, counts } = batch

  function annotate() {
    const mine = images.filter(image => image.batch === batch.key)
    const first = mine.find(image => image.status === 'suggested' || image.status === 'pending') ?? mine[0]
    navigate({ tab: 'annotate', image: first ? `${first.batch}/${first.name}` : null })
  }

  return <li className="card">
    <div className="card-cover">
      {batch.cover ? <img src={thumbUrl(project.id, { batch: batch.key, name: batch.cover })} alt="" loading="lazy" decoding="async" /> : <Images />}
    </div>
    <div className="card-body">
      <h3 className="batch-name" title={batch.name}><b>{batch.name}</b></h3>
      <p>{KINDS[batch.kind]}{video && `，${formatDuration(video.duration_seconds)}，每 ${video.interval_seconds} 秒一张`}</p>
      <p>{formatTime(batch.created_at)}{counts.skipped > 0 && `，跳过 ${counts.skipped} 张`}</p>
      {video?.warning && <p className="is-error">{video.warning}</p>}
      {video && !video.complete && !working && <p className="is-error">抽帧没做完。把同一个视频再上传一次，会接着抽</p>}
      {counts.suggested > 0 && <p className="is-waiting">模型标了 {formatCount(counts.suggested)} 张，等你确认</p>}
      {counts.total > 0 && <CountsBar counts={counts} />}
    </div>
    <div className="card-foot">
      <CountsText counts={counts} />
      <TipButton className="icon-button" label={`给「${batch.name}」改名`} tip="改名" onClick={() => setDialog('rename')}><Pencil /></TipButton>
      <TipButton className="icon-button is-danger" label={`删除「${batch.name}」`} tip="删除这一批" why={working ? `正在${working.title}，做完才能删` : null} onClick={() => setDialog('delete')}><Trash2 /></TipButton>
      {/* 点封面也是点它：整张封面都是这个按钮的范围，键盘只停一次 */}
      <button type="button" className="text-button card-open" aria-label={`标注「${batch.name}」`} disabled={counts.total === 0} onClick={annotate}>标注<ArrowRight /></button>
    </div>
    {dialog === 'rename' && <RenameDialog batch={batch} onClose={() => setDialog(null)} />}
    {dialog === 'delete' && <ConfirmDialog title={`删除「${batch.name}」`} action="删除这一批" onClose={() => setDialog(null)}
      onConfirm={async () => { await deleteBatch(project.id, batch.key); await refresh() }}>
      <p>这一批的 {formatCount(counts.total)} 张图片{counts.done > 0 && <>和<b>其中 {formatCount(counts.done)} 张的标注</b></>}会从服务器上删掉，不能恢复。你电脑里原来的文件不受影响。</p>
    </ConfirmDialog>}
  </li>
}

function RenameDialog({ batch, onClose }: { batch: Batch; onClose: () => void }) {
  const { project, refresh } = useProject()
  const [name, setName] = useState(batch.name)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    try {
      await renameBatch(project.id, batch.key, name)
      await refresh()
      onClose()
    } catch (failure) {
      setError(errorMessage(failure))
      setBusy(false)
    }
  }
  return <Dialog title="给这一批改名" onClose={onClose} busy={busy}><form onSubmit={submit}>
    <label className="field"><span>名字</span><input value={name} maxLength={120} required autoComplete="off" data-autofocus onChange={event => setName(event.target.value)} /></label>
    {error && <Banner kind="error">{error}</Banner>}
    <footer>
      <button type="button" className="button" disabled={busy} onClick={onClose}>取消</button>
      <SubmitButton busy={busy} disabled={!name.trim()}>保存</SubmitButton>
    </footer>
  </form></Dialog>
}
