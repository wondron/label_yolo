import { useEffect, useRef, useState } from 'react'
import { classifierDownloadUrl, deleteClassifier, updateClassifier } from '../../entities/api'
import { isIntact, latestTraining, takenClasses, titleOf, withChange, type ClassifierChange } from '../../entities/classifiers'
import { isActive, type Classifier, type Job } from '../../entities/types'
import { errorMessage } from '../../shared/api'
import { ConfirmDialog } from '../../shared/dialog'
import { formatTime } from '../../shared/format'
import { Download, Plus, Split, Tags, Trash2 } from '../../shared/icons'
import { useRoute } from '../../shared/route'
import { TipButton, useTip } from '../../shared/tip'
import { Banner, Empty, Panel } from '../../shared/ui'
import { useClassifiers } from '../workspace/useClassifiers'
import { useProject } from '../workspace/useProject'
import { ClassTag } from './ClassTag'
import { ClassifierDetail } from './ClassifierDetail'
import { NewClassifierDialog } from './NewClassifierDialog'

export function ClassifiersPage() {
  const { project, classes, jobs } = useProject()
  const { classifiers, trainingProblem, failed, reload, put } = useClassifiers()
  const [, navigate] = useRoute()
  /** 下面看的是哪一个。 */
  const [chosen, setChosen] = useState<string | null>(null)
  const [creating, setCreating] = useState(false)
  const [doomed, setDoomed] = useState<Classifier | null>(null)
  const [error, setError] = useState<string | null>(null)

  const trainingOf = (entry: Classifier) => {
    const job = latestTraining(jobs, entry)
    return job && isActive(job) ? job : null
  }

  // 刚进来，或者正看着的那个没了：先看正在训练的，没有就看第一个。定下来就不动，训练做完了也还是看着它
  useEffect(() => {
    if (!classifiers || classifiers.some(entry => entry.name === chosen)) return
    setChosen((classifiers.find(entry => trainingOf(entry)) ?? classifiers[0])?.name ?? null)
  }, [classifiers])

  const saving = useRef(Promise.resolve())
  /** 每个分类器改到第几次了：还有后面的没存完，前面的结果就不用显示。 */
  const turns = useRef(new Map<string, number>())
  /** 先在页面上改过来再去存。一个存完再存下一个，后点的不会被先点的盖掉。 */
  function change(classifier: Classifier, next: ClassifierChange) {
    const { name } = classifier
    const turn = (turns.current.get(name) ?? 0) + 1
    turns.current.set(name, turn)
    put(withChange(classifier, next))
    saving.current = saving.current.then(async () => {
      const saved = await updateClassifier(project.id, name, next)
      if (turns.current.get(name) === turn) put(saved)
    }).catch(failure => {
      setError(errorMessage(failure))
      void reload()
    })
  }

  const unread = failed && <Banner kind="error">{failed} <button type="button" className="text-button" onClick={() => void reload()}>再试一次</button></Banner>
  if (!classifiers) return unread

  const taken = takenClasses(classifiers)
  const shown = classifiers.find(entry => entry.name === chosen)
  const dialogs = <>
    {creating && <NewClassifierDialog classifiers={classifiers} onClose={() => setCreating(false)} onCreated={created => { put(created); setChosen(created.name) }} />}
    {doomed && <ConfirmDialog title="删除这个分类器" action="删除分类器" onClose={() => setDoomed(null)}
      onConfirm={async () => { await deleteClassifier(project.id, doomed.name); await reload() }}>
      <p>{titleOf(doomed, classes)}：以后自动标注不再用它。{doomed.training && '训练好的模型也一起删掉，再要用得重新训练。'}标注不受影响，框还是原来的类别。</p>
    </ConfirmDialog>}
  </>

  if (classifiers.length === 0) return <>
    <section className="panel" aria-label="分类器">
      <Empty icon={Split} title="还没有分类器">
        <p>分类器看框里的样子，把一个类别的框再分成两类。比如检测模型只标得出「人头」，可以训练一个分类器，从里面挑出「后脑勺」。</p>
        <p>{classes.length === 0 ? '先到「类别」页把两个类别加上，各标几十个框，再拿它们训练。' : '先给两个类别各标几十个框，再拿它们训练。'}很小的框不用费心分是哪一类：短边不到最小边（默认 80 像素，能改）的框，不拿来训练，自动标注时也不判。</p>
        <div className="actions">{classes.length === 0
          ? <button type="button" className="button button-primary" onClick={() => navigate({ tab: 'classes' })}><Tags />去加类别</button>
          : <button type="button" className="button button-primary" onClick={() => setCreating(true)}><Plus />新建分类器</button>}</div>
      </Empty>
    </section>
    {dialogs}
  </>

  return <>
    {error ? <Banner kind="error" reveal onDismiss={() => setError(null)}>{error}</Banner> : unread}
    <Panel title="建好的分类器" side={<TipButton className="button button-small" onClick={() => setCreating(true)}
      why={classes.every((_, id) => taken.has(id)) ? '每个类别都已经在分类器里了。先到「类别」页加新的' : null}><Plus />新建分类器</TipButton>}>
      <ul className="classifiers">{classifiers.map(entry => <ClassifierRow key={entry.name} classifier={entry} running={trainingOf(entry)}
        choosing={classifiers.length > 1 ? { checked: entry === shown, onChoose: () => setChosen(entry.name) } : null}
        onChange={next => change(entry, next)} onDelete={() => setDoomed(entry)} />)}</ul>
    </Panel>
    {shown && isIntact(shown, classes) && <ClassifierDetail key={shown.name} classifier={shown} trainingProblem={trainingProblem}
      onThreshold={threshold => { if (threshold !== shown.threshold) change(shown, { threshold }) }} />}
    {dialogs}
  </>
}

function ClassifierRow({ classifier, running, choosing, onChange, onDelete }: {
  classifier: Classifier
  running: Job | null
  /** 有好几个时，选下面看哪一个。 */
  choosing: { checked: boolean; onChoose: () => void } | null
  onChange: (change: ClassifierChange) => void
  onDelete: () => void
}) {
  const { project, classes } = useProject()
  const { name, base_class, picked_class, enabled, problem, training, threshold, min_side } = classifier
  const { attrs, tip } = useTip({ text: '模型和一份说明，在别的程序里用', extra: true })
  const title = titleOf(classifier, classes)
  const about = <span>
    <b className="classifier-title">从<ClassTag id={base_class} />里挑<ClassTag id={picked_class} /></b>
    {running ? <small>{running.status === 'queued' ? '排队等着训练' : `正在训练，${running.done} / ${running.total}`}{problem === null && '，做完以前还用原来的'}</small>
      : problem ? <small className={training ? 'is-error' : ''}>{problem}</small>
        : training && <small>{formatTime(training.trained_at)} 训练好的，阈值 {threshold}，最小边 {min_side} 像素</small>}
  </span>

  return <li>
    {choosing ? <label className="check classifier-about"><input type="radio" name="classifier" checked={choosing.checked} onChange={choosing.onChoose} />{about}</label>
      : <div className="check classifier-about">{about}</div>}
    {isIntact(classifier, classes) && <label className="check"><input type="checkbox" checked={enabled} aria-label={`自动标注时用它：${title}`} onChange={event => onChange({ enabled: event.target.checked })} />
      <span>自动标注时用它{enabled && problem && <small>训练好以后才起作用</small>}</span></label>}
    {problem === null && <><a className="button button-small" href={classifierDownloadUrl(project.id, name)} download {...attrs} aria-label={`下载 zip：${title}`}><Download />下载 zip</a>{tip}</>}
    <TipButton className="icon-button is-danger" label={`删除分类器：${title}`} tip="删除" why={running ? '正在训练，做完或者停掉才能删' : null} onClick={onDelete}><Trash2 /></TipButton>
  </li>
}
