import { className } from './classes'
import type { Box, CheckedClass, CheckedImage, Difference, DifferenceKind, LabelCheck } from './types'

/** 四种差异，页面上都按这个顺序列。 */
export const KINDS: readonly DifferenceKind[] = ['missing', 'extra', 'class', 'shifted']

export const KIND_NAMES: Record<DifferenceKind, string> = { missing: '漏标', extra: '多标', class: '类别不同', shifted: '没对齐' }

export const KIND_NOTES: Record<DifferenceKind, string> = {
  missing: '模型找到了，标注里没有：可能漏标了',
  extra: '标注里有，模型没找到：可能多标了，也可能模型还认不出',
  class: '位置对得上，类别不一样：可能点错了类别',
  shifted: '同一类，有重叠，但差得多：框的位置或大小可能画歪了',
}

/** 重叠阈值能填多大，和刚开始填的，和后端 core/constants.py 里的一样。 */
export const OVERLAP = { min: 0.1, max: 0.9, usual: 0.5 } as const

// -- 筛选、翻页 --------------------------------------------------------------------------------

/**
 * 列表里只看哪些，null 是不限。kind 和 classId 都给时，要有同一处差异两样都符合。看的是检查时的差异，所以处理过的图片还在
 * 原来的位置；openOnly 只看还有没处理的。
 */
export interface CheckFilter {
  readonly kind: DifferenceKind | null
  readonly classId: number | null
  readonly batch: string | null
  readonly openOnly: boolean
}

export const NO_CHECK_FILTER: CheckFilter = { kind: null, classId: null, batch: null, openOnly: false }

export function isFiltered({ kind, classId, batch, openOnly }: CheckFilter): boolean {
  return kind !== null || classId !== null || batch !== null || openOnly
}

export function checkQuery({ kind, classId, batch, openOnly }: CheckFilter, offset: number, limit: number): string {
  const query = new URLSearchParams({ offset: String(offset), limit: String(limit) })
  if (kind !== null) query.set('kind', kind)
  if (classId !== null) query.set('class_id', String(classId))
  if (batch !== null) query.set('batch', batch)
  if (openOnly) query.set('open_only', 'true')
  return query.toString()
}

/** 这张图还没处理的那几处。 */
export function openDifferences({ gone, differences }: CheckedImage): Difference[] {
  return gone ? [] : differences.filter(difference => difference.state === 'open')
}

/** 「只看没处理的」开着时，它还会不会列出来：筛了种类、类别的话，要没处理的那一处符合。 */
export function isStillOpen(image: CheckedImage, { kind, classId }: CheckFilter): boolean {
  return openDifferences(image).some(difference => (kind === null || difference.kind === kind)
    && (classId === null || difference.label?.class_id === classId || difference.found?.class_id === classId))
}

/**
 * 下一页从第几张开始。「只看没处理的」开着时，这一页里处理掉的几张在后端已经不列了，后面的往前补了这么多：还按整页翻会漏掉它们。
 */
export function nextOffset(offset: number, shown: readonly CheckedImage[], filter: CheckFilter): number {
  return offset + (filter.openOnly ? shown.filter(image => isStillOpen(image, filter)).length : shown.length)
}

export function pageText(offset: number, shown: number, total: number): string {
  return `第 ${offset + 1}–${offset + shown} 张，共 ${total} 张`
}

// -- 一处差异怎么说 ----------------------------------------------------------------------------

/** 0.934 → 0.93 */
export const ratio = (value: number) => value.toFixed(2)

const nameOf = (box: Box | null, classes: readonly string[]) => box ? `「${className(classes, box.class_id)}」` : ''
const sureness = (box: Box | null) => typeof box?.confidence === 'number' ? `（置信度 ${ratio(box.confidence)}）` : ''

export function differenceText({ kind, label, found, iou }: Difference, classes: readonly string[]): string {
  if (kind === 'missing') return `模型找到${nameOf(found, classes)}${sureness(found)}，标注里没有`
  if (kind === 'extra') return `标注了${nameOf(label, classes)}，模型没找到`
  if (kind === 'class') return `标注是${nameOf(label, classes)}，模型说是${nameOf(found, classes)}${sureness(found)}`
  return `${nameOf(label, classes)}的框没对齐${iou === null ? '' : `，重叠只有 ${ratio(iou)}`}`
}

/** 「按模型改」的按钮上直接写会怎么改。 */
export function applyText({ kind, found }: Difference, classes: readonly string[]): string {
  if (kind === 'missing') return '加上'
  if (kind === 'extra') return '删掉'
  return kind === 'class' ? `改成${nameOf(found, classes)}` : '用模型的框'
}

/** 鼠标停在那个按钮上时，说清楚改的是哪个框。 */
export function applyNote({ kind, label, found }: Difference, classes: readonly string[]): string {
  if (kind === 'missing') return `把模型找到的${nameOf(found, classes)}加进标注`
  if (kind === 'extra') return `把标注里的这个${nameOf(label, classes)}删掉`
  return kind === 'class' ? `只改类别，从${nameOf(label, classes)}改成${nameOf(found, classes)}，框不动` : `换成模型的框，类别还是${nameOf(label, classes)}`
}

/** 处理过的一处，写它是怎么处理的。 */
export function handledText({ kind, state, found }: Difference, classes: readonly string[]): string {
  if (state === 'kept') return '没改'
  if (kind === 'missing') return '已加上'
  if (kind === 'extra') return '已删掉'
  return kind === 'class' ? `已改成${nameOf(found, classes)}` : '已换成模型的框'
}

// -- 汇总 --------------------------------------------------------------------------------------

export function countOf(entry: CheckedClass, kind: DifferenceKind): number {
  return kind === 'class' ? entry.wrong : entry[kind]
}

export function totalOf(entry: CheckedClass): number {
  return KINDS.reduce((sum, kind) => sum + countOf(entry, kind), 0)
}

/** 差异多的类别在前。 */
export function classRows({ classes }: LabelCheck): CheckedClass[] {
  return classes.toSorted((a, b) => totalOf(b) - totalOf(a) || a.class_id - b.class_id)
}

/** 占多少：「13%」「1.5%」「不到 0.1%」。 */
export function shareText(part: number, whole: number): string {
  if (whole === 0 || part === 0) return '0%'
  const percent = part / whole * 100
  return percent < 0.1 ? '不到 0.1%' : `${percent < 10 ? Number(percent.toFixed(1)) : Math.round(percent)}%`
}

/** 对不上的里面，还有几张没处理。 */
export function leftText({ differing, open }: Pick<LabelCheck, 'differing' | 'open'>): string {
  if (differing === 0) return ''
  if (open === 0) return `${differing} 张都处理过了`
  return open === differing ? `${differing} 张都还没处理` : `还有 ${open} 张没处理，共 ${differing} 张`
}

// -- 看到哪儿了 --------------------------------------------------------------------------------

/** 质检页换走就没了，所以记在外面：从标注页回来，还是原来的筛选、那一页、那一张。 */
export interface CheckPlace {
  /** 是哪一次检查的结果。重新检查过，就从头看。 */
  readonly check: string | null
  readonly filter: CheckFilter
  /** 这一页从第几张开始。 */
  readonly offset: number
  /** 去标注页改的是哪一张，排在这一页的第几个；回来翻到它。zoomed：当时正放大看着，回来接着放大看。 */
  readonly focus: { readonly name: string; readonly seat: number; readonly zoomed: boolean } | null
}

export const NO_PLACE: CheckPlace = { check: null, filter: NO_CHECK_FILTER, offset: 0, focus: null }

/** 记着的是这一次检查的就接着看，不是就从头。 */
export function placeIn(place: CheckPlace, check: string): CheckPlace {
  return place.check === check ? place : { ...NO_PLACE, check }
}
