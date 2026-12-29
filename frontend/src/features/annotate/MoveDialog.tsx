import { useId, useLayoutEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import { createBatch } from '../../entities/api'
import { isFrame } from '../../entities/images'
import { imageRef, isActive, type Batch, type BatchRecord } from '../../entities/types'
import { errorMessage } from '../../shared/api'
import { Dialog, SubmitButton } from '../../shared/dialog'
import { formatCount } from '../../shared/format'
import { Banner } from '../../shared/ui'
import { useProject } from '../workspace/useProject'
import { countIn } from './move'

/** 选挪到哪一批，没有合适的就当场建一批。 */
export function MoveDialog({ ids, suggested, onMove, onClose }: {
  ids: readonly string[]
  /** 上次挪到了哪一批：还能选的话，先替人选上。 */
  suggested: string | null
  /** choose 给出挪到哪一批，要新建的这时候才建。没挪成就抛出来，在这里说。 */
  onMove: (choose: () => Promise<BatchRecord>) => Promise<void>
  onClose: () => void
}) {
  const { project, batches, images, jobs, addBatch } = useProject()
  const homes = useMemo(() => new Set(ids.map(id => imageRef(id).batch)), [ids])
  const hasFrames = useMemo(() => ids.some(id => isFrame(imageRef(id))), [ids])
  /** 选了哪一批；null 是新建一批。 */
  const [to, setTo] = useState(() => batches.find(batch => batch.key === suggested && !whyNot(batch))?.key ?? null)
  const [name, setName] = useState('')
  /** 刚才在这里建的那一批。 */
  const [made, setMade] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const list = useRef<HTMLUListElement>(null)
  const about = useId()
  const target = batches.find(batch => batch.key === to) // 选好以后被别人删了的话，回到新建一批

  /** 这一批为什么不能选；能选是 null。 */
  function whyNot({ key }: Batch): string | null {
    if (homes.size === 1 && homes.has(key)) return '选中的都在这一批'
    const job = jobs.find(entry => isActive(entry) && entry.batches.includes(key))
    return job ? `正在${job.title}，做完才能挪进去` : null
  }

  // 先替人选上的那一批，可能在要滚一下才看得到的地方
  useLayoutEffect(() => { list.current?.querySelector('input:checked')?.scrollIntoView({ block: 'nearest' }) }, [])

  /** 挪到一半出错了的话，已经过去了几张。 */
  const across = useMemo(() => error === null || to === null ? 0 : countIn(to, ids.filter(id => imageRef(id).batch !== to), images), [error, to, ids, images])

  async function choose(): Promise<BatchRecord> {
    if (target) return target
    const batch = await createBatch(project.id, name)
    addBatch(batch)
    setTo(batch.key) // 已经建好了：下一步要是没成，再点一次不会又建一批
    setMade(batch.key)
    return batch
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await onMove(choose)
      onClose()
    } catch (failure) {
      setError(errorMessage(failure))
      setBusy(false)
    }
  }

  return <Dialog title={`把 ${formatCount(ids.length)} 张图片挪到另一批`} onClose={onClose} busy={busy} describedBy={about}>
    <form onSubmit={submit}>
      <p id={about}>图片和标注一起挪过去，标到哪一步不变。</p>
      <fieldset className="move-to"><legend>挪到哪一批</legend>
        <div className="move-new">
          <label className="check"><input type="radio" name="to" checked={!target} onChange={() => setTo(null)} /><span>新建一批</span></label>
          {/* 点进来、开始打字就是要新建；只是按 Tab 路过的不算 */}
          <input value={name} maxLength={120} required={!target} placeholder="给它起个名字" aria-label="新一批的名字" autoComplete="off" spellCheck={false}
            data-autofocus={!target || undefined} onPointerDown={() => setTo(null)} onChange={event => { setTo(null); setName(event.target.value) }} />
          {!target && batches.some(batch => batch.name === name.trim()) && <p>已经有一批叫这个名字了。要挪进那一批的话，在下面选它。</p>}
        </div>
        <ul ref={list} className="move-list">{batches.toReversed().map(batch => {
          const why = whyNot(batch)
          const note = why ?? (batch.key === made ? '刚建好的' : null)
          return <li key={batch.key}><label className={`check ${why ? 'is-off' : ''}`}>
            <input type="radio" name="to" checked={batch === target} disabled={why !== null} data-autofocus={batch === target || undefined} onChange={() => setTo(batch.key)} />
            <span>{batch.name}{note && <small>{note}</small>}</span>
            <span className="move-count">{formatCount(batch.counts.total)} 张</span>
          </label></li>
        })}</ul>
      </fieldset>
      {hasFrames && <Banner kind="info">里面有视频抽的帧。同一段视频的帧分在两批里的话，导出时相邻的帧可能一张在训练集、下一张在验证集，验证的分数会虚高。</Banner>}
      {error && <Banner kind="error">{error}{across > 0 && `。已经挪过去 ${formatCount(across)} 张，再点一次接着挪剩下的`}</Banner>}
      <footer>
        <button type="button" className="button" disabled={busy} onClick={onClose}>取消</button>
        <SubmitButton busy={busy} disabled={target ? whyNot(target) !== null : !name.trim()}>挪过去</SubmitButton>
      </footer>
    </form>
  </Dialog>
}
