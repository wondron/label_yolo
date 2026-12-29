import { useState, type FormEvent } from 'react'
import { addClasses, createClassifier } from '../../entities/api'
import { className } from '../../entities/classes'
import { takenClasses } from '../../entities/classifiers'
import type { Classifier } from '../../entities/types'
import { errorMessage } from '../../shared/api'
import { Dialog, SubmitButton } from '../../shared/dialog'
import { Banner } from '../../shared/ui'
import { useProject } from '../workspace/useProject'

/** 「挑出来算哪个类别」的最后一项：现在就加一个。 */
const ADD = 'add'

export function NewClassifierDialog({ classifiers, onCreated, onClose }: {
  classifiers: readonly Classifier[]
  onCreated: (classifier: Classifier) => void
  onClose: () => void
}) {
  const { project, classes, setClasses } = useProject()
  /** 选的编号；还没选是空的。 */
  const [base, setBase] = useState('')
  const [picked, setPicked] = useState('')
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const taken = takenClasses(classifiers)

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      let target = Number(picked)
      if (picked === ADD) {
        const names = await addClasses(project.id, [name])
        target = names.length - 1 // 新的总是加在最后
        setClasses(names)
        setPicked(String(target)) // 已经加上了：下一步要是没成，再点一次不会又加一遍
      }
      onCreated(await createClassifier(project.id, { base_class: Number(base), picked_class: target }))
      onClose()
    } catch (failure) {
      setError(errorMessage(failure))
      setBusy(false)
    }
  }

  /** 能选哪些类别。选不了的也列出来，写明为什么。 */
  const options = (except = '') => classes.map((entry, id) => {
    const home = taken.get(id)
    return String(id) !== except && <option key={id} value={id} disabled={home !== undefined}>
      {entry}{home && `（已经在分类器「${className(classes, home.base_class)} / ${className(classes, home.picked_class)}」里）`}</option>
  })
  return <Dialog title="新建分类器" onClose={onClose} busy={busy}>
    <form onSubmit={submit}>
      <label className="field"><span>从哪个类别里挑</span>
        <select value={base} required data-autofocus onChange={event => { setBase(event.target.value); if (event.target.value === picked) setPicked('') }}>
          <option value="" disabled>选一个类别</option>{options()}
        </select>
        <p>检测模型标得出来的那个类别。</p>
      </label>
      <label className="field"><span>挑出来算哪个类别</span>
        <select value={picked} required onChange={event => setPicked(event.target.value)}>
          <option value="" disabled>选一个类别</option>{options(base)}
          <option value={ADD}>加一个新类别…</option>
        </select>
        <p>从上面那个类别里分出来的。一个类别只能放进一个分类器。</p>
      </label>
      {picked === ADD && <label className="field"><span>新类别的名字</span>
        <input value={name} maxLength={64} required autoComplete="off" spellCheck={false} onChange={event => setName(event.target.value)} />
        <p>会加到项目的类别里，排在最后，编号是 {classes.length}。</p>
      </label>}
      {error && <Banner kind="error">{error}</Banner>}
      <footer>
        <button type="button" className="button" disabled={busy} onClick={onClose}>取消</button>
        <SubmitButton busy={busy} disabled={base === '' || picked === '' || picked === ADD && !name.trim()}>新建分类器</SubmitButton>
      </footer>
    </form>
  </Dialog>
}
