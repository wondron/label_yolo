import { useCallback, useEffect, useRef, useState } from 'react'
import { fixDifferences, listCheckedImages } from '../../entities/api'
import type { CheckFilter } from '../../entities/labelCheck'
import { imageId, type CheckedImage, type CheckedImages, type FixAction, type LabelCheck } from '../../entities/types'
import { errorMessage, isAbort } from '../../shared/api'
import { useProject } from '../workspace/useProject'

/** 一页列几张。 */
export const PAGE_SIZE = 24

/** 和模型对不上的图片，当前这一页；和处理其中一张。 */
export function useCheckedImages({ filter, offset, version, flush, onFixed, onFailed, onRelabelled, onOther }: {
  filter: CheckFilter
  offset: number
  /** 变了就重读一遍，页面不闪。 */
  version: string
  /** 读之前先等它：标注页最后一下可能还没存上，存完再读，读到的才是改过的。 */
  flush: () => Promise<unknown>
  /** 处理了一处，汇总变成了这样。 */
  onFixed: (check: LabelCheck) => void
  /** 没处理成，为什么。 */
  onFailed: (text: string) => void
  /** 这张图的标注文件改过了。 */
  onRelabelled: (id: string) => void
  /** 读到的是哪一次检查的。 */
  onOther: (check: string | null, open: number) => void
}) {
  const { project, patchImage } = useProject()
  const [page, setPage] = useState<CheckedImages | null>(null)
  /** 读到过几次：翻页以后，靠它认出翻过去读到的那一页。 */
  const [reads, setReads] = useState(0)
  /** 换了筛选、翻了页，还没读到。 */
  const [loading, setLoading] = useState(true)
  const [unread, setUnread] = useState<string | null>(null)
  const [asked, setAsked] = useState({ turn: 0, quiet: true })
  /** 正在处理的图片的名字。 */
  const [working, setWorking] = useState<ReadonlySet<string>>(new Set())
  const busy = useRef(new Set<string>())
  /** 处理成了几次：读的时候又处理过，读到的可能是处理之前的样子，要再读。 */
  const fixes = useRef(0)
  const shown = useRef({ filter, offset })
  const on = useRef({ flush, onFixed, onFailed, onRelabelled, onOther })
  useEffect(() => { on.current = { flush, onFixed, onFailed, onRelabelled, onOther } })

  /** quiet：悄悄地读，不显示「正在读」。 */
  const reread = useCallback((quiet: boolean) => setAsked(({ turn }) => ({ turn: turn + 1, quiet })), [])

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    if (shown.current.filter !== filter || shown.current.offset !== offset || !asked.quiet) setLoading(true)
    shown.current = { filter, offset }
    void (async () => {
      try {
        await on.current.flush()
        for (;;) {
          if (signal.aborted) return
          const before = fixes.current
          const found = await listCheckedImages(project.id, filter, offset, PAGE_SIZE, signal)
          if (before !== fixes.current) continue
          setPage(found)
          setReads(value => value + 1)
          setUnread(null)
          on.current.onOther(found.check, found.open)
          break
        }
      } catch (failure) {
        if (isAbort(failure)) return
        setUnread(errorMessage(failure))
      }
      setLoading(false)
    })()
    return () => controller.abort()
  }, [project.id, filter, offset, version, asked])

  /** 处理一张图里的几处，返回成了没有。 */
  const fix = useCallback(async ({ name }: CheckedImage, action: FixAction, differences: number[]): Promise<boolean> => {
    if (!page?.check || busy.current.has(name)) return false
    busy.current.add(name)
    setWorking(new Set(busy.current))
    try {
      const change = await fixDifferences(project.id, name, { check: page.check, action, differences })
      fixes.current++
      setPage(current => current && { ...current, images: current.images.map(entry => entry.name === name ? change.image : entry) })
      on.current.onFixed(change.check)
      patchImage(imageId(change.listed), change.listed)
      if (action !== 'keep') on.current.onRelabelled(imageId(change.listed))
      return true
    } catch (failure) {
      on.current.onFailed(errorMessage(failure))
      reread(true) // 多半是别人刚处理过，或者标注在别处改了：看它现在什么样
      return false
    } finally {
      busy.current.delete(name)
      setWorking(new Set(busy.current))
    }
  }, [project.id, page?.check, patchImage, reread])

  return { page, reads, loading, unread, working, fix, reread }
}
