import { useState, type FormEvent } from 'react'
import { removeProject, updateProject } from '../../entities/api'
import { errorMessage } from '../../shared/api'
import { useRoute } from '../../shared/route'
import { Banner, Dialog } from '../../shared/ui'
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
      <label className="field"><span>名字</span><input value={name} maxLength={60} required data-autofocus onChange={event => setName(event.target.value)} /></label>
      <label className="field"><span>说明</span><input value={description} maxLength={500} onChange={event => setDescription(event.target.value)} /></label>
      <div className="field"><span>在服务器上的位置</span><code className="path">{project.path}</code></div>
      {error && <Banner kind="error">{error}</Banner>}
      <footer>
        <button type="button" className="text-button footer-left" disabled={busy}
          title="只是不再列出来，文件一个也不删；以后用「打开已有项目」加回来"
          onClick={() => void run(async () => { await removeProject(project.id); navigate({ projectId: null, image: null }) })}>移出列表（不删文件）</button>
        <button type="button" className="button" disabled={busy} onClick={onClose}>取消</button>
        <button type="submit" className="button button-primary" disabled={busy || !name.trim()}>保存</button>
      </footer>
    </form>
  </Dialog>
}
