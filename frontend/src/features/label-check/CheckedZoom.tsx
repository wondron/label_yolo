import { useEffect, useRef } from 'react'
import { shortName } from '../../entities/images'
import { openDifferences, ratio } from '../../entities/labelCheck'
import type { CheckedImage, FixAction } from '../../entities/types'
import { Dialog } from '../../shared/dialog'
import { ArrowLeft, ArrowRight, SquareDashedMousePointer } from '../../shared/icons'
import { TipButton } from '../../shared/tip'
import { Banner } from '../../shared/ui'
import { SCORE_NOTE } from './CheckedCard'
import { CheckedShot } from './CheckedShot'
import { DifferenceList } from './DifferenceList'

/** 图显示出来这么久以后按键才算：连按两下时，第二下不能把还没看清的下一张也处理了。和标注页一样。 */
const MIN_LOOK_MS = 250

/**
 * 放大看一张，用键盘一路处理下去：A 把没处理的都按模型改，S 都不改，做完看下一张；左右方向键换图；E 去标注页改这一张；Esc 关。
 * 没有要处理的了，A 和 S 就只是看下一张。
 */
export function CheckedZoom({ image, place, batchName, busy, error, hasPrevious, hasNext, onFix, onStep, onAnnotate, onClose, onErrorRead }: {
  image: CheckedImage
  /** 「第 3 / 57 张」；处理完不再列了的，没有。 */
  place: string | null
  batchName: string
  busy: boolean
  error: string | null
  hasPrevious: boolean
  hasNext: boolean
  /** next：做完看下一张。 */
  onFix: (action: FixAction, ids: number[], next: boolean) => void
  onStep: (by: 1 | -1) => void
  onAnnotate: () => void
  onClose: () => void
  onErrorRead: () => void
}) {
  const open = openDifferences(image).map(difference => difference.id)
  const shown = useRef({ name: '', at: 0 })

  /** 这张图里没处理的都这么办。 */
  function settle(action: FixAction) {
    if (busy) return
    if (open.length > 0) onFix(action, open, true)
    else if (hasNext) onStep(1)
  }

  function onKey(event: KeyboardEvent) {
    if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey) return
    const key = event.key.toLowerCase()
    const seen = shown.current.name === image.name && performance.now() - shown.current.at >= MIN_LOOK_MS
    if (key === 'arrowright') { if (hasNext) onStep(1) }
    else if (key === 'arrowleft') { if (hasPrevious) onStep(-1) }
    else if (!['a', 's', 'e'].includes(key)) return
    else if (event.repeat || !seen) { /* 按住不放、还没看清：不算 */ }
    else if (key !== 'e') settle(key === 'a' ? 'apply' : 'keep')
    else if (!image.gone) onAnnotate()
    event.preventDefault()
  }
  const keys = useRef(onKey)
  useEffect(() => { keys.current = onKey })
  useEffect(() => {
    const listen = (event: KeyboardEvent) => keys.current(event)
    window.addEventListener('keydown', listen)
    return () => window.removeEventListener('keydown', listen)
  }, [])

  return <Dialog title={shortName(image)} onClose={onClose}>
    {/* 焦点放在内容上，不放在哪个按钮上：随手一个空格不会按到它 */}
    <div className="zoom" tabIndex={-1} data-autofocus>
      <div className="zoom-picture"><CheckedShot key={image.name} image={image} eager onShown={() => { shown.current = { name: image.name, at: performance.now() } }} /></div>
      <div className="zoom-side">
        <div className="checked-head">
          <p title={image.name}><b>{place ?? '不在列表里了'}</b><small>{batchName}</small></p>
          <span className="pill" title={SCORE_NOTE}>差 {ratio(image.score)}</span>
        </div>
        {error && <Banner kind="error" onDismiss={onErrorRead}>{error}</Banner>}
        <div className="zoom-list"><DifferenceList image={image} busy={busy} onFix={(action, ids) => onFix(action, ids, false)} /></div>
        <div className="zoom-actions">
          <TipButton className="button button-primary" hint="没处理的都按模型的改，然后看下一张" keys="A" disabled={busy || open.length === 0} onClick={() => settle('apply')}>{open.length > 1 ? '全按模型改' : '按模型改'}<kbd aria-hidden="true">A</kbd></TipButton>
          <TipButton className="button" hint="标注没错，都不改，然后看下一张" keys="S" disabled={busy || open.length === 0} onClick={() => settle('keep')}>{open.length > 1 ? '全不改' : '不改'}<kbd aria-hidden="true">S</kbd></TipButton>
          <button type="button" className="button" aria-keyshortcuts="ArrowLeft" disabled={!hasPrevious} onClick={() => onStep(-1)}><ArrowLeft />上一张</button>
          <button type="button" className="button" aria-keyshortcuts="ArrowRight" disabled={!hasNext} onClick={() => onStep(1)}>下一张<ArrowRight /></button>
          <button type="button" className="button is-wide" aria-keyshortcuts="E" disabled={image.gone} onClick={onAnnotate}><SquareDashedMousePointer />去标注页改这一张<kbd aria-hidden="true">E</kbd></button>
        </div>
      </div>
    </div>
  </Dialog>
}
