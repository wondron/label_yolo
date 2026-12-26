import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../../shared/api'
import { editorBox, withBoxes, type Snapshot } from './editor'
import { AnnotationSaver, type SaveState } from './saver'

const snapshot = (classId: number): Snapshot => withBoxes([editorBox({ class_id: classId, x1: 0, y1: 0, x2: 1, y2: 1 })])
const start = withBoxes([])

function setup(save: (version: string, value: Snapshot) => Promise<string>) {
  const states: SaveState['kind'][] = []
  const onSaved = vi.fn()
  const saver = new AnnotationSaver({ version: 'v0', saved: start, save, onState: state => states.push(state.kind), onSaved })
  return { saver, states, onSaved }
}

describe('自动保存', () => {
  beforeEach(() => { vi.useFakeTimers() })
  afterEach(() => { vi.useRealTimers() })

  it('连着改几下只存最后的样子', async () => {
    const save = vi.fn(async () => 'v1')
    const { saver, states } = setup(save)
    const last = snapshot(2)
    saver.update(snapshot(1))
    await vi.advanceTimersByTimeAsync(300)
    saver.update(last)
    await vi.advanceTimersByTimeAsync(500)
    expect(save.mock.calls).toEqual([['v0', last]])
    expect(states.at(-1)).toBe('saved')
  })

  it('正在写的时候又改了：接着再写，用上一次返回的版本，两次不重叠', async () => {
    let finish = (_: string) => {}
    const save = vi.fn((_version: string, _value: Snapshot) => new Promise<string>(resolve => { finish = resolve }))
    const { saver, onSaved } = setup(save)
    const [a, b] = [snapshot(1), snapshot(2)]
    saver.update(a)
    const done = saver.flush()
    saver.update(b)
    expect(save).toHaveBeenCalledTimes(1)
    finish('v1')
    await vi.advanceTimersByTimeAsync(0)
    expect(save.mock.calls[1]).toEqual(['v1', b])
    finish('v2')
    expect(await done).toBe(true)
    expect(onSaved.mock.calls).toEqual([[a, start], [b, a]])
  })

  it('没存上时改动还在，可以再试；别处改过的说明是冲突', async () => {
    const save = vi.fn().mockRejectedValueOnce(new ApiError('断网了')).mockResolvedValueOnce('v1')
    const { saver, states } = setup(save)
    saver.update(snapshot(1))
    expect(await saver.flush()).toBe(false)
    expect(states.at(-1)).toBe('failed')
    expect(await saver.flush()).toBe(true)

    const conflicts: SaveState[] = []
    const other = new AnnotationSaver({
      version: 'v0', saved: start, onSaved: () => {}, onState: state => conflicts.push(state),
      save: async () => { throw new ApiError('改过了', 409, 'ANNOTATION_CONFLICT') },
    })
    other.update(snapshot(1))
    await other.flush()
    expect(conflicts.at(-1)).toMatchObject({ kind: 'failed', conflict: true })
  })

  it('断网时隔几秒自己再试，直到存上，期间一直说没存上', async () => {
    const save = vi.fn().mockRejectedValueOnce(new ApiError('断网了')).mockRejectedValueOnce(new ApiError('登录过期', 401)).mockResolvedValue('v1')
    const { saver, states, onSaved } = setup(save)
    saver.update(snapshot(1))
    await vi.advanceTimersByTimeAsync(500)
    const last = snapshot(2)
    saver.update(last) // 断着也能接着改
    await vi.advanceTimersByTimeAsync(10_000)
    expect(states).toEqual(['unsaved', 'saving', 'failed', 'failed', 'saved'])
    expect(onSaved.mock.calls).toEqual([[last, start]])
    await vi.advanceTimersByTimeAsync(60_000)
    expect(save).toHaveBeenCalledTimes(3) // 存上以后不再试
  })

  it('冲突和存不了的不自己试', async () => {
    for (const error of [new ApiError('改过了', 409, 'ANNOTATION_CONFLICT'), new ApiError('图片没了', 404)]) {
      const save = vi.fn().mockRejectedValue(error)
      setup(save).saver.update(snapshot(1))
      await vi.advanceTimersByTimeAsync(60_000)
      expect(save).toHaveBeenCalledTimes(1)
    }
  })

  it('撤销回文件里的样子就不用存', async () => {
    const save = vi.fn(async () => 'v1')
    const { saver, states } = setup(save)
    saver.update(snapshot(1))
    saver.update(start)
    await vi.advanceTimersByTimeAsync(1000)
    expect(save).not.toHaveBeenCalled()
    expect(states.at(-1)).toBe('saved')
  })

  it('图片要删了：没存的不再写', async () => {
    const save = vi.fn(async () => 'v1')
    const { saver } = setup(save)
    saver.update(snapshot(1))
    await saver.abandon()
    saver.update(snapshot(2))
    await vi.advanceTimersByTimeAsync(1000)
    expect(save).not.toHaveBeenCalled()
  })
})
