import { useCallback, useEffect, useRef, useState } from 'react'
import { listClassifiers } from '../../entities/api'
import type { Classifier, ClassifierList } from '../../entities/types'
import { errorMessage, isAbort } from '../../shared/api'
import { useProject } from './useProject'

/** 这个项目的分类器。有训练做完了、类别多了少了，自己会重新读。 */
export function useClassifiers() {
  const { project, classes, jobs } = useProject()
  /** 还没读到是 null。 */
  const [list, setList] = useState<ClassifierList | null>(null)
  const [failed, setFailed] = useState<string | null>(null)
  const trained = jobs.find(job => job.kind === 'train' && job.status === 'finished')?.id
  /** 最近一次就地改的时刻：在那之前发出去的读取，带回来的是旧样子。 */
  const changed = useRef(0)

  const reload = useCallback(async (signal?: AbortSignal) => {
    try {
      for (;;) {
        const started = performance.now()
        const found = await listClassifiers(project.id, signal)
        if (changed.current > started) continue
        setList(found)
        break
      }
      setFailed(null)
    } catch (failure) {
      if (!isAbort(failure)) setFailed(errorMessage(failure))
    }
  }, [project.id])

  useEffect(() => {
    const controller = new AbortController()
    void reload(controller.signal)
    return () => controller.abort()
  }, [reload, trained, classes.length])

  /** 新建了一个、改了一个：就地换上，不用全部重读。 */
  const put = useCallback((next: Classifier) => {
    changed.current = performance.now()
    setList(current => current && {
      ...current,
      classifiers: current.classifiers.some(entry => entry.name === next.name)
        ? current.classifiers.map(entry => entry.name === next.name ? next : entry) : [...current.classifiers, next],
    })
  }, [])

  return { classifiers: list?.classifiers ?? null, trainingProblem: list?.training_problem ?? null, failed, reload, put }
}
