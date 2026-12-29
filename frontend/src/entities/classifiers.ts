import { className } from './classes'
import type { BatchBoxes, BoxCount, CheckResult, Classifier, Job, Training } from './types'

/** 最小边能填多大，和后端 core/constants.py 里的一样。 */
export const MIN_SIDE = { min: 8, max: 1024 } as const

/** 一个分类器在页面上叫什么。 */
export function titleOf({ base_class, picked_class }: Classifier, classes: readonly string[]): string {
  return `从「${className(classes, base_class)}」里挑「${className(classes, picked_class)}」`
}

/** 两个类别都还在。不在的只能删掉。 */
export function isIntact({ base_class, picked_class }: Classifier, classes: readonly string[]): boolean {
  return Math.max(base_class, picked_class) < classes.length
}

/** 每个用掉的类别在哪个分类器里：一个类别只能放进一个分类器。 */
export function takenClasses(classifiers: readonly Classifier[]): Map<number, Classifier> {
  return new Map(classifiers.flatMap(entry => [[entry.base_class, entry], [entry.picked_class, entry]] as const))
}

/** 这个分类器最近一次的训练。删掉又重新建的，名字和原来一样：建它之前的不算。 */
export function latestTraining(jobs: readonly Job[], { name, created_at }: Classifier): Job | undefined {
  return jobs.find(job => job.kind === 'train' && job.target === name && Date.parse(job.created_at) >= Date.parse(created_at))
}

// -- 检验结果 ----------------------------------------------------------------------------------

/** total 个里的 count 个。一个也没有时比例是 null：不能拿 0 去除。 */
export interface Share { count: number; total: number; ratio: number | null }

const share = (count: number, total: number): Share => ({ count, total, ratio: total > 0 ? count / total : null })

/** found：「挑出来的类别」里找出来了多少；mistaken：「原来的类别」里被错挑了多少。 */
export function checkShares({ val_boxes }: Training, { base_right, picked_right }: CheckResult): { found: Share; mistaken: Share } {
  return { found: share(picked_right, val_boxes.picked), mistaken: share(val_boxes.base - base_right, val_boxes.base) }
}

/** 检验结果有哪几行。现在的阈值不在表里（自己填的），就按大小插进去一行：不能看不到正在用的是哪个。 */
export function checkRows({ table, current }: Training): CheckResult[] {
  if (table.some(row => row.threshold === current.threshold)) return table
  return [...table, current].sort((a, b) => a.threshold - b.threshold)
}

export interface ClassifierChange { enabled?: boolean; threshold?: number }

/** 改了开关、阈值以后是什么样，不等后端。阈值不在表里的，检验结果只有后端算得出，先留着原来的。 */
export function withChange(classifier: Classifier, change: ClassifierChange): Classifier {
  const { training } = classifier
  const row = training?.table.find(entry => entry.threshold === change.threshold)
  return { ...classifier, ...change, training: training && row ? { ...training, current: row } : training }
}

/** 填的阈值，存下来是多少（最多 4 位小数）；不对的是 null。 */
export function parseThreshold(text: string): number | null {
  const value = text.trim() === '' ? NaN : Math.round(Number(text) * 10_000) / 10_000
  return value > 0 && value < 1 ? value : null
}

// -- 训练 --------------------------------------------------------------------------------------

/** 填的最小边；不是范围里的整数就是 null。 */
export function parseMinSide(text: string): number | null {
  const value = text.trim() === '' ? NaN : Number(text)
  return Number.isInteger(value) && value >= MIN_SIDE.min && value <= MIN_SIDE.max ? value : null
}

/** 这几批里两个类别一共各有多少框。 */
export function sumBoxes(batches: readonly BatchBoxes[]): { base: BoxCount; picked: BoxCount } {
  const add = (kind: 'base' | 'picked') => ({
    total: batches.reduce((sum, batch) => sum + batch[kind].total, 0),
    large: batches.reduce((sum, batch) => sum + batch[kind].large, 0),
  })
  return { base: add('base'), picked: add('picked') }
}

// -- 自动标注、导出 ------------------------------------------------------------------------------

/** 自动标注时会起作用的：开着、能用，而且检测模型会标出它两个类别里的至少一个。covered：检测模型会标出哪些类别。 */
export function workingClassifiers(classifiers: readonly Classifier[], covered: ReadonlySet<number>): Classifier[] {
  return classifiers.filter(entry => entry.enabled && entry.problem === null && (covered.has(entry.base_class) || covered.has(entry.picked_class)))
}

/** 自动标注标不出来的类别。会起作用的分类器，两个类别的框它都会重新定，所以两个都标得出来。 */
export function unlabelledClasses(classes: readonly string[], covered: ReadonlySet<number>, working: readonly Classifier[]): string[] {
  const reached = takenClasses(working)
  return classes.filter((_, id) => !covered.has(id) && !reached.has(id))
}

/** 导出时把哪个类别并进哪个类别。separate：哪几个分类器的两个类别不要并。 */
export function mergedClasses(classifiers: readonly Classifier[], classes: readonly string[], separate: ReadonlySet<string>): Record<number, number> {
  return Object.fromEntries(classifiers.filter(entry => isIntact(entry, classes) && !separate.has(entry.name))
    .map(entry => [entry.picked_class, entry.base_class]))
}
