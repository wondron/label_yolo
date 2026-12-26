import { useCallback, useEffect, useState } from 'react'
import { FolderOpen, Plus } from 'lucide-react'
import { getSettings, listProjects } from '../../entities/api'
import { classColor } from '../../entities/classes'
import type { MissingProject, Project, ServerSettings } from '../../entities/types'
import { errorMessage, isAbort } from '../../shared/api'
import { formatRoute, useRoute } from '../../shared/route'
import { Banner, CountsBar, CountsText, Empty } from '../../shared/ui'
import { NewProjectDialog } from './NewProjectDialog'
import { OpenProjectDialog } from './OpenProjectDialog'

export function ProjectsPage() {
  const [, navigate] = useRoute()
  const [projects, setProjects] = useState<Project[] | null>(null)
  const [missing, setMissing] = useState<MissingProject[]>([])
  const [settings, setSettings] = useState<ServerSettings | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [dialog, setDialog] = useState<'new' | 'open' | null>(null)

  const load = useCallback(async (signal?: AbortSignal) => {
    try {
      const listed = await listProjects(signal)
      setProjects(listed.projects)
      setMissing(listed.missing)
      setError(null)
      setSettings(await getSettings())
    } catch (failure) {
      if (!isAbort(failure)) setError(errorMessage(failure))
    }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    void load(controller.signal)
    return () => controller.abort()
  }, [load])

  // 后端晚一点才开：自己接上，不用人刷新
  useEffect(() => {
    if (!error) return
    const timer = window.setInterval(() => void load(), 3000)
    return () => window.clearInterval(timer)
  }, [error, load])

  const enter = (project: Project) => navigate({ projectId: project.id, tab: project.counts.total > 0 ? 'annotate' : 'images', image: null })
  const buttons = <>
    <button type="button" className="button button-primary" onClick={() => setDialog('new')}><Plus size={17} />新建项目</button>
    <button type="button" className="button" onClick={() => setDialog('open')}><FolderOpen size={17} />打开已有项目</button>
  </>

  return <main className="home">
    <header className="home-head">
      <h1>YOLO 标注</h1>
      {projects && projects.length > 0 && <div className="home-actions">{buttons}</div>}
    </header>
    {error && <Banner kind="error">{error}。服务一启动，这里会自动接上。</Banner>}
    {projects?.length === 0 && <Empty title="从新建一个项目开始">
      <p>每个项目有自己的类别、图片和模型，互不影响。标好的数据随时能导出成 YOLO 数据集。</p>
      <div className="empty-actions">{buttons}</div>
    </Empty>}
    {projects && projects.length > 0 && <ul className="projects">
      {projects.map(project => <li key={project.id}>
        <a href={formatRoute({ projectId: project.id, tab: project.counts.total > 0 ? 'annotate' : 'images', image: null })}
          onClick={event => { if (!event.ctrlKey && !event.metaKey) { event.preventDefault(); enter(project) } }}>
          <div className="project-title">
            <h2>{project.name}</h2>
            {project.description && <p>{project.description}</p>}
          </div>
          <div className="project-classes" aria-label="类别">
            {project.classes.slice(0, 8).map((name, id) => <span key={id}><i style={{ background: classColor(id) }} />{name}</span>)}
            {project.classes.length > 8 && <span>等 {project.classes.length} 类</span>}
            {project.classes.length === 0 && <span className="muted">还没有类别</span>}
          </div>
          <div className="project-progress"><CountsText counts={project.counts} /><CountsBar counts={project.counts} /></div>
          <small className="project-path" title={project.path}>{project.path}</small>
        </a>
      </li>)}
    </ul>}
    {missing.length > 0 && <section className="missing">
      <h2>打不开的项目</h2>
      <ul>{missing.map(({ path, problem }) => <li key={path}><code>{path}</code><span>{problem}</span></li>)}</ul>
      <p className="muted">在移动硬盘上的话，插上以后刷新页面就回来了。</p>
    </section>}
    {dialog === 'new' && <NewProjectDialog dataDir={settings?.data_dir ?? ''} onClose={() => setDialog(null)} onCreated={enter} />}
    {dialog === 'open' && <OpenProjectDialog example={settings?.path_example ?? ''} onClose={() => setDialog(null)} onOpened={enter} />}
  </main>
}
