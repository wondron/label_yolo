import type { Batch, BatchRecord, ImageEntry } from '../../entities/types'

/** 每批有多少张、标到哪一步、封面是哪张，都从图片列表里来：刚存好一张图，只要改列表里的那一张，各处的数字就都对。 */
export function withCounts(records: readonly BatchRecord[], images: readonly ImageEntry[]): Batch[] {
  const batches = records.map((record): Batch => (
    { ...record, cover: null, counts: { total: 0, pending: 0, suggested: 0, done: 0, skipped: 0 } }))
  const byKey = new Map(batches.map(batch => [batch.key, batch]))
  for (const { batch: key, name, status } of images) {
    const batch = byKey.get(key)
    if (!batch) continue // 刚建的，批次还没读到
    batch.cover ??= name
    batch.counts.total++
    batch.counts[status]++
  }
  return batches
}
