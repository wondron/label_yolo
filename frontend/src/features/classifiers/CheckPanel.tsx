import { useEffect, useId, useState, type FormEvent } from 'react'
import { classColor, className } from '../../entities/classes'
import { checkRows, checkShares, parseThreshold, type Share } from '../../entities/classifiers'
import type { Classifier, Training } from '../../entities/types'
import { formatCount } from '../../shared/format'
import { Banner, Panel } from '../../shared/ui'
import { useProject } from '../workspace/useProject'

/** 训练得怎么样，用哪个阈值。 */
export function CheckPanel({ classifier: { base_class, picked_class, threshold }, training, onThreshold }: {
  classifier: Classifier
  training: Training
  onThreshold: (threshold: number) => void
}) {
  const { classes } = useProject()
  const group = useId()
  const base = className(classes, base_class)
  const picked = className(classes, picked_class)
  const { train_images, val_images, train_boxes, current } = training

  return <Panel title="检验结果">
    <div className="panel-body">
      {training.warning && <Banner kind="info">{training.warning}</Banner>}
      <p>训练用了 {formatCount(train_images)} 张图片，里面有「{base}」{formatCount(train_boxes.base)} 个框、「{picked}」{formatCount(train_boxes.picked)} 个。下面是拿另外 {formatCount(val_images)} 张没参加训练的检验出来的。</p>
      <p>把握超过阈值，才算「{picked}」：阈值越高，错挑的越少，找出来的也越少。点一行就用那个阈值，不用重新训练。</p>
    </div>
    <div className="table-scroll"><table className="table check-table">
      <thead><tr><th>阈值</th><th>找出来的「{picked}」</th><th>被错当成「{picked}」的「{base}」</th></tr></thead>
      <tbody>{checkRows(training).map(row => {
        const { found, mistaken } = checkShares(training, row)
        const inUse = row.threshold === current.threshold
        return <tr key={row.threshold} className={inUse ? 'is-current' : ''} onClick={event => { if (!(event.target as Element).closest('label')) onThreshold(row.threshold) }}>
          <td><label className="check"><input type="radio" name={group} checked={inUse} onChange={() => onThreshold(row.threshold)} /><span>{row.threshold}</span>{inUse && <span className="pill">正在用</span>}</label></td>
          <td><ShareCell share={found} color={classColor(picked_class)} /></td>
          <td><ShareCell share={mistaken} color={classColor(base_class)} /></td>
        </tr>
      })}</tbody>
    </table></div>
    <ThresholdForm threshold={threshold} onThreshold={onThreshold} />
  </Panel>
}

function ShareCell({ share: { count, total, ratio }, color }: { share: Share; color: string }) {
  if (ratio === null) return <span className="muted">没有框</span>
  return <span className="share">
    <span className="share-text"><b>{(ratio * 100).toFixed(1)}%</b><span>（{formatCount(count)} / {formatCount(total)}）</span></span>
    <span className="class-track"><span style={{ width: `${ratio * 100}%`, background: color }} /></span>
  </span>
}

/** 表里没有的阈值，自己填。 */
function ThresholdForm({ threshold, onThreshold }: { threshold: number; onThreshold: (threshold: number) => void }) {
  const id = useId()
  /** 正在填的、填得不对的字；没在填是 null，显示现在用的。 */
  const [text, setText] = useState<string | null>(null)
  /** 填完了还不对才说，正在填的时候不说。 */
  const [wrong, setWrong] = useState(false)
  useEffect(() => { setText(null); setWrong(false) }, [threshold]) // 点了表里的一行，这里跟着变

  function use(event?: FormEvent) {
    event?.preventDefault()
    if (text === null) return
    const value = parseThreshold(text)
    setWrong(value === null)
    if (value === null) return
    setText(null)
    onThreshold(value)
  }
  return <form className="panel-foot threshold" onSubmit={use}>
    <label htmlFor={id}>也可以自己填</label>
    <input id={id} inputMode="decimal" autoComplete="off" value={text ?? String(threshold)} aria-invalid={wrong} aria-describedby={`${id}-note`} onChange={event => setText(event.target.value)} onBlur={() => use()} />
    <span id={`${id}-note`} className={wrong ? 'is-error' : 'muted'}>大于 0、小于 1，最多 4 位小数</span>
  </form>
}
