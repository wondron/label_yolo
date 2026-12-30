import { KIND_NAMES, KIND_NOTES, applyNote, applyText, differenceText, handledText } from '../../entities/labelCheck'
import type { CheckedImage, FixAction } from '../../entities/types'
import { CircleAlert, CircleCheck, Undo2 } from '../../shared/icons'
import { TipButton } from '../../shared/tip'
import { useProject } from '../workspace/useProject'

/** 处理几处差异，说的是它们的编号。 */
export type OnFix = (action: FixAction, ids: number[]) => void

/** 一张图里的每一处，编号和图上的一样。没处理的后面能按模型改、能说不改；处理过的写着怎么处理的，能撤销。 */
export function DifferenceList({ image: { gone, differences }, busy, onFix }: {
  image: CheckedImage
  /** 这张正在处理，按钮先不管用。 */
  busy: boolean
  onFix: OnFix
}) {
  const { classes } = useProject()
  if (gone) return <p className="checked-note"><CircleAlert />这张图已经删掉、跳过，或者标注读不出来了，这里没有可处理的。</p>
  if (differences.length === 0) return <p className="checked-note is-good"><CircleCheck />标注改过了，现在和模型对得上。</p>
  return <ol className="differences">{differences.map((difference, index) => {
    const { id, kind, state } = difference
    return <li key={id} className={state === 'open' ? '' : 'is-handled'}>
      <i className={`kind-number kind-${kind}`}>{index + 1}</i>
      <p><b title={KIND_NOTES[kind]}>{KIND_NAMES[kind]}</b>{differenceText(difference, classes)}</p>
      <span className="difference-actions">{state === 'open' ? <>
        <TipButton className="button button-small button-primary" hint={applyNote(difference, classes)} disabled={busy} onClick={() => onFix('apply', [id])}>{applyText(difference, classes)}</TipButton>
        <TipButton className="button button-small" hint="标注没错，这一处不改" disabled={busy} onClick={() => onFix('keep', [id])}>不改</TipButton>
      </> : <>
        <em className={`is-${state}`}>{handledText(difference, classes)}</em>
        <button type="button" className="text-button" aria-label={`撤销第 ${index + 1} 处`} aria-disabled={busy || undefined} onClick={() => { if (!busy) onFix('undo', [id]) }}><Undo2 />撤销</button>
      </>}</span>
    </li>
  })}</ol>
}
