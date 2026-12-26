import type { Box } from '../../entities/types'

export interface Point { x: number; y: number }
export interface Size { width: number; height: number }

/** 图片画在画布的哪儿：左上角，和一个图片像素占几个屏幕像素。 */
export interface Viewport { x: number; y: number; scale: number }

export type Corners = Pick<Box, 'x1' | 'y1' | 'x2' | 'y2'>

export type Handle = 'nw' | 'n' | 'ne' | 'e' | 'se' | 's' | 'sw' | 'w'
export const HANDLES: readonly Handle[] = ['nw', 'n', 'ne', 'e', 'se', 's', 'sw', 'w']

/** 框最短的一边，图片像素：再小就是手抖，训练也用不上。 */
export const MIN_BOX_PIXELS = 3
export const MAX_SCALE = 24

export function clamp(value: number, low: number, high: number): number {
  return Math.min(Math.max(value, low), high)
}

// -- 画布 --------------------------------------------------------------------------------------

/** 整张图居中放下。小图也放大，标起来才看得清。 */
export function fitViewport(image: Size, container: Size, margin = 12): Viewport {
  const scale = clamp(
    Math.min((container.width - 2 * margin) / image.width, (container.height - 2 * margin) / image.height),
    0.01, MAX_SCALE,
  )
  return { scale, x: (container.width - image.width * scale) / 2, y: (container.height - image.height * scale) / 2 }
}

/** 放大到 scale，at（画布上的一点）下面的画面不动。 */
export function setScale(viewport: Viewport, at: Point, scale: number, minScale: number): Viewport {
  const next = clamp(scale, Math.min(minScale, viewport.scale), MAX_SCALE)
  const ratio = next / viewport.scale
  return { scale: next, x: at.x - (at.x - viewport.x) * ratio, y: at.y - (at.y - viewport.y) * ratio }
}

/** 画布上的点 → 占图片宽高的比例；在图片外面时会超出 0 到 1。 */
export function toFraction(viewport: Viewport, image: Size, at: Point): Point {
  return {
    x: (at.x - viewport.x) / (image.width * viewport.scale),
    y: (at.y - viewport.y) / (image.height * viewport.scale),
  }
}

export function toScreen(viewport: Viewport, image: Size, box: Corners): { x: number; y: number; width: number; height: number } {
  const width = image.width * viewport.scale
  const height = image.height * viewport.scale
  return {
    x: viewport.x + box.x1 * width,
    y: viewport.y + box.y1 * height,
    width: (box.x2 - box.x1) * width,
    height: (box.y2 - box.y1) * height,
  }
}

// -- 框 ----------------------------------------------------------------------------------------

/** 两个点撑开的框，超出图片的部分切掉。 */
export function boxBetween(a: Point, b: Point): Corners {
  const x = [clamp(a.x, 0, 1), clamp(b.x, 0, 1)]
  const y = [clamp(a.y, 0, 1), clamp(b.y, 0, 1)]
  return { x1: Math.min(...x), y1: Math.min(...y), x2: Math.max(...x), y2: Math.max(...y) }
}

export function isLargeEnough(box: Corners, image: Size): boolean {
  return (box.x2 - box.x1) * image.width >= MIN_BOX_PIXELS && (box.y2 - box.y1) * image.height >= MIN_BOX_PIXELS
}

/** 挪动，大小不变，碰到图片边就停。 */
export function moveBox<T extends Corners>(box: T, dx: number, dy: number): T {
  const x = clamp(dx, -box.x1, 1 - box.x2)
  const y = clamp(dy, -box.y1, 1 - box.y2)
  return { ...box, x1: box.x1 + x, y1: box.y1 + y, x2: box.x2 + x, y2: box.y2 + y }
}

/** 从不动的那条边到拖着的那条边，至少隔 min，不出图片。 */
function span(fixed: number, moving: number, min: number): [number, number] {
  const target = clamp(moving, 0, 1)
  if (Math.abs(target - fixed) >= min) return target < fixed ? [target, fixed] : [fixed, target]
  if (target < fixed) return fixed - min >= 0 ? [fixed - min, fixed] : [0, min]
  return fixed + min <= 1 ? [fixed, fixed + min] : [1 - min, 1]
}

/** 拖一个角或一条边到 to。拖过了对面那条边，框就翻过去。 */
export function resizeBox<T extends Corners>(box: T, handle: Handle, to: Point, image: Size): T {
  let { x1, y1, x2, y2 } = box
  if (handle.includes('w')) [x1, x2] = span(x2, to.x, MIN_BOX_PIXELS / image.width)
  if (handle.includes('e')) [x1, x2] = span(x1, to.x, MIN_BOX_PIXELS / image.width)
  if (handle.includes('n')) [y1, y2] = span(y2, to.y, MIN_BOX_PIXELS / image.height)
  if (handle.includes('s')) [y1, y2] = span(y1, to.y, MIN_BOX_PIXELS / image.height)
  return { ...box, x1, y1, x2, y2 }
}

export function contains(box: Corners, at: Point): boolean {
  return at.x >= box.x1 && at.x <= box.x2 && at.y >= box.y1 && at.y <= box.y2
}

/** 点到的最小的那个框：人头框在人的框里面，也点得到。 */
export function boxAt<T extends Corners>(boxes: readonly T[], at: Point): T | null {
  const area = (box: Corners) => (box.x2 - box.x1) * (box.y2 - box.y1)
  return boxes.filter(box => contains(box, at)).sort((a, b) => area(a) - area(b))[0] ?? null
}
