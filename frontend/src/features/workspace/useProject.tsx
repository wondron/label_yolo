import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { getProject, getSettings, listBatches, listClasses, listImages, listJobs } from '../../entities/api'
import { imageId, isActive, type Batch, type BatchRecord, type ImageEntry, type Job, type Project, type ServerSettings } from '../../entities/types'
import { ApiError, errorMessage, isAbort } from '../../shared/api'
import { useToast } from '../../shared/toast'
import { withCounts } from './counts'

interface ProjectState {
  project: Project
  settings: ServerSettings
  classes: readonly string[]
  batches: readonly Batch[]
  images: readonly ImageEntry[]
  /** 最近的在前。 */
  jobs: readonly Job[]
  /** 后端没有回应；会自己一直重试。 */
  offline: boolean
  setProject: (project: Project) => void
  setClasses: (names: string[]) => void
  /** 重新读图片、批次和类别。 */
  refresh: () => Promise<void>
  /** 人点了重新读取：连不连得上也马上看一眼，不等下一次轮询。 */
  reread: () => Promise<void>
  /** 换到别的页时用：有一会儿没读了才重新读，别人可能也在标。 */
  catchUp: () => void
  /** 刚交了一个任务：马上显示出来，不等下一次轮询。 */
  watch: (job: Job) => void
  /** 存好了一张图：就地更新，不用整个列表重读。 */
  patchImage: (id: string, change: Partial<ImageEntry>) => void
  dropImages: (ids: ReadonlySet<string>) => void
  /** 刚建了一批：马上就能选它。 */
  addBatch: (batch: BatchRecord) => void
  /** 这些图片挪到了 to 这一批。等列表重新读过才算完：顺序排好了，已经不在了的也去掉了。 */
  relocateImages: (ids: ReadonlySet<string>, to: string) => Promise<void>
  /** 图片列表要带上每张用到的类别；要一次就一直带着。 */
  needClassIds: () => void
}

const Context = createContext<ProjectState | null>(null)

export function useProject(): ProjectState {
  const state = useContext(Context)
  if (!state) throw new Error('要放在 ProjectProvider 里面用')
  return state
}

/** 训练、质检不动图片和标注：它们有进展时，不用重读图片列表。 */
const READING_ONLY: ReadonlySet<Job['kind']> = new Set(['train', 'label_check'])

const ACTIVE_POLL_MS = 1000
const IDLE_POLL_MS = 10_000
/** 图片列表最快隔多久重新读一次。 */
const REFRESH_MS = 3000

/** 第一次读就没读到。offline：是连不上，不是服务器说不行，会自己一直重试。 */
export interface OpenFailure { text: string; offline: boolean }

export function ProjectProvider({ projectId, fallback, children }: {
  projectId: string
  /** 还没读到，或者打不开时显示什么。 */
  fallback: (failed: OpenFailure | null, retry: () => void) => ReactNode
  children: ReactNode
}) {
  const toast = useToast()
  const [project, setProject] = useState<Project | null>(null)
  const [settings, setSettings] = useState<ServerSettings | null>(null)
  const [batches, setBatches] = useState<BatchRecord[]>([])
  const [images, setImages] = useState<ImageEntry[] | null>(null)
  const [jobs, setJobs] = useState<Job[]>([])
  const [offline, setOffline] = useState(false)
  const [failed, setFailed] = useState<OpenFailure | null>(null)
  const withClassIds = useRef(false)
  /** 就地改过的图片，和改的时刻：在那之前发出去的读取，带回来的是旧样子。 */
  const patched = useRef(new Map<string, { at: number; entry: ImageEntry }>())
  /** 在这个页面上改类别的时刻，用处一样。 */
  const classesChanged = useRef(0)

  /** 最近一次开始读的时刻，和页面上显示的是什么时刻开始读的。 */
  const lastRefresh = useRef(0)
  const applied = useRef(0)

  const refresh = useCallback(async () => {
    const started = performance.now()
    lastRefresh.current = started
    const [nextBatches, nextImages, nextClasses] = await Promise.all([
      listBatches(projectId), listImages(projectId, withClassIds.current), listClasses(projectId),
    ])
    if (started < applied.current) return // 后读的先到了，这份是旧的
    applied.current = started
    setBatches(nextBatches)
    setImages(nextImages.map(image => {
      const mine = patched.current.get(imageId(image))
      if (mine && mine.at > started) return mine.entry
      patched.current.delete(imageId(image))
      return image
    }))
    // 导入文件夹、别人都会加类别。没变就不动，免得用到它的地方白算一遍
    if (classesChanged.current < started) setProject(current => {
      const same = !current || current.classes.length === nextClasses.length && current.classes.every((name, id) => name === nextClasses[id])
      return same ? current : { ...current, classes: nextClasses }
    })
  }, [projectId])

  // 第一次读
  const [attempt, setAttempt] = useState(0)
  const retry = useCallback(() => setAttempt(value => value + 1), [])
  useEffect(() => {
    const controller = new AbortController()
    let timer = 0
    Promise.all([getProject(projectId, controller.signal), getSettings(controller.signal), refresh()]).then(([found, server]) => {
      if (controller.signal.aborted) return
      setProject(found)
      setSettings(server)
      setFailed(null)
    }).catch(failure => {
      if (isAbort(failure) || controller.signal.aborted) return
      const unreachable = !(failure instanceof ApiError) || failure.status === null || failure.status >= 500
      setFailed({ text: errorMessage(failure), offline: unreachable })
      if (unreachable) timer = window.setTimeout(retry, 3000)
    })
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [projectId, refresh, attempt, retry])

  // 看着后台任务
  const known = useRef<readonly Job[]>([])
  /** 页面上的任务是什么时刻的样子：在那之前发出去的读取，带回来的是旧的，会把刚交的任务抹掉。 */
  const jobsApplied = useRef(0)
  const wake = useRef(() => {})

  const receive = useCallback((next: Job[]) => {
    const before = new Map(known.current.map(job => [job.id, job]))
    let changed = false
    let ended = false
    for (const job of next) {
      const old = before.get(job.id)
      if (!old || old.done !== job.done) changed ||= job.done > 0 && !READING_ONLY.has(job.kind)
      if (!old || !isActive(old) || isActive(job)) continue
      ended = true
      if (job.status === 'finished') toast(`${job.title}完成：${job.result}`)
      else if (job.status === 'failed') toast(`${job.title}没做成（${job.subject}）：${job.error}`, 'error')
    }
    known.current = next
    setJobs(next)
    if (ended || (changed && next.some(isActive) && performance.now() - lastRefresh.current > REFRESH_MS)) {
      refresh().catch(() => {}) // 没读到的话下一次再读
    }
  }, [refresh, toast])

  useEffect(() => {
    let stopped = false
    let timer = 0
    known.current = []
    const poll = async () => {
      window.clearTimeout(timer)
      const started = performance.now()
      try {
        const next = await listJobs(projectId)
        if (stopped || started < jobsApplied.current) return
        jobsApplied.current = started
        // 第一次看到的不算「刚做完」：可能是昨天做完的
        if (known.current.length === 0) known.current = next
        receive(next)
        setOffline(false)
      } catch (failure) {
        if (!stopped) setOffline(failure instanceof ApiError && (failure.status === null || failure.status >= 500))
      }
      window.clearTimeout(timer)
      if (!stopped) timer = window.setTimeout(poll, known.current.some(isActive) ? ACTIVE_POLL_MS : IDLE_POLL_MS)
    }
    wake.current = () => { void poll() }
    void poll()
    return () => { stopped = true; window.clearTimeout(timer) }
  }, [projectId, receive])

  const reread = useCallback(async () => {
    wake.current()
    await refresh()
  }, [refresh])

  const catchUp = useCallback(() => {
    if (performance.now() - lastRefresh.current > REFRESH_MS) refresh().catch(() => {}) // 没读到就先用手上的
  }, [refresh])

  // 离开了一阵子再回到这个窗口
  useEffect(() => {
    const look = () => { if (document.visibilityState === 'visible') catchUp() }
    document.addEventListener('visibilitychange', look)
    return () => document.removeEventListener('visibilitychange', look)
  }, [catchUp])

  // 连不上时勤快点看，后端一开就接上
  useEffect(() => {
    if (!offline) return
    const timer = window.setInterval(() => wake.current(), 3000)
    return () => window.clearInterval(timer)
  }, [offline])

  const watch = useCallback((job: Job) => {
    jobsApplied.current = performance.now()
    known.current = [job, ...known.current.filter(other => other.id !== job.id)]
    setJobs([...known.current])
    wake.current()
  }, [])

  const patchImage = useCallback((id: string, change: Partial<ImageEntry>) => {
    setImages(current => current && current.map(image => {
      if (imageId(image) !== id) return image
      const entry = { ...image, ...change }
      patched.current.set(id, { at: performance.now(), entry })
      return entry
    }))
  }, [])

  const dropImages = useCallback((ids: ReadonlySet<string>) => {
    setImages(current => current && current.filter(image => !ids.has(imageId(image))))
    refresh().catch(() => {}) // 删之前发出去的读取会把它们带回来，再读一次盖掉
  }, [refresh])

  // 这两处改之前发出去的读取，带回来的是旧样子，不要了
  const addBatch = useCallback((batch: BatchRecord) => {
    applied.current = performance.now()
    setBatches(current => [...current, batch])
  }, [])

  const relocateImages = useCallback(async (ids: ReadonlySet<string>, to: string) => {
    applied.current = performance.now()
    setImages(current => current && current.map(image => ids.has(imageId(image)) ? { ...image, batch: to } : image))
    await refresh().catch(() => {}) // 没读到的话，先用就地改的
  }, [refresh])

  const needClassIds = useCallback(() => {
    if (withClassIds.current) return
    withClassIds.current = true
    refresh().catch(failure => toast(errorMessage(failure), 'error'))
  }, [refresh, toast])

  const setClasses = useCallback((names: string[]) => {
    classesChanged.current = performance.now()
    setProject(current => current && { ...current, classes: names })
  }, [])

  const counted = useMemo(() => withCounts(batches, images ?? []), [batches, images])
  const state = useMemo<ProjectState | null>(() => project && settings && images && {
    project, settings, classes: project.classes, batches: counted, images, jobs, offline,
    setProject, setClasses, refresh, reread, catchUp, watch, patchImage, dropImages, addBatch, relocateImages, needClassIds,
  }, [project, settings, counted, images, jobs, offline, setClasses, refresh, reread, catchUp, watch, patchImage, dropImages, addBatch, relocateImages, needClassIds])

  return state ? <Context.Provider value={state}>{children}</Context.Provider> : <>{fallback(failed, retry)}</>
}
