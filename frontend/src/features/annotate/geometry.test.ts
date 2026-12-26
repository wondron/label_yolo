import { describe, expect, it } from 'vitest'
import { boxAt, boxBetween, fitViewport, isLargeEnough, moveBox, resizeBox, setScale, toFraction, toScreen } from './geometry'

const image = { width: 200, height: 100 }
const box = { x1: 0.2, y1: 0.2, x2: 0.6, y2: 0.8 }

describe('画布上的位置', () => {
  it('整张图居中放下，来回换算不走样', () => {
    const viewport = fitViewport(image, { width: 424, height: 424 }, 12)
    expect(viewport).toEqual({ scale: 2, x: 12, y: 112 })
    const { x, y } = toScreen(viewport, image, box)
    const back = toFraction(viewport, image, { x, y })
    expect(back.x).toBeCloseTo(box.x1)
    expect(back.y).toBeCloseTo(box.y1)
  })

  it('缩放时鼠标下面的画面不动', () => {
    const before = fitViewport(image, { width: 424, height: 424 })
    const at = { x: 100, y: 200 }
    const after = setScale(before, at, 5, 0.1)
    expect(after.scale).toBe(5)
    expect(toFraction(after, image, at).x).toBeCloseTo(toFraction(before, image, at).x)
  })

  it('不会缩得比下限还小，也不会放得太大', () => {
    const viewport = fitViewport(image, { width: 424, height: 424 })
    expect(setScale(viewport, { x: 0, y: 0 }, 0.001, 1).scale).toBe(1)
    expect(setScale(viewport, { x: 0, y: 0 }, 999, 1).scale).toBe(24)
  })
})

describe('框', () => {
  it('从哪个角开始拖都行，出了图片的切掉', () => {
    expect(boxBetween({ x: 0.9, y: 0.7 }, { x: -0.5, y: 0.1 })).toEqual({ x1: 0, y1: 0.1, x2: 0.9, y2: 0.7 })
  })

  it('手抖出来的小框不算', () => {
    expect(isLargeEnough({ x1: 0, y1: 0, x2: 0.01, y2: 0.5 }, image)).toBe(false)
    expect(isLargeEnough({ x1: 0, y1: 0, x2: 0.02, y2: 0.04 }, image)).toBe(true)
  })

  it('挪到边上就停，大小不变', () => {
    const moved = moveBox(box, 5, -5)
    expect(moved.x2).toBe(1)
    expect(moved.y1).toBe(0)
    expect(moved.x2 - moved.x1).toBeCloseTo(0.4)
  })

  it('一条边拖过对面，框翻过去；太窄时留最小宽度', () => {
    expect(resizeBox(box, 'e', { x: 0.1, y: 0 }, image)).toMatchObject({ x1: 0.1, x2: 0.2 })
    const thin = resizeBox(box, 'e', { x: 0.2, y: 0 }, image)
    expect((thin.x2 - thin.x1) * image.width).toBeCloseTo(3)
  })

  it('点人头选中人头，不选中外面的人', () => {
    const person = { ...box, name: '人' }
    const head = { x1: 0.3, y1: 0.2, x2: 0.4, y2: 0.35, name: '人头' }
    expect(boxAt([person, head], { x: 0.35, y: 0.3 })?.name).toBe('人头')
    expect(boxAt([person, head], { x: 0.5, y: 0.7 })?.name).toBe('人')
    expect(boxAt([person, head], { x: 0.9, y: 0.9 })).toBeNull()
  })
})
