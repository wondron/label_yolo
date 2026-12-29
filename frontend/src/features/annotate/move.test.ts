import { expect, it, vi } from 'vitest'
import type { ImageEntry } from '../../entities/types'
import { countIn, following, movedText } from './move'

it('挪完说清楚挪了几张、有没有没挪成的', () => {
  expect(movedText('朝向', { moved: 1200, there: 0, gone: 0 })).toBe('挪了 1,200 张到「朝向」')
  expect(movedText('朝向', { moved: 12, there: 3, gone: 2 })).toBe('挪了 12 张到「朝向」；3 张本来就在那里；2 张没挪成，已经不在原来的批次里了')
  expect(movedText('朝向', { moved: 0, there: 3, gone: 0 })).toBe('3 张本来就在「朝向」里')
  expect(movedText('朝向', { moved: 0, there: 0, gone: 2 })).toBe('2 张没挪成，已经不在原来的批次里了')
})

it('数有几张已经在那一批：选的时候在别的批次的也认得出', () => {
  const images = [['甲', 'a'], ['乙', 'b'], ['乙', 'c'], ['乙', 'd']].map(([batch, name]): ImageEntry => ({ batch, name, status: 'done', has_boxes: true, class_ids: null }))
  expect(countIn('乙', ['甲/a', '甲/b', '乙/c', '甲/没有了'], images)).toBe(2)
  expect(countIn('丙', ['甲/a'], images)).toBe(0)
})

it('存到一半图片被挪走了，就到新的地方再存；不是因为挪走的，照样报错', async () => {
  const ref = { batch: '甲', name: 'a' }
  const act = vi.fn(async () => {
    const { batch } = ref
    ref.batch = '乙' // 等回话的时候，知道了它在别处
    if (batch === '甲') throw new Error('没有这张图片')
    return batch
  })
  expect(await following(ref, act)).toBe('乙')
  expect(act).toHaveBeenCalledTimes(2)

  const broken = vi.fn(async () => { throw new Error('连不上') })
  await expect(following(ref, broken)).rejects.toThrow('连不上')
  expect(broken).toHaveBeenCalledTimes(1)
})
