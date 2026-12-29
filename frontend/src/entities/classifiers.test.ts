import { describe, expect, it } from 'vitest'
import {
  checkRows, checkShares, isIntact, latestTraining, mergedClasses, parseMinSide, parseThreshold, sumBoxes, takenClasses, titleOf, unlabelledClasses,
  withChange, workingClassifiers,
} from './classifiers'
import type { Classifier, Job, Training } from './types'

const CLASSES = ['人', '人头', '后脑勺', '杯子']

function classifier(base_class: number, picked_class: number, change: Partial<Classifier> = {}): Classifier {
  return {
    name: `${base_class}-${picked_class}`, base_class, picked_class, enabled: true, threshold: 0.5, min_side: 80, flip: true,
    created_at: '2026-12-28T10:00:00+00:00', problem: null, training: null, ...change,
  }
}

function training(change: Partial<Training> = {}): Training {
  return {
    trained_at: '2026-12-28T10:05:00+00:00', train_images: 48, val_images: 12, train_boxes: { base: 4551, picked: 1326 },
    val_boxes: { base: 1216, picked: 457 }, warning: null,
    current: { threshold: 0.5, base_right: 1029, picked_right: 393 },
    table: [{ threshold: 0.5, base_right: 1029, picked_right: 393 }, { threshold: 0.9, base_right: 1187, picked_right: 267 }],
    ...change,
  }
}

describe('检验结果', () => {
  it('找出来的按「挑出来的类别」算，错挑的是「原来的类别」里没认对的', () => {
    const { found, mistaken } = checkShares(training(), training().table[1])
    expect(found).toEqual({ count: 267, total: 457, ratio: 267 / 457 })
    expect(mistaken).toEqual({ count: 29, total: 1216, ratio: 29 / 1216 })
  })

  it('留作检验的图片里没有这一类的框：没有比例，不是 NaN', () => {
    const { found, mistaken } = checkShares(training({ val_boxes: { base: 0, picked: 0 } }), { threshold: 0.5, base_right: 0, picked_right: 0 })
    expect([found.ratio, mistaken.ratio]).toEqual([null, null])
  })

  it('现在的阈值不在表里，按大小插进去一行；在表里就不多出来', () => {
    const current = { threshold: 0.75, base_right: 1100, picked_right: 330 }
    expect(checkRows(training({ current })).map(row => row.threshold)).toEqual([0.5, 0.75, 0.9])
    expect(checkRows(training())).toHaveLength(2)
  })

  it('换阈值不等后端：表里有的马上换成那一行的结果，没有的先留着原来的', () => {
    const before = classifier(1, 2, { training: training() })
    expect(withChange(before, { threshold: 0.9 })).toMatchObject({ threshold: 0.9, training: { current: { threshold: 0.9, picked_right: 267 } } })
    expect(withChange(before, { threshold: 0.93 })).toMatchObject({ threshold: 0.93, training: { current: { threshold: 0.5 } } })
    expect(withChange(before, { enabled: false })).toEqual({ ...before, enabled: false })
  })

  it('填的阈值：大于 0、小于 1，最多 4 位小数', () => {
    expect(['0.93', ' .5 ', '0.98765'].map(parseThreshold)).toEqual([0.93, 0.5, 0.9877])
    expect(['', '0', '1', '0.00001', '0.99999', '90', '-0.5', '半'].map(parseThreshold)).toEqual(Array(8).fill(null))
  })
})

describe('训练', () => {
  it('最小边要是 8 到 1024 的整数', () => {
    expect(['8', ' 80 ', '1024'].map(parseMinSide)).toEqual([8, 80, 1024])
    expect(['', '7', '1025', '80.5', '-80', '八十'].map(parseMinSide)).toEqual(Array(6).fill(null))
  })

  it('几批加起来有多少框', () => {
    const boxes = { base: { total: 30, large: 24 }, picked: { total: 12, large: 9 } }
    expect(sumBoxes([{ batch: 'a', ...boxes }, { batch: 'b', ...boxes }])).toEqual({ base: { total: 60, large: 48 }, picked: { total: 24, large: 18 } })
    expect(sumBoxes([]).picked).toEqual({ total: 0, large: 0 })
  })

  it('找自己最近一次的训练：别的分类器的、别的任务不算，删掉重建以前的也不算', () => {
    const job = (id: string, change: Partial<Job>) => ({ id, kind: 'train', target: '1-2', created_at: '2026-12-28T10:01:00+00:00', ...change }) as Job
    const jobs = [
      job('导出', { kind: 'export', target: null }), job('别人的', { target: '0-3' }), job('最近的', {}), job('更早的', { created_at: '2026-12-28T10:00:30+00:00' }),
    ]
    expect(latestTraining(jobs, classifier(1, 2))?.id).toBe('最近的')
    expect(latestTraining(jobs, classifier(1, 2, { created_at: '2026-12-28T10:02:00+00:00' }))).toBeUndefined()
  })
})

describe('自动标注时', () => {
  const covered = new Set([0, 1]) // 检测模型只标得出「人」和「人头」

  it('会起作用的：开着、能用，至少一个类别是检测模型标得出来的', () => {
    const names = (change: Partial<Classifier>, seen: ReadonlySet<number> = covered) => workingClassifiers([classifier(1, 2, change)], seen).length
    expect([names({}), names({ enabled: false }), names({ problem: '还没有训练' })]).toEqual([1, 0, 0])
    expect(names({}, new Set([2]))).toBe(1) // 只标得出后脑勺也一样：它的框也会重新定
    expect(names({}, new Set([0, 3]))).toBe(0)
  })

  it('分类器会挑出来的类别，不再说「模型不会标」', () => {
    expect(unlabelledClasses(CLASSES, covered, [])).toEqual(['后脑勺', '杯子'])
    expect(unlabelledClasses(CLASSES, covered, [classifier(1, 2)])).toEqual(['杯子'])
    expect(unlabelledClasses(CLASSES, new Set([2]), [classifier(1, 2)])).toEqual(['人', '杯子']) // 反过来，原来的类别也标得出来
  })
})

describe('导出时合并', () => {
  it('挑出来的并回原来的；取消勾选的、类别已经不在的不并', () => {
    const all = [classifier(1, 2), classifier(3, 0), classifier(1, 9)]
    expect(mergedClasses(all, CLASSES, new Set())).toEqual({ 2: 1, 0: 3 })
    expect(mergedClasses(all, CLASSES, new Set(['1-2']))).toEqual({ 0: 3 })
    expect(mergedClasses([], CLASSES, new Set())).toEqual({})
  })
})

it('类别用掉了没有，在哪个分类器里；类别不在了的也叫得出名字', () => {
  const head = classifier(1, 2)
  expect([...takenClasses([head])]).toEqual([[1, head], [2, head]])
  expect(titleOf(head, CLASSES)).toBe('从「人头」里挑「后脑勺」')
  expect([isIntact(head, CLASSES), isIntact(head, CLASSES.slice(0, 2))]).toEqual([true, false])
  expect(titleOf(head, CLASSES.slice(0, 2))).toBe('从「人头」里挑「类别 2（没有定义）」')
})
