import { useId, useState, type Ref } from 'react'
import { classColor } from '../../entities/classes'
import type { Batch } from '../../entities/types'
import { formatCount } from '../../shared/format'
import { Search, SlidersHorizontal, X } from '../../shared/icons'
import { isChoosingWord } from '../../shared/keyboard'
import { TipButton } from '../../shared/tip'
import { STATUSES, type Filter, type StatusFilter } from './filter'

export function FilterBar({ filter, counts, batches, classes, searchRef, onChange, onSubmit }: {
  filter: Filter
  counts: Readonly<Record<StatusFilter, number>>
  batches: readonly Batch[]
  classes: readonly string[]
  searchRef: Ref<HTMLInputElement>
  /** jump：选了一个条件，正在看的图不符合的话直接去第一张符合的；打字的时候不跳。 */
  onChange: (filter: Filter, jump: boolean) => void
  onSubmit: () => void
}) {
  const change = (part: Partial<Filter>, jump = true) => onChange({ ...filter, ...part }, jump)
  const [open, setOpen] = useState(false)
  const more = useId()
  const [classId] = filter.classIds
  const showMore = open || classId !== undefined // 正按类别筛着的时候不能藏起来：人会不知道图为什么少了
  return <search className="filters">
    {batches.length > 1 && <select aria-label="只看哪一批" value={filter.batch ?? ''} onChange={event => change({ batch: event.target.value || null })}>
      <option value="">全部 {batches.length} 批</option>
      {batches.map(({ key, name, counts: { total } }) => <option key={key} value={key}>{name}（{total}）</option>)}
    </select>}
    <div className="filter-row">
      <div className="search">
        <Search />
        <input ref={searchRef} type="search" value={filter.text} placeholder="找图片名" aria-label="按图片名找" aria-keyshortcuts="/" autoComplete="off" spellCheck={false}
          onChange={event => change({ text: event.target.value }, false)}
          onKeyDown={event => {
            if (isChoosingWord(event)) return
            if (event.key === 'Enter') { event.currentTarget.blur(); onSubmit() }
            if (event.key === 'Escape') { event.stopPropagation(); change({ text: '' }, false); event.currentTarget.blur() }
          }} />
        {filter.text ? <button type="button" className="icon-button" aria-label="清空" onClick={() => change({ text: '' }, false)}><X /></button> : <kbd aria-hidden="true">/</kbd>}
      </div>
      {classes.length > 1 && <TipButton className="icon-button is-framed" label="按类别筛选" aria-expanded={showMore} aria-controls={more}
        why={classId === undefined ? null : '正按类别筛着，选「不限类别」以后才能收起来'} onClick={() => setOpen(value => !value)}><SlidersHorizontal /></TipButton>}
    </div>
    {classes.length > 1 && <div id={more} className="filter-class" hidden={!showMore}>
      {classId !== undefined && <i className="swatch" style={{ background: classColor(classId) }} />}
      <select aria-label="只看有哪类框的" value={classId ?? ''} onChange={event => change({ classIds: event.target.value === '' ? [] : [Number(event.target.value)] })}>
        <option value="">不限类别</option>
        {classes.map((name, id) => <option key={id} value={id}>有「{name}」的</option>)}
      </select>
    </div>}
    <div className="chips" role="group" aria-label="按状态筛选">
      {/* 没用过自动标注时不会有待确认的，就不占地方 */}
      {STATUSES.filter(({ value }) => value !== 'suggested' || filter.status === value || counts[value] > 0).map(({ value, label }) =>
        <button key={value} type="button" className={`chip is-${value}`} aria-pressed={filter.status === value} onClick={() => change({ status: value })}>
          {label}<small>{formatCount(counts[value])}</small></button>)}
    </div>
  </search>
}
