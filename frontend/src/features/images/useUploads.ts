import { useCallback, useEffect, useRef, useState } from 'react'
import { createBatch, deleteBatch, uploadImage, uploadVideo } from '../../entities/api'
import { ApiError, errorMessage, isAbort } from '../../shared/api'
import { useToast } from '../../shared/toast'
import { useProject } from '../workspace/useProject'
import type { Collected } from './collect'

export interface UploadGroup {
  id: number
  kind: 'images' | 'video'
  name: string
  total: number
  /** 处理完几个：传好的、重复的、没传成的都算。 */
  done: number
  /** 视频：发出去了多少，0 到 1。 */
  fraction: number
  duplicates: number
  failures: readonly { name: string; reason: string }[]
  /** broken：中间断了，剩下的可以接着传。 */
  status: 'waiting' | 'uploading' | 'done' | 'broken' | 'stopped'
  problem: string | null
}

interface Work {
  group: UploadGroup
  /** 还没传的。 */
  files: File[]
  intervalSeconds: number
  /** 图片放进哪一批；第一张要传时才建。 */
  batch: string | null
  stored: number
  controller: AbortController
}

export interface Uploads {
  groups: readonly UploadGroup[]
  active: boolean
  add: (collected: Collected, intervalSeconds: number) => void
  retry: (id: number) => void
  stop: (id: number) => void
  dismiss: (id: number) => void
}

/** 图片小、多，几张一起传；视频大，一个一个传。 */
const PARALLEL_IMAGES = 4
const REFRESH_MS = 2500

/** 上传队列。放在项目的外壳里：切到别的页面，照样接着传。 */
export function useUploads(): Uploads {
  const { project, refresh, watch } = useProject()
  const toast = useToast()
  const [groups, setGroups] = useState<readonly UploadGroup[]>([])
  const works = useRef<Work[]>([])
  const running = useRef(false)
  const lastId = useRef(0)
  const lastRefresh = useRef(0)

  const publish = useCallback(() => setGroups(works.current.map(work => ({ ...work.group }))), [])

  const refreshSoon = useCallback((now = false) => {
    if (!now && performance.now() - lastRefresh.current < REFRESH_MS) return
    lastRefresh.current = performance.now()
    refresh().catch(() => {})
  }, [refresh])

  const sendImages = useCallback(async (work: Work) => {
    const { group, controller } = work
    work.batch ??= (await createBatch(project.id, group.name)).key
    const batch = work.batch
    const lane = async () => {
      while (work.files.length > 0 && !controller.signal.aborted) {
        const file = work.files.shift()!
        try {
          const stored = await uploadImage(project.id, batch, file, controller.signal)
          if (stored.duplicate) group.duplicates++
          else work.stored++
        } catch (error) {
          if (isAbort(error)) return
          if (!(error instanceof ApiError) || error.status === null || error.status >= 500) {
            work.files.unshift(file) // 不是这张图的问题：留着接着传
            throw error
          }
          group.failures = [...group.failures, { name: file.name, reason: errorMessage(error).replace(/^上传没成功：/, '') }]
        }
        group.done++
        publish()
        refreshSoon()
      }
    }
    // 等每一路都停下再往外抛，免得还有请求在往这一批里放图片
    const ended = await Promise.allSettled(Array.from({ length: PARALLEL_IMAGES }, lane))
    const broken = ended.find(result => result.status === 'rejected')
    if (broken) throw broken.reason
    // 全是重复的：不留空批次。传的这段时间里可能有人往里挪了图片，那就不能删
    if (work.stored === 0) await deleteBatch(project.id, batch, { onlyIfEmpty: true }).catch(() => {})
  }, [project.id, publish, refreshSoon])

  const sendVideo = useCallback(async (work: Work) => {
    const { group, controller } = work
    const { job } = await uploadVideo(project.id, work.files[0], work.intervalSeconds, controller.signal, fraction => {
      group.fraction = fraction
      publish()
    })
    group.done = 1
    watch(job)
  }, [project.id, publish, watch])

  const run = useCallback(async () => {
    if (running.current) return
    running.current = true
    try {
      for (;;) {
        const work = works.current.find(entry => entry.group.status === 'waiting')
        if (!work) break
        const { group } = work
        group.status = 'uploading'
        group.problem = null
        publish()
        try {
          await (group.kind === 'video' ? sendVideo(work) : sendImages(work))
          group.status = work.controller.signal.aborted ? 'stopped' : 'done'
        } catch (error) {
          group.status = isAbort(error) ? 'stopped' : 'broken'
          if (!isAbort(error)) {
            group.problem = errorMessage(error)
            toast(`「${group.name}」没有传完：${group.problem}`, 'error')
          }
        }
        publish()
        refreshSoon(true)
      }
    } finally {
      running.current = false
    }
  }, [publish, refreshSoon, sendImages, sendVideo, toast])

  const add = useCallback((collected: Collected, intervalSeconds: number) => {
    const start = (kind: UploadGroup['kind'], name: string, files: File[]) => works.current.push({
      group: {
        id: ++lastId.current, kind, name, total: files.length, done: 0, fraction: 0, duplicates: 0, failures: [],
        status: 'waiting', problem: null,
      },
      files, intervalSeconds, batch: null, stored: 0, controller: new AbortController(),
    })
    for (const { name, files } of collected.images) start('images', name, files)
    for (const file of collected.videos) start('video', file.name, [file])
    publish()
    void run()
  }, [publish, run])

  const retry = useCallback((id: number) => {
    const work = works.current.find(entry => entry.group.id === id)
    if (!work || work.group.status !== 'broken') return
    work.group.status = 'waiting'
    publish()
    void run()
  }, [publish, run])

  const stop = useCallback((id: number) => {
    const work = works.current.find(entry => entry.group.id === id)
    if (!work) return
    work.controller.abort()
    if (work.group.status === 'waiting') work.group.status = 'stopped'
    publish()
  }, [publish])

  const dismiss = useCallback((id: number) => {
    works.current = works.current.filter(entry => entry.group.id !== id)
    publish()
  }, [publish])

  const active = groups.some(group => group.status === 'waiting' || group.status === 'uploading')
  // 关掉页面就传不了了，先问一句
  useEffect(() => {
    if (!active) return
    const warn = (event: BeforeUnloadEvent) => event.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [active])

  // 换项目、回首页时停下，不在看不见的地方接着传
  useEffect(() => () => { for (const work of works.current) work.controller.abort() }, [])

  return { groups, active, add, retry, stop, dismiss }
}
