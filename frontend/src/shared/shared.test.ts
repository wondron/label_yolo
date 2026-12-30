import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { classColor, parseClassLines } from '../entities/classes'
import { formatBytes, formatDuration, formatTime, percent } from './format'
import { isChoosingWord } from './keyboard'
import { formatRoute, parseRoute } from './route'
import { CountsText } from './ui'

describe('页面的地址', () => {
  it('来回转换不变，图片名里可以有中文', () => {
    const route = { projectId: 'ab12cd34', tab: 'annotate' as const, image: '门口_01_3f2a/门口_01_3f2a_000120' }
    expect(parseRoute(formatRoute(route))).toEqual(route)
  })
  it('不认识的回到首页或者标注页', () => {
    expect(parseRoute('')).toEqual({ projectId: null, tab: 'annotate', image: null })
    expect(parseRoute('#/p/ab12cd34/没有').tab).toBe('annotate')
  })
})

describe('标签文件', () => {
  it('一行一个，Windows 的换行、BOM、空行、重复的都能处理', () => {
    expect(parseClassLines('\uFEFFhuman\r\nhead\r\n\r\n  Head \r\n')).toEqual(['human', 'head'])
  })
  it('颜色用完了从头再来', () => {
    expect(classColor(20)).toBe(classColor(0))
  })
})

describe('给人看的数字', () => {
  it('时长、大小、百分比', () => {
    expect([formatDuration(75.4), formatDuration(3725)]).toEqual(['1:15', '1:02:05'])
    expect([formatBytes(10), formatBytes(5 * 1024 ** 2), formatBytes(3 * 1024 ** 3)]).toEqual(['1 KB', '5.0 MB', '3.00 GB'])
    expect([percent(999, 1000), percent(0, 0)]).toEqual([99, 0]) // 没做完就不能说 100%
  })
  it('卡片上的百分比和「已标 x / y」是同一个比例，跳过的不算', () => {
    const counts = { total: 60, pending: 0, suggested: 0, done: 59, skipped: 1 }
    expect(renderToStaticMarkup(createElement(CountsText, { counts }))).toMatch(/已标 <b>59<\/b> \/ 60.*98%/)
  })
  it('不是今年的带上年份', () => {
    const now = new Date(2026, 11, 26)
    expect(formatTime(new Date(2026, 11, 26, 9, 5).toISOString(), now)).toBe('12-26 09:05')
    expect(formatTime(new Date(2025, 0, 2, 3, 4).toISOString(), now)).toBe('2025-01-02 03:04')
  })
})

describe('输入法', () => {
  const press = (isComposing: boolean, keyCode: number) => isChoosingWord({ nativeEvent: { isComposing }, keyCode } as Parameters<typeof isChoosingWord>[0])
  it('选字的那一下回车不算按给页面的，Safari 里也一样', () => {
    expect([press(true, 229), press(false, 229), press(false, 13)]).toEqual([true, true, false])
  })
})
