import { useCallback, useEffect, useRef, useState } from 'react'
import { getAnnotation, saveAnnotation } from '../../entities/api'
import { imageId, imageRef, type ImageRef } from '../../entities/types'
import { errorMessage, isAbort } from '../../shared/api'
import { editorBox, record, redo, startHistory, undo, type History, type Snapshot } from './editor'
import { following } from './move'
import { AnnotationSaver, type SaveState } from './saver'

interface Session {
  /** 哪个项目的哪张图。只看图片名，不看在哪一批：挪到别的批次去，还是同一张。 */
  key: string
  /** 现在在哪儿，挪了就跟着改。 */
  ref: ImageRef
  history: History
  saver: AnnotationSaver
}

/**
 * 正在标的这张图：从标注文件读进来，改动能撤销，改完一会儿自动存。换到别的图之前要先 flush() 等它存完。
 *
 * id：「批次/图片名」。只有批次变了是这张图被挪走了，可能是别的窗口挪的：接着标，没存的改动存到它现在的地方。
 */
export function useSession(
  projectId: string, id: string | null, onSaved: (id: string, snapshot: Snapshot, before: Snapshot) => void,
) {
  const [session, setSession] = useState<Session | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [saveState, setSaveState] = useState<SaveState>({ kind: 'saved' })
  const [attempt, setAttempt] = useState(0)
  const current = useRef<Session | null>(null)
  const saved = useRef(onSaved)
  useEffect(() => { saved.current = onSaved })
  const key = id === null ? null : `${projectId}/${imageRef(id).name}`

  const commit = useCallback((next: Session | null) => { current.current = next; setSession(next) }, [])

  useEffect(() => {
    const now = current.current
    if (id !== null && now?.key === key) {
      now.ref.batch = imageRef(id).batch
      void now.saver.flush()
      return
    }
    commit(null)
    setLoadError(null)
    setSaveState({ kind: 'saved' })
    if (id === null || key === null) return
    const ref = imageRef(id)
    const controller = new AbortController()
    getAnnotation(projectId, ref, controller.signal).then(annotation => {
      if (controller.signal.aborted) return
      const snapshot: Snapshot = { status: annotation.status, boxes: annotation.boxes.map(editorBox) }
      const saver: AnnotationSaver = new AnnotationSaver({
        version: annotation.version,
        saved: snapshot,
        save: async (version, value) => (await following(ref, () => saveAnnotation(projectId, ref, version, value.status, value.boxes))).version,
        onState: state => { if (current.current?.saver === saver) setSaveState(state) },
        onSaved: (value, before) => saved.current(imageId(ref), value, before),
      })
      commit({ key, ref, history: startHistory(snapshot), saver })
    }).catch(error => { if (!isAbort(error)) setLoadError(errorMessage(error)) })
    return () => controller.abort()
  }, [projectId, id, key, attempt, commit])

  // 改完马上关页面，最后一下还没来得及存
  const unsaved = saveState.kind !== 'saved'
  useEffect(() => {
    if (!unsaved) return
    const warn = (event: BeforeUnloadEvent) => event.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [unsaved])

  const change = useCallback((next: (history: History) => History) => {
    const now = current.current
    if (!now) return
    const history = next(now.history)
    if (history === now.history) return
    commit({ ...now, history })
    now.saver.update(history.present)
  }, [commit])

  // 刚换图的那一次渲染里，留着的还是上一张的，不能当成这一张的
  const own = session !== null && session.key === key ? session : null
  return {
    /** 还在读，或者标注文件读不了时是 null。 */
    snapshot: own?.history.present ?? null,
    canUndo: own !== null && own.history.past.length > 0,
    canRedo: own !== null && own.history.future.length > 0,
    loadError,
    saveState,
    apply: useCallback((snapshot: Snapshot) => change(history => record(history, snapshot)), [change]),
    /** 按现在的样子改，给晚一点才到的结果用；还没读到时返回 false。 */
    update: useCallback((next: (snapshot: Snapshot) => Snapshot) => {
      if (!current.current) return false
      change(history => record(history, next(history.present)))
      return true
    }, [change]),
    undo: useCallback(() => change(undo), [change]),
    redo: useCallback(() => change(redo), [change]),
    /** 全都存好了返回 true。 */
    flush: useCallback(async () => await current.current?.saver.flush() ?? true, []),
    /** 这张图要删了：不再存。等正在写的那次结束才返回。 */
    abandon: useCallback(async () => { await current.current?.saver.abandon() }, []),
    /** 没存的不要了，重新读标注文件。 */
    reload: useCallback(() => {
      current.current?.saver.discard()
      commit(null)
      setAttempt(value => value + 1)
    }, [commit]),
  }
}
