import { useCallback, useEffect, useRef, useState } from 'react'
import { getLabelCheck } from '../../entities/api'
import { isActive, type LabelCheck } from '../../entities/types'
import { errorMessage, isAbort } from '../../shared/api'
import { useProject } from '../workspace/useProject'

/** 正在检查时，隔这么久看一次又比出了什么。 */
const LIVE_MS = 3000

/** 最近一次检查。正在检查时自己会一直跟上，不管是谁开始的。 */
export function useLabelCheck() {
  const { project, jobs } = useProject()
  /** undefined 是还没读到，null 是没检查过。 */
  const [check, setCheck] = useState<LabelCheck | null | undefined>(undefined)
  const [failed, setFailed] = useState<string | null>(null)
  const [turn, setTurn] = useState(0)
  /** 最近一次就地改的时刻：在那之前发出去的读取，带回来的是旧样子。 */
  const changed = useRef(0)

  const job = jobs.find(entry => entry.kind === 'label_check')
  const running = job && isActive(job) ? job : null
  const live = running !== null
  /** 结果什么时候该重读：隔几秒、比出了第一张、停下了。 */
  const version = [turn, job?.id, job?.status, (running?.done ?? 0) > 0].join(' ')

  const reload = useCallback(() => setTurn(value => value + 1), [])
  useEffect(() => {
    if (!live) return
    const timer = window.setInterval(reload, LIVE_MS)
    return () => window.clearInterval(timer)
  }, [live, reload])

  useEffect(() => {
    const controller = new AbortController()
    void (async () => {
      try {
        for (;;) {
          const started = performance.now()
          const found = await getLabelCheck(project.id, controller.signal)
          if (changed.current > started) continue
          setCheck(found)
          break
        }
        setFailed(null)
      } catch (failure) {
        if (!isAbort(failure)) setFailed(errorMessage(failure))
      }
    })()
    return () => controller.abort()
  }, [project.id, version])

  /** 刚处理了一处：汇总就地换上，不用重读。 */
  const put = useCallback((next: LabelCheck) => {
    changed.current = performance.now()
    setCheck(next)
  }, [])

  return { check, job, running, version, failed, reload, put }
}
