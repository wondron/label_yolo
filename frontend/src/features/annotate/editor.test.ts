import { describe, expect, it } from 'vitest'
import {
  addBoxes, confirmSuggestion, editorBox, record, redo, replaceWithDetection, startHistory, toggleSkipped, undo, withBoxes, type Snapshot,
} from './editor'

const box = { class_id: 0, x1: 0.1, y1: 0.1, x2: 0.5, y2: 0.5 }
const suggested: Snapshot = { status: 'suggested', boxes: [editorBox({ ...box, confidence: 0.8 })] }

describe('一张图的状态', () => {
  it('有框是标好了，删光了是没标', () => {
    expect(withBoxes([editorBox(box)]).status).toBe('done')
    expect(withBoxes([]).status).toBe('pending')
  })

  it('确认模型标的；没有要确认的什么也不变', () => {
    expect(confirmSuggestion(suggested).status).toBe('done')
    const done = withBoxes([editorBox(box)])
    expect(confirmSuggestion(done)).toBe(done)
  })

  it('跳过再取消：人画的框还在，模型标的不会因此变成确认过的', () => {
    const done = withBoxes([editorBox(box)])
    expect(toggleSkipped(toggleSkipped(done))).toEqual(done)
    expect(toggleSkipped(toggleSkipped(suggested))).toEqual({ status: 'pending', boxes: [] })
  })

  it('模型找到的换掉现有的；什么也没找到就变回没标', () => {
    expect(replaceWithDetection(withBoxes([editorBox(box)]), [box]).status).toBe('suggested')
    expect(replaceWithDetection(suggested, [])).toEqual({ status: 'pending', boxes: [] })
    const pending = withBoxes([])
    expect(replaceWithDetection(pending, [])).toBe(pending)
  })

  it('复制上一张的框，已经有的不重复加', () => {
    const start = withBoxes([editorBox(box)])
    expect(addBoxes(start, [box])).toBe(start)
    expect(addBoxes(start, [box, { ...box, class_id: 1 }]).boxes).toHaveLength(2)
  })
})

describe('撤销', () => {
  it('能退、能进，退了以后再改就不能进了', () => {
    const [a, b, c] = [withBoxes([]), withBoxes([editorBox(box)]), withBoxes([editorBox({ ...box, class_id: 2 })])]
    let history = record(startHistory(a), b)
    history = undo(history)
    expect(history.present).toBe(a)
    expect(redo(history).present).toBe(b)
    history = record(history, c)
    expect(redo(history)).toBe(history)
    expect(undo(undo(history)).present).toBe(a)
  })
})
