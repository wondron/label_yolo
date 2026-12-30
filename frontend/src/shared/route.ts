import { useCallback, useSyncExternalStore } from 'react'

export const TABS = ['annotate', 'images', 'classes', 'classifiers', 'auto', 'check', 'exports'] as const
export type Tab = typeof TABS[number]

/** 页面的地址：刷新、收藏、发给别的标签页，都回到同一个项目、同一张图。 */
export interface Route {
  projectId: string | null
  tab: Tab
  /** 正在看的图：「批次/图片名」。 */
  image: string | null
}

export function parseRoute(hash: string): Route {
  const [path, query] = hash.replace(/^#/, '').split('?')
  const [, kind, projectId, tab] = path.split('/')
  if (kind !== 'p' || !projectId) return { projectId: null, tab: 'annotate', image: null }
  return {
    projectId,
    tab: TABS.find(entry => entry === tab) ?? 'annotate',
    image: new URLSearchParams(query).get('image'),
  }
}

export function formatRoute({ projectId, tab, image }: Route): string {
  if (!projectId) return '#/'
  return `#/p/${projectId}/${tab}${image ? `?${new URLSearchParams({ image })}` : ''}`
}

const CHANGED = 'label-yolo:route'

function subscribe(listener: () => void): () => void {
  for (const event of ['hashchange', 'popstate', CHANGED]) window.addEventListener(event, listener)
  return () => { for (const event of ['hashchange', 'popstate', CHANGED]) window.removeEventListener(event, listener) }
}

let cached = { hash: '', route: parseRoute('') }
function current(): Route {
  const { hash } = window.location
  if (hash !== cached.hash) cached = { hash, route: parseRoute(hash) }
  return cached.route
}

/** replace：换一张图这样的小变化，不往浏览器的后退记录里添。 */
export function useRoute(): [Route, (next: Partial<Route>, options?: { replace?: boolean }) => void] {
  const route = useSyncExternalStore(subscribe, current)
  const navigate = useCallback((next: Partial<Route>, { replace = false } = {}) => {
    const hash = formatRoute({ ...current(), ...next })
    if (hash === window.location.hash) return
    window.history[replace ? 'replaceState' : 'pushState'](null, '', hash)
    window.dispatchEvent(new Event(CHANGED))
  }, [])
  return [route, navigate]
}
