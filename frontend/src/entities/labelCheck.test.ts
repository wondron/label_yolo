import { describe, expect, it } from 'vitest'
import {
  NO_CHECK_FILTER, NO_PLACE, applyNote, applyText, checkQuery, classRows, countOf, differenceText, handledText, isFiltered, isStillOpen, leftText,
  nextOffset, openDifferences, pageText, placeIn, shareText,
} from './labelCheck'
import type { CheckedImage, Difference, LabelCheck } from './types'

const CLASSES = ['人', '人头', '帽子']
const LABEL = { class_id: 1, x1: 0.1, y1: 0.1, x2: 0.3, y2: 0.3 }
const FOUND = { class_id: 2, x1: 0.1, y1: 0.1, x2: 0.3, y2: 0.3, confidence: 0.934 }

const difference = (change: Partial<Difference> & Pick<Difference, 'kind'>): Difference => ({ id: 0, state: 'open', label: null, found: null, iou: null, ...change })
const MISSING = difference({ kind: 'missing', found: FOUND })
const EXTRA = difference({ kind: 'extra', label: LABEL })
const WRONG = difference({ kind: 'class', label: LABEL, found: FOUND, iou: 0.82 })
const SHIFTED = difference({ kind: 'shifted', label: LABEL, found: { ...FOUND, class_id: 1 }, iou: 0.314 })

const image = (name: string, differences: Difference[], change: Partial<CheckedImage> = {}): CheckedImage => (
  { batch: '照片_1a2b3c', name, width: 640, height: 480, score: 1, changed: false, gone: false, differences, ...change })

describe('一处差异怎么说', () => {
  const each = (say: (entry: Difference, classes: readonly string[]) => string, change: Partial<Difference> = {}) =>
    [MISSING, EXTRA, WRONG, SHIFTED].map(entry => say({ ...entry, ...change }, CLASSES))

  it('差在哪儿', () => {
    expect(each(differenceText)).toEqual([
      '模型找到「帽子」（置信度 0.93），标注里没有', '标注了「人头」，模型没找到', '标注是「人头」，模型说是「帽子」（置信度 0.93）', '「人头」的框没对齐，重叠只有 0.31',
    ])
    expect(differenceText({ ...EXTRA, label: { ...LABEL, class_id: 9 } }, CLASSES)).toBe('标注了「类别 9（没有定义）」，模型没找到')
  })

  it('按模型改会怎么改，改完写什么', () => {
    expect(each(applyText)).toEqual(['加上', '删掉', '改成「帽子」', '用模型的框'])
    expect(each(applyNote)).toEqual(['把模型找到的「帽子」加进标注', '把标注里的这个「人头」删掉', '只改类别，从「人头」改成「帽子」，框不动', '换成模型的框，类别还是「人头」'])
    expect(each(handledText, { state: 'applied' })).toEqual(['已加上', '已删掉', '已改成「帽子」', '已换成模型的框'])
    expect(each(handledText, { state: 'kept' })).toEqual(['没改', '没改', '没改', '没改'])
  })
})

describe('筛选、翻页', () => {
  it('只带上选了的条件', () => {
    expect(checkQuery(NO_CHECK_FILTER, 0, 24)).toBe('offset=0&limit=24')
    expect(checkQuery({ kind: 'missing', classId: 0, batch: '照片_1a', openOnly: true }, 48, 24))
      .toBe('offset=48&limit=24&kind=missing&class_id=0&batch=%E7%85%A7%E7%89%87_1a&open_only=true')
    expect([NO_CHECK_FILTER, { ...NO_CHECK_FILTER, classId: 0 }, { ...NO_CHECK_FILTER, openOnly: true }].map(isFiltered)).toEqual([false, true, true])
  })

  const some = image('a', [{ ...MISSING, state: 'applied' }, { ...EXTRA, id: 1 }, { ...WRONG, id: 2, state: 'kept' }])

  it('没处理的只有还开着的那几处；图片没了就都不算', () => {
    expect(openDifferences(some).map(entry => entry.id)).toEqual([1])
    expect(openDifferences({ ...some, gone: true })).toEqual([])
  })

  it('只看没处理的时还列不列它：要没处理的那一处符合筛选', () => {
    const listed = (change: object) => isStillOpen(some, { ...NO_CHECK_FILTER, openOnly: true, ...change })
    expect([listed({}), listed({ kind: 'extra' }), listed({ kind: 'extra', classId: 1 })]).toEqual([true, true, true])
    expect([listed({ kind: 'missing' }), listed({ kind: 'class' }), listed({ classId: 2 })]).toEqual([false, false, false]) // 都处理过了
  })

  it('只看没处理的时，处理掉几张，下一页就早几张开始，一张不漏', () => {
    const done = image('b', [{ ...EXTRA, state: 'kept' }])
    const page = [some, done, image('c', [EXTRA]), done]
    expect(nextOffset(24, page, NO_CHECK_FILTER)).toBe(28)
    expect(nextOffset(24, page, { ...NO_CHECK_FILTER, openOnly: true })).toBe(26)
    expect(pageText(24, 11, 131)).toBe('第 25–35 张，共 131 张')
  })
})

describe('汇总', () => {
  const classes = [
    { class_id: 0, labels: 500, missing: 1, extra: 0, wrong: 0, shifted: 1 },
    { class_id: 1, labels: 80, missing: 3, extra: 2, wrong: 4, shifted: 5 },
    { class_id: 2, labels: 60, missing: 0, extra: 2, wrong: 0, shifted: 0 },
  ]

  it('差异多的类别在前，一样多的按编号', () => {
    expect(classRows({ classes } as LabelCheck).map(entry => entry.class_id)).toEqual([1, 0, 2])
    expect((['missing', 'extra', 'class', 'shifted'] as const).map(kind => countOf(classes[1], kind))).toEqual([3, 2, 4, 5])
  })

  it('占多少，还剩多少', () => {
    expect([shareText(25, 200), shareText(3, 200), shareText(1, 5000), shareText(0, 200), shareText(200, 200), shareText(0, 0)])
      .toEqual(['13%', '1.5%', '不到 0.1%', '0%', '100%', '0%'])
    expect([[25, 25], [25, 9], [25, 0], [0, 0]].map(([differing, open]) => leftText({ differing, open })))
      .toEqual(['25 张都还没处理', '还有 9 张没处理，共 25 张', '25 张都处理过了', ''])
  })
})

it('看到哪儿了：还是这一次检查的就接着看，重新检查过就从头', () => {
  const place = { check: 'a', filter: { ...NO_CHECK_FILTER, classId: 1 }, offset: 24, focus: { name: 'x', seat: 3, zoomed: true } }
  expect(placeIn(place, 'a')).toBe(place)
  expect(placeIn(place, 'b')).toEqual({ ...NO_PLACE, check: 'b' })
})
