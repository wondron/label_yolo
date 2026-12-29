import { useState, type FormEvent } from 'react'
import { removeProject, updateProject } from '../../entities/api'
import { errorMessage } from '../../shared/api'
import { Dialog, SubmitButton } from '../../shared/dialog'
import { useRoute } from '../../shared/route'
import { Banner } from '../../shared/ui'
import { useProject } from './useProject'

export function ProjectDialog({ onClose }: { onClose: () => void }) {
  const { project, setProject } = useProject()
  const [, navigate] = useRoute()
  const [name, setName] = useState(project.name)
  const [description, setDescription] = useState(project.description)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function run(action: () => Promise<void>) {
    setBusy(true)
    setError(null)
    try {
      await action()
    } catch (failure) {
      setError(errorMessage(failure))
      setBusy(false)
    }
  }

  function save(event: FormEvent) {
    event.preventDefault()
    void run(async () => { setProject(await updateProject(project.id, { name, description })); onClose() })
  }

  return <Dialog title="项目设置" onClose={onClose} busy={busy}>
    <form onSubmit={save}>
      <label className="field"><span>名字</span>
        <input value={name} maxLength={60} required autoComplete="off" data-autofocus onChange={event => setName(event.target.value)} /></label>
      <label className="field"><span>说明 <em>可以不填</em></span>
        <input value={description} maxLength={500} autoComplete="off" onChange={event => setDescription(event.target.value)} /></label>
      <div className="field"><span>在服务器上的位置</span><code>{project.path}</code></div>
      <div className="field"><span>不想再看到它</span>
        <p>移出列表以后，文件一个也不删；以后用「打开已有项目」能加回来。</p>
        <button type="button" className="text-button" disabled={busy}
          onClick={() => void run(async () => { await removeProject(project.id); navigate({ projectId: null, image: null }) })}>移出列表</button>
      </div>
      {error && <Banner kind="error">{error}</Banner>}
      <footer>
        <button type="button" className="button" disabled={busy} onClick={onClose}>取消</button>
        <SubmitButton busy={busy} disabled={!name.trim()}>保存</SubmitButton>
      </footer>
    </form>
  </Dialog>
}
