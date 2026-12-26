import { expect, it } from 'vitest'
import type { BatchRecord, ImageEntry, ImageStatus } from '../../entities/types'
import { withCounts } from './counts'

const record = (key: string): BatchRecord => ({ key, name: key, kind: 'images', created_at: '', video: null })
const image = (batch: string, name: string, status: ImageStatus): ImageEntry => ({ batch, name, status, has_boxes: false, class_ids: null })

it('每批的数量和封面从图片列表里来', () => {
  const images = [
    image('a', '1', 'done'), image('a', '2', 'done'), image('a', '3', 'suggested'),
    image('b', '1', 'skipped'), image('b', '2', 'pending'),
    image('刚建的，批次列表里还没有', '1', 'done'),
  ]
  expect(withCounts([record('a'), record('b'), record('空的')], images).map(({ cover, counts }) => [cover, counts])).toEqual([
    ['1', { total: 3, pending: 0, suggested: 1, done: 2, skipped: 0 }],
    ['1', { total: 2, pending: 1, suggested: 0, done: 0, skipped: 1 }],
    [null, { total: 0, pending: 0, suggested: 0, done: 0, skipped: 0 }],
  ])
})
