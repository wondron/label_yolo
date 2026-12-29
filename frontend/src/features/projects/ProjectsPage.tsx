import { useCallback, useEffect, useState } from 'react'
import { getSettings, listProjects } from '../../entities/api'
import { classColor } from '../../entities/classes'
import type { MissingProject, Project, ServerSettings } from '../../entities/types'
import { errorMessage, isAbort } from '../../shared/api'
import { Frame } from '../../shared/Frame'
import { percent } from '../../shared/format'
import { ArrowRight, CircleCheck, FolderOpen, Images, LayoutGrid, LoaderCircle, Plus } from '../../shared/icons'
import { isPlainClick } from '../../shared/keyboard'
import { PRODUCT, useTitle } from '../../shared/page'
import { formatRoute, useRoute, type Route } from '../../shared/route'
import { Banner, CountsBar, CountsText, Empty, Metrics, Note, Panel } from '../../shared/ui'
import { NewProjectDialog } from './NewProjectDialog'
import { OpenProjectDialog } from './OpenProjectDialog'

/** 有图了就去标，还没有就先去导入。 */
const entrance = ({ id, counts }: Project): Route => ({ projectId: id, tab: counts.total > 0 ? 'annotate' : 'images', image: null })

export function ProjectsPage() {
  useTitle('全部项目')
  const [, navigate] = useRoute()
  const [projects, setProjects] = useState<Project[] | null>(null)
  const [missing, setMissing] = useState<MissingProject[]>([])
  const [settings, setSettings] = useState<ServerSettings | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [dialog, setDialog] = useState<'new' | 'open' | null>(null)

  const load = useCallback(async (signal?: AbortSignal) => {
    try {
      const [listed, server] = await Promise.all([listProjects(signal), getSettings(signal)])
      setProjects(listed.projects)
      setMissing(listed.missing)
      setSettings(server)
      setError(null)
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

  const enter = (project: Project) => navigate(entrance(project))
  const sum = (key: 'total' | 'done' | 'suggested') => (projects ?? []).reduce((all, project) => all + project.counts[key], 0)
  const waiting = sum('suggested')
  const buttons = <>
    <button type="button" className="button button-primary" onClick={() => setDialog('new')}><Plus />新建项目</button>
    <button type="button" className="button" onClick={() => setDialog('open')}><FolderOpen />打开已有项目</button>
  </>

  return <Frame name={PRODUCT} title="全部项目" what="每个项目有自己的类别、图片和模型" place={settings?.data_dir}
    offline={error !== null} offlineNote={projects ? '连不上服务器，正在重试。' : undefined} onRefresh={load}
    groups={[{ name: '项目', items: [{
      name: '全部项目', icon: LayoutGrid, href: '#/', current: true, count: projects ? { value: projects.length, what: `${projects.length} 个` } : undefined,
    }] }]}>
    <div className="page">
      {!projects && (error ? <Banner kind="error">{error}。服务一启动，这里会自动接上。</Banner>
        : <div className="opening"><p role="status"><LoaderCircle className="spin" />正在读取项目…</p></div>)}
      {projects?.length === 0 && <section className="panel"><Empty icon={LayoutGrid} title="从新建一个项目开始">
        <p>每个项目有自己的类别、图片和模型，互不影响。标好的数据随时能导出成 YOLO 数据集。</p>
        <div className="actions">{buttons}</div>
      </Empty></section>}
      {projects && projects.length > 0 && <>
        <div className="actions">{buttons}</div>
        <Metrics items={[
          { name: '项目', value: projects.length, note: missing.length > 0 ? `另有 ${missing.length} 个打不开` : '都在这台服务器上', icon: LayoutGrid },
          { name: '图片', value: sum('total'), note: '全部项目合计', icon: Images },
          { name: '已标', value: sum('done'), note: `占 ${percent(sum('done'), sum('total'))}%${waiting > 0 ? `，另有 ${waiting} 张等你确认` : ''}`, icon: CircleCheck },
        ]} />
        <section className="panel" aria-label="项目">
          <ul className="cards">{projects.map(project => <li key={project.id} className="card project">
            <div className="card-body">
              <h2><a href={formatRoute(entrance(project))} onClick={event => {
                if (isPlainClick(event)) { event.preventDefault(); enter(project) }
              }}>{project.name}</a></h2>
              {project.description && <p>{project.description}</p>}
              <ul className="tags" aria-label="类别">
                {project.classes.slice(0, 8).map((name, id) => <li key={id}><i className="swatch" style={{ background: classColor(id) }} />{name}</li>)}
                {project.classes.length > 8 && <li>等 {project.classes.length} 类</li>}
                {project.classes.length === 0 && <li>还没有类别</li>}
              </ul>
              <p className="project-path"><FolderOpen /><code>{project.path}</code></p>
              {project.counts.suggested > 0 && <p className="is-waiting">模型标了 {project.counts.suggested} 张，等你确认</p>}
              {project.counts.total > 0 && <CountsBar counts={project.counts} />}
            </div>
            <div className="card-foot"><CountsText counts={project.counts} /><span className="card-go" aria-hidden="true">打开<ArrowRight /></span></div>
          </li>)}</ul>
        </section>
      </>}
      {missing.length > 0 && <Panel title="打不开的项目">
        <ul className="missing">{missing.map(({ path, problem }) => <li key={path}><code>{path}</code><span>{problem}</span></li>)}</ul>
      </Panel>}
      {projects && projects.length + missing.length > 0 && <Note>
        每个项目就是服务器上的一个文件夹，图片、标注、导出的数据集都在里面。{missing.length > 0 && '项目在移动硬盘上的话，插上以后点左下角的重新读取就回来了。'}
      </Note>}
      {dialog === 'new' && <NewProjectDialog dataDir={settings?.data_dir ?? ''} onClose={() => setDialog(null)} onCreated={enter} />}
      {dialog === 'open' && <OpenProjectDialog example={settings?.path_example ?? ''} onClose={() => setDialog(null)} onOpened={enter} />}
    </div>
  </Frame>
}
