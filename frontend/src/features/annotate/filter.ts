import { imageId, type ImageEntry, type ImageStatus } from '../../entities/types'

export type StatusFilter = 'all' | ImageStatus

export interface Filter {
  status: StatusFilter
  /** 只看哪一批；null 是全部。 */
  batch: string | null
  /** 有其中任何一类的框就算；空的是不限。 */
  classIds: readonly number[]
  /** 图片名里要有的字，空格隔开的几段都要有。 */
  text: string
}

export const NO_FILTER: Filter = { status: 'all', batch: null, classIds: [], text: '' }

export const STATUSES: readonly { value: StatusFilter; label: string }[] = [
  { value: 'all', label: '全部' },
  { value: 'pending', label: '未标' },
  { value: 'suggested', label: '待确认' },
  { value: 'done', label: '已标' },
  { value: 'skipped', label: '跳过' },
]

/** 除了状态以外的条件。粘贴进来的可以是文件名、整条路径，带不带扩展名都行。 */
function meets(image: ImageEntry, { batch, classIds, text }: Filter): boolean {
  if (batch !== null && image.batch !== batch) return false
  if (classIds.length > 0 && !image.class_ids?.some(id => classIds.includes(id))) return false
  if (!text.trim()) return true
  const name = imageId(image).toLowerCase()
  const wanted = text.toLowerCase().replaceAll('\\', '/').split(/\s+/).filter(Boolean)
  return wanted.every(part => name.includes(part.split('/').at(-1)!.replace(/\.(jpe?g|png|bmp|webp|txt)$/, '')))
}

/**
 * 符合条件的图片，顺序不变。keep：正在看的那张，不符合也留着：在「未标」里标完一张，它不该从眼前消失，
 * 下一张才知道从哪儿接着走。
 */
export function filterImages(images: readonly ImageEntry[], filter: Filter, keep: string | null): ImageEntry[] {
  return images.filter(image =>
    ((filter.status === 'all' || image.status === filter.status) && meets(image, filter)) || imageId(image) === keep)
}

/** 每种状态有多少张，别的条件都算上。 */
export function countByStatus(images: readonly ImageEntry[], filter: Filter): Record<StatusFilter, number> {
  const counts: Record<StatusFilter, number> = { all: 0, pending: 0, suggested: 0, done: 0, skipped: 0 }
  for (const image of images) {
    if (!meets(image, filter)) continue
    counts.all++
    counts[image.status]++
  }
  return counts
}

export function isNarrowed(filter: Filter): boolean {
  return filter.status !== 'all' || filter.batch !== null || filter.classIds.length > 0 || filter.text.trim() !== ''
}

/** 正在看的那张被删掉、挪走以后去哪张：后面第一张还在的，没有就前面最近的。 */
export function nextAfterDelete(order: readonly string[], gone: ReadonlySet<string>, current: string): string | null {
  const at = order.indexOf(current)
  return order.slice(at + 1).find(id => !gone.has(id)) ?? order.slice(0, Math.max(at, 0)).findLast(id => !gone.has(id)) ?? null
}
