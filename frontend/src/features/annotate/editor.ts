import type { Box, ImageStatus } from '../../entities/types'

/** 画布上的框。id 只在页面里用，标注文件里没有。 */
export interface EditorBox extends Box { readonly id: string }

/** 一张图的标注在某一刻的样子。 */
export interface Snapshot {
  readonly status: ImageStatus
  readonly boxes: readonly EditorBox[]
}

let lastId = 0
export function editorBox(box: Box): EditorBox {
  return { ...box, id: `box-${++lastId}` }
}

/** 人改过框以后：有框就是标好了，一个也没有就是还没标。 */
export function withBoxes(boxes: readonly EditorBox[]): Snapshot {
  return { status: boxes.length > 0 ? 'done' : 'pending', boxes }
}

/** 模型标的都对，照单全收；没有要确认的就原样返回。 */
export function confirmSuggestion(current: Snapshot): Snapshot {
  return current.status === 'suggested' ? withBoxes(current.boxes) : current
}

/** 跳过，或者取消跳过。人画的框留着；模型标的不留，不然取消跳过就等于确认了它们。 */
export function toggleSkipped({ status, boxes }: Snapshot): Snapshot {
  if (status === 'skipped') return withBoxes(boxes)
  return { status: 'skipped', boxes: status === 'suggested' ? [] : boxes }
}

/** 换成模型找到的框，等人确认；什么也没找到就变回没标过。没有变化时原样返回。 */
export function replaceWithDetection(current: Snapshot, boxes: readonly Box[]): Snapshot {
  if (boxes.length > 0) return { status: 'suggested', boxes: boxes.map(editorBox) }
  return current.status === 'pending' ? current : withBoxes([])
}

/** 加上另一张图的框，已经有的不重复加；没有新的就原样返回。 */
export function addBoxes(current: Snapshot, boxes: readonly Box[]): Snapshot {
  const same = (a: Box, b: Box) =>
    a.class_id === b.class_id && a.x1 === b.x1 && a.y1 === b.y1 && a.x2 === b.x2 && a.y2 === b.y2
  const added = boxes.filter(box => !current.boxes.some(existing => same(existing, box)))
  return added.length > 0 ? withBoxes([...current.boxes, ...added.map(editorBox)]) : current
}

// -- 撤销、重做 --------------------------------------------------------------------------------

export interface History {
  readonly past: readonly Snapshot[]
  readonly present: Snapshot
  readonly future: readonly Snapshot[]
}

const MAX_UNDO = 100

export function startHistory(present: Snapshot): History {
  return { past: [], present, future: [] }
}

export function record(history: History, next: Snapshot): History {
  if (next === history.present) return history
  return { past: [...history.past, history.present].slice(-MAX_UNDO), present: next, future: [] }
}

export function undo(history: History): History {
  const previous = history.past.at(-1)
  if (!previous) return history
  return { past: history.past.slice(0, -1), present: previous, future: [history.present, ...history.future] }
}

export function redo(history: History): History {
  const [next, ...future] = history.future
  if (!next) return history
  return { past: [...history.past, history.present], present: next, future }
}
