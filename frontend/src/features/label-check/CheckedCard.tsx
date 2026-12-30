import { shortName } from '../../entities/images'
import { openDifferences, ratio } from '../../entities/labelCheck'
import type { CheckedImage } from '../../entities/types'
import { ArrowRight, Check } from '../../shared/icons'
import { CheckedShot } from './CheckedShot'
import { DifferenceList, type OnFix } from './DifferenceList'

export const SCORE_NOTE = '检查时差多少，越大越值得先看：漏标、类别不同按模型的置信度算，多标算 1，没对齐按 1 减重叠，几处加起来。处理以后也不变，所以列表的顺序不会跳'

/** 和模型对不上的一张图片：点图放大看，每一处都能当场处理。 */
export function CheckedCard({ image, batchName, busy, marked, onZoom, onAnnotate, onFix }: {
  image: CheckedImage
  /** 只检查了一批的时候不用写。 */
  batchName: string | null
  busy: boolean
  /** 刚从标注页回来，去之前看的就是它：闪一下，好找。 */
  marked: boolean
  onZoom: () => void
  onAnnotate: () => void
  onFix: OnFix
}) {
  const open = openDifferences(image).map(difference => difference.id)
  const name = shortName(image)
  return <li className={`checked ${open.length === 0 ? 'is-done' : ''} ${marked ? 'is-marked' : ''}`} data-image={image.name}>
    <button type="button" className="checked-picture" aria-label={`放大看「${name}」`} onClick={onZoom}><CheckedShot image={image} /></button>
    <div className="checked-body">
      <div className="checked-head">
        <p title={image.name}><b>{name}</b>{batchName !== null && <small>{batchName}</small>}</p>
        {open.length === 0 && !image.gone && image.differences.length > 0 && <span className="checked-done"><Check />处理过了</span>}
        <span className="pill" title={SCORE_NOTE}>差 {ratio(image.score)}</span>
      </div>
      <DifferenceList image={image} busy={busy} onFix={onFix} />
      <div className="checked-foot">
        {open.length > 1 && <>
          <button type="button" className="button button-small button-primary" disabled={busy} onClick={() => onFix('apply', open)}>全按模型改</button>
          <button type="button" className="button button-small" disabled={busy} onClick={() => onFix('keep', open)}>全不改</button>
        </>}
        {!image.gone && <button type="button" className="text-button" onClick={onAnnotate}>去标注页改这一张<ArrowRight /></button>}
      </div>
    </div>
  </li>
}
