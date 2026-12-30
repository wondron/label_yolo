import { className } from '../../entities/classes'
import { KINDS, KIND_NAMES, KIND_NOTES, classRows, countOf, ratio, shareText, totalOf, type CheckFilter } from '../../entities/labelCheck'
import type { LabelCheck } from '../../entities/types'
import { formatCount, formatTime } from '../../shared/format'
import { Banner, Panel } from '../../shared/ui'
import { ClassTag } from '../classifiers/ClassTag'
import { useProject } from '../workspace/useProject'

const KIND_DETAILS = { missing: '模型有，标注没有', extra: '标注有，模型没有', class: '位置对，类别不对', shifted: '同一类，框差得多' } as const

/** 一次检查的汇总：比了多少、差在哪儿，再按类别分开。表里的数能点，下面的列表就只列这一类的这种差异。 */
export function CheckSummary({ check, filter, onFilter }: {
  check: LabelCheck
  filter: CheckFilter
  onFilter: (filter: Partial<CheckFilter>) => void
}) {
  const { classes } = useProject()
  const { status, model, confidence, iou, total, done, compared, unreadable, differing, counts, skipped, error, started_at } = check
  const rows = classRows(check)
  const left = skipped.filter(({ boxes }) => boxes > 0)
  const names = left.map(({ class_id }) => `「${className(classes, class_id)}」`).join('')
  const boxes = left.reduce((sum, entry) => sum + entry.boxes, 0)

  return <Panel title="检查结果" side={<span className="muted"><time dateTime={started_at}>{formatTime(started_at)}</time>，{model}，置信度 {ratio(confidence)}，重叠 {ratio(iou)}</span>}>
    {status === 'failed' && <div className="panel-body"><Banner kind="error">检查到第 {formatCount(done)} 张停下了：{error}。前面比出来的都在下面。</Banner></div>}
    {status === 'cancelled' && <div className="panel-body"><Banner kind="info">中途停了，{formatCount(total)} 张里看了 {formatCount(done)} 张。比出来的都在下面。</Banner></div>}
    <dl className="figures">
      <div><dt>比过的图片</dt><dd>{formatCount(compared)}</dd><dd>{done < total ? `一共要看 ${formatCount(total)} 张` : unreadable > 0 ? `另有 ${formatCount(unreadable)} 张读不出来` : '标好的都比了'}</dd></div>
      <div><dt>对不上的</dt><dd>{formatCount(differing)}</dd><dd>占 {shareText(differing, compared)}</dd></div>
      {KINDS.map(kind => <div key={kind} title={KIND_NOTES[kind]}><dt><i className={`kind-dot kind-${kind}`} />{KIND_NAMES[kind]}</dt><dd>{formatCount(counts[kind])}</dd><dd>{KIND_DETAILS[kind]}</dd></div>)}
    </dl>
    {rows.length > 0 && <div className="table-scroll"><table className="table check-classes">
      <thead><tr><th>类别</th><th>比过的框</th>{KINDS.map(kind => <th key={kind} title={KIND_NOTES[kind]}>{KIND_NAMES[kind]}</th>)}<th>合计</th></tr></thead>
      <tbody>{rows.map(entry => <tr key={entry.class_id}>
        <th scope="row"><ClassTag id={entry.class_id} /></th>
        <td>{formatCount(entry.labels)}</td>
        {KINDS.map(kind => {
          const count = countOf(entry, kind)
          const on = filter.kind === kind && filter.classId === entry.class_id
          return <td key={kind}>{count === 0 ? <span className="muted">0</span>
            : <button type="button" className="count-button" aria-pressed={on} aria-label={`只看「${className(classes, entry.class_id)}」${KIND_NAMES[kind]}的，${count} 处`}
              onClick={() => onFilter(on ? { kind: null, classId: null } : { kind, classId: entry.class_id })}>{formatCount(count)}</button>}</td>
        })}
        <td>{formatCount(totalOf(entry))}</td>
      </tr>)}</tbody>
    </table></div>}
    {boxes > 0 && <p className="panel-foot">{names}的 {formatCount(boxes)} 个标注框没有比：检查的时候，模型标不出{left.length > 1 ? '这几类' : '这一类'}，不可能找到它们。</p>}
  </Panel>
}
