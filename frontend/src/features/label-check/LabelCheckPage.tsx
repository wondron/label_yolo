import { useCallback, useEffect, useState, type Dispatch, type SetStateAction } from 'react'
import { getAutoLabel } from '../../entities/api'
import { placeIn, type CheckPlace } from '../../entities/labelCheck'
import type { AutoLabelInfo } from '../../entities/types'
import { errorMessage, isAbort } from '../../shared/api'
import { LoaderCircle, ScanSearch, SquareDashedMousePointer, WandSparkles } from '../../shared/icons'
import { useRoute } from '../../shared/route'
import { Banner, Empty, Note } from '../../shared/ui'
import { useClassifiers } from '../workspace/useClassifiers'
import { useProject } from '../workspace/useProject'
import { CheckSettings } from './CheckSettings'
import { CheckSummary } from './CheckSummary'
import { CheckedList } from './CheckedList'
import { useLabelCheck } from './useLabelCheck'

/** 标注质检：用模型把标好的图片再跑一遍，找出和标注对不上的，逐处按模型改或者不改。 */
export function LabelCheckPage({ place, onPlace, flush, onRelabelled, onAnnotate }: {
  /** 看到哪儿了。这一页换走就没了，由外面记着。 */
  place: CheckPlace
  onPlace: Dispatch<SetStateAction<CheckPlace>>
  /** 把标注页没存完的先存上。 */
  flush: () => Promise<unknown>
  /** 这张图的标注在这里改过了。 */
  onRelabelled: (id: string) => void
  /** 去标注页改这一张。 */
  onAnnotate: (id: string) => void
}) {
  const { project, batches } = useProject()
  const { check, job, running, version, failed, reload, put } = useLabelCheck()
  const { classifiers, failed: classifiersFailed } = useClassifiers()
  const [{ image }, navigate] = useRoute()
  const [info, setInfo] = useState<AutoLabelInfo | null>(null)
  const [unread, setUnread] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)

  // 地址里不留着图片：用后退从标注页回来以后，再去标注页，看到的才是刚改的那一张，不是更早的
  useEffect(() => { if (image !== null) navigate({ image: null }, { replace: true }) }, [image, navigate])

  useEffect(() => {
    const controller = new AbortController()
    getAutoLabel(project.id, controller.signal).then(found => { setInfo(found); setUnread(null) })
      .catch(failure => { if (!isAbort(failure)) setUnread(errorMessage(failure)) })
    return () => controller.abort()
  }, [project.id, attempt])

  const id = check?.id ?? ''
  const move = useCallback((change: Partial<CheckPlace>) => onPlace(current => ({ ...placeIn(current, id), ...change })), [onPlace, id])
  // 记着的是上一次检查的（别人刚重新检查过）：不要了，标注页上的「回到标注质检」也跟着没了
  useEffect(() => { if (id) onPlace(current => placeIn(current, id)) }, [onPlace, id])

  const problem = failed ?? unread ?? classifiersFailed
  const banner = problem && <Banner kind="error" reveal>{problem} <button type="button" className="text-button" onClick={() => { reload(); setAttempt(value => value + 1) }}>再试一次</button></Banner>
  if (check === undefined || !info || !classifiers && !classifiersFailed) {
    return banner || <p className="checked-empty muted" role="status"><LoaderCircle className="spin" />正在读取…</p>
  }

  const labelled = batches.some(batch => batch.counts.done > 0)
  const here = placeIn(place, id)
  return <>
    {banner}
    <div className="check-columns">
      {/* 先是设置，后是结果，和做事的先后一样；宽的时候设置摆在右边 */}
      <CheckSettings key={id} info={info} classifiers={classifiers ?? []} check={check} job={job} running={running} flush={flush} />
      <div className="column">{check ? <>
        <CheckSummary check={check} filter={here.filter} onFilter={filter => {
          move({ filter: { ...here.filter, ...filter }, offset: 0 })
          document.querySelector('.checked-panel')?.scrollIntoView({ block: 'start' }) // 列表在下面，带过去
        }} />
        <CheckedList key={id} check={check} running={running !== null} version={version} place={here} onPlace={move}
          flush={flush} onCheck={put} onReload={reload} onRelabelled={onRelabelled} onAnnotate={onAnnotate} />
      </> : <section className="panel">
        <Empty icon={ScanSearch} title={labelled ? '用模型把标好的图片再查一遍' : '还没有标好的图片'}>
          <p>模型是从标注里学出来的，它和哪张图的标注对不上，那张就值得再看一眼：漏标的、多标的、类别点错的、框画歪的，都列在这里，差得多的在前。</p>
          <p>{!labelled ? '先标一些图片，拿它们训练出模型，再回来检查。'
            : info.models.length === 0 ? '先到「自动标注」页上传一个训练好的模型。' : '检查的时候一个标注都不动。每一处按不按模型改，都由你定，改了也能撤销。'}</p>
          {!labelled ? <div className="actions"><button type="button" className="button button-primary" onClick={() => navigate({ tab: 'annotate' })}><SquareDashedMousePointer />去标注</button></div>
            : info.models.length === 0 && <div className="actions"><button type="button" className="button button-primary" onClick={() => navigate({ tab: 'auto' })}><WandSparkles />去上传模型</button></div>}
        </Empty>
      </section>}</div>
    </div>
    <Note>模型也会错，每一处都看一眼再定。「按模型改」会直接改标注，随时能撤销。改完以后重新训练，再来查一遍，对不上的会越来越少。</Note>
  </>
}
