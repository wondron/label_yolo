import { useEffect, useState, type ReactNode } from 'react'
import { FolderOpen, Menu, PanelLeftClose, PanelLeftOpen, RefreshCw, type Icon } from './icons'
import { Modal } from './dialog'
import { formatCount } from './format'
import { isPlainClick } from './keyboard'
import { MAIN_ID, PRODUCT, focusMain, useMedia } from './page'
import { TipButton, useTip } from './tip'

export interface NavItem {
  name: string
  icon: Icon
  /** 去哪一页；没有的是个按钮，比如打开一个对话框。 */
  href?: string
  onSelect?: () => void
  current?: boolean
  /** 名字后面的数字，和念出来怎么说：「54 张」。waiting：在等人处理，用琥珀色。 */
  count?: { value: number; what: string; waiting?: boolean }
}
export interface NavGroup { name: string; items: readonly NavItem[] }

export interface FrameProps {
  /** 侧栏最上面写的，也是在哪个项目里。 */
  name: string
  groups: readonly NavGroup[]
  /** 数据放在服务器的哪儿。 */
  place?: string
  /** 连不上服务器。 */
  offline: boolean
  /** 连不上时标题下面写的话；内容里已经说了的不用写。 */
  offlineNote?: string
  /** 重新读一遍。 */
  onRefresh: () => Promise<unknown>
  title: string
  /** 标题下面的一句话：这一页是做什么的。 */
  what: string
  /** 顶栏右边。 */
  tools?: ReactNode
  children: ReactNode
}

const NAV_KEY = 'label-yolo:nav'
type NavWidth = 'wide' | 'narrow'

function savedWidth(): NavWidth | null {
  try {
    const saved = localStorage.getItem(NAV_KEY)
    return saved === 'wide' || saved === 'narrow' ? saved : null
  } catch { return null } // 浏览器不让存：按窗口大小来
}

/** 侧栏默认是展开的，窗口不够宽就收成一条图标。人自己动过的，记住。 */
function useNavWidth(): [NavWidth, () => void] {
  const usual: NavWidth = useMedia('(max-width: 68.75rem)') ? 'narrow' : 'wide'
  const [chosen, setChosen] = useState(savedWidth)
  const width = chosen ?? usual
  return [width, () => {
    const next: NavWidth = width === 'wide' ? 'narrow' : 'wide'
    const kept = next === usual ? null : next // 和默认的一样就不用记，以后换了窗口大小照样跟着变
    setChosen(kept)
    try {
      if (kept) localStorage.setItem(NAV_KEY, kept)
      else localStorage.removeItem(NAV_KEY)
    } catch { /* 不让存就只管这一次 */ }
  }]
}

/** 每一页外面的框：左边导航，上面标题。手机上导航收进抽屉。 */
export function Frame({ name, groups, place, offline, offlineNote, onRefresh, title, what, tools, children }: FrameProps) {
  const phone = useMedia('(max-width: 47.5rem)')
  const [width, toggleWidth] = useNavWidth()
  const [drawer, setDrawer] = useState(false)
  useEffect(() => { if (!phone) setDrawer(false) }, [phone])
  const nav = { name, groups, place, offline, onRefresh }

  return <div className="frame">
    {/* 地址栏的 # 已经用来记是哪一页了，不能真的跳到 #main */}
    <a className="skip" href={`#${MAIN_ID}`} onClick={event => { event.preventDefault(); focusMain() }}>跳到内容</a>
    {!phone && <div className={`nav is-${width}`}><Nav {...nav} narrow={width === 'narrow'} onToggle={toggleWidth} /></div>}
    <header className="topbar">
      {phone && <TipButton className="icon-button" label="打开导航" onClick={() => setDrawer(true)}><Menu /></TipButton>}
      <div className="topbar-title">
        <h1>{title}</h1>
        {/* 连不上时写在这里，不另外插一条：插进来会把正在看的图顶下去 */}
        {offline && offlineNote ? <p className="is-error" role="alert">{offlineNote}</p>
          : <p>{[phone || width === 'narrow' ? name : PRODUCT, what].filter(Boolean).join(' / ')}</p>}
      </div>
      {tools && <div className="topbar-side">{tools}</div>}
    </header>
    <main id={MAIN_ID} tabIndex={-1}>{children}</main>
    {phone && drawer && <Modal className="nav drawer" aria-label="导航" closedby="any" onClose={() => setDrawer(false)}>
      <Nav {...nav} narrow={false} onToggle={() => setDrawer(false)} onLeave={() => setDrawer(false)} />
    </Modal>}
  </div>
}

function Nav({ name, groups, place, offline, onRefresh, narrow, onToggle, onLeave }:
  Pick<FrameProps, 'name' | 'groups' | 'place' | 'offline' | 'onRefresh'> & {
    narrow: boolean
    onToggle: () => void
    /** 在抽屉里时才有：点了一项，要去别的地方了。 */
    onLeave?: () => void
  }) {
  const [reading, setReading] = useState(false)
  async function refresh() {
    setReading(true)
    await onRefresh().catch(() => {}) // 没读到的话，旁边会写着连不上
    setReading(false)
  }
  return <>
    <div className="nav-head">
      {!narrow && <b title={name}>{name}</b>}
      {onLeave ? <TipButton className="icon-button" label="关闭导航" onClick={onToggle}><PanelLeftClose /></TipButton>
        : <TipButton className="icon-button" label="侧栏" tip={narrow ? '展开侧栏' : '收起侧栏'} aria-expanded={!narrow} onClick={onToggle}>
          {narrow ? <PanelLeftOpen /> : <PanelLeftClose />}</TipButton>}
    </div>
    <nav aria-label="导航">
      {groups.map(group => <div key={group.name} className="nav-group">
        {!narrow && <p aria-hidden="true">{group.name}</p>}
        <ul aria-label={group.name}>{group.items.map(item => <NavEntry key={item.name} item={item} narrow={narrow} onLeave={onLeave} />)}</ul>
      </div>)}
    </nav>
    <div className="nav-foot">
      <p className={`nav-state ${offline ? 'is-offline' : ''}`}>
        <i /><span className={narrow ? 'visually-hidden' : ''}>{offline ? '连不上，正在重试' : '服务已连接'}</span>
        <TipButton className="icon-button" label="重新读取" disabled={reading} onClick={() => void refresh()}><RefreshCw className={reading ? 'spin' : ''} /></TipButton>
      </p>
      {place && <div className="nav-place" title={place}>
        <span className="nav-avatar"><FolderOpen /></span>
        {!narrow && <p>保存位置<small>{place.split(/[\\/]/).filter(Boolean).at(-1)}</small></p>}
      </div>}
    </div>
  </>
}

function NavEntry({ item: { name, icon: Icon, href, onSelect, current, count }, narrow, onLeave }: {
  item: NavItem
  narrow: boolean
  onLeave?: () => void
}) {
  const { attrs, tip } = useTip(narrow ? { text: name, beside: true } : null)
  const inside = <>
    <span className="nav-icon"><Icon /></span>
    <span className={narrow ? 'visually-hidden' : 'nav-name'}>{name}</span>
    {count && <>
      <span className={count.waiting ? 'badge' : 'nav-count'} aria-hidden="true">{formatCount(count.value)}</span>
      <span className="visually-hidden">，{count.what}</span>
    </>}
  </>
  return <li>
    {href === undefined
      ? <button type="button" className="nav-item" {...attrs} onClick={() => { onLeave?.(); onSelect?.() }}>{inside}</button>
      : <a className="nav-item" href={href} aria-current={current ? 'page' : undefined} {...attrs} onClick={event => {
        if (!isPlainClick(event)) return
        event.preventDefault()
        onLeave?.()
        onSelect?.()
      }}>{inside}</a>}
    {tip}
  </li>
}
