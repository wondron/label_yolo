import { describe, expect, it } from 'vitest'
import type { ImageEntry } from '../../entities/types'
import { NO_FILTER, countByStatus, filterImages, nextAfterDelete } from './filter'

const image = (batch: string, name: string, status: ImageEntry['status'], class_ids: number[] = []): ImageEntry =>
  ({ batch, name, status, has_boxes: class_ids.length > 0, class_ids })
const images = [
  image('a', '门口_001', 'done', [0, 1]), image('a', '门口_002', 'pending'),
  image('b', 'IMG_7_abc', 'suggested', [1]), image('b', 'IMG_8_abc', 'skipped'),
]
const names = (found: ImageEntry[]) => found.map(entry => entry.name)

describe('筛选', () => {
  it('状态、批次、类别、名字一起算', () => {
    expect(names(filterImages(images, { ...NO_FILTER, status: 'pending' }, null))).toEqual(['门口_002'])
    expect(names(filterImages(images, { ...NO_FILTER, batch: 'b' }, null))).toEqual(['IMG_7_abc', 'IMG_8_abc'])
    expect(names(filterImages(images, { ...NO_FILTER, classIds: [1] }, null))).toEqual(['门口_001', 'IMG_7_abc'])
    expect(names(filterImages(images, { ...NO_FILTER, classIds: [1], batch: 'a' }, null))).toEqual(['门口_001'])
  })

  it('粘贴文件名、整条路径都找得到', () => {
    for (const text of ['img_7', 'IMG_7_abc.jpg', 'D:\\数据\\images\\b\\IMG_7_abc.png', '/data/labels/b/IMG_7_abc.txt', 'img abc 7']) {
      expect(names(filterImages(images, { ...NO_FILTER, text }, null)), text).toEqual(['IMG_7_abc'])
    }
  })

  it('正在看的那张标完了也不从眼前消失', () => {
    expect(names(filterImages(images, { ...NO_FILTER, status: 'pending' }, 'a/门口_001'))).toEqual(['门口_001', '门口_002'])
  })

  it('每种状态的张数不受正在选的状态影响', () => {
    expect(countByStatus(images, { ...NO_FILTER, status: 'done', batch: 'b' })).toEqual({ all: 2, pending: 0, suggested: 1, done: 0, skipped: 1 })
  })
})

describe('删掉正在看的那张以后', () => {
  const order = ['1', '2', '3', '4']
  it('去后面第一张还在的，没有就去前面的', () => {
    expect(nextAfterDelete(order, new Set(['2', '3']), '2')).toBe('4')
    expect(nextAfterDelete(order, new Set(['3', '4']), '4')).toBe('2')
    expect(nextAfterDelete(order, new Set(order), '1')).toBeNull()
  })
})
