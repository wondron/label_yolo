import { useState, type CSSProperties } from 'react'
import { imageUrl } from '../../entities/api'
import type { Box, CheckedImage } from '../../entities/types'
import { useProject } from '../workspace/useProject'

function Outline({ box: { x1, y1, x2, y2 }, dashed = false }: { box: Box; dashed?: boolean }) {
  const place = { x: x1, y: y1, width: x2 - x1, height: y2 - y1 }
  // 底下垫一圈白的：图片什么颜色都看得见
  return <><rect className="shot-under" {...place} /><rect className={dashed ? 'is-dashed' : ''} {...place} /></>
}

/**
 * 原图，上面画出和模型对不上的地方：标注的框是实线，模型的框是虚线，颜色是哪一种差异，编号和旁边的清单一样。对得上的框不画，
 * 处理过的画得淡。
 */
export function CheckedShot({ image, eager = false, onShown }: {
  image: CheckedImage
  /** 马上就要看的：不等滚到眼前再读。 */
  eager?: boolean
  onShown?: () => void
}) {
  const { project } = useProject()
  const [failed, setFailed] = useState(false)
  const { width, height, differences } = image
  return <span className="shot" style={{ '--ratio': width / height } as CSSProperties}>
    <img src={imageUrl(project.id, image)} alt="" width={width} height={height} decoding="async" draggable={false}
      loading={eager ? 'eager' : 'lazy'} fetchPriority={eager ? 'high' : 'auto'} onLoad={onShown} onError={() => setFailed(true)} />
    {failed ? <span className="shot-note">这张图片打不开了</span> : <>
      <svg viewBox="0 0 1 1" preserveAspectRatio="none" aria-hidden="true">
        {differences.map(({ id, kind, state, label, found }) => <g key={id} className={`kind-${kind} ${state === 'open' ? '' : 'is-handled'}`}>
          {label && <Outline box={label} />}{found && <Outline box={found} dashed />}
        </g>)}
      </svg>
      {differences.map(({ id, kind, state, label, found }, index) => {
        const box = label ?? found
        return box && <i key={id} aria-hidden="true" className={`shot-number kind-${kind} ${state === 'open' ? '' : 'is-handled'} ${box.y1 < 0.08 ? 'is-inside' : ''}`}
          style={{ left: `${box.x1 * 100}%`, top: `${box.y1 * 100}%` }}>{index + 1}</i>
      })}
    </>}
  </span>
}
