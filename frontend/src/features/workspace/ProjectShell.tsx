import { useEffect, useState } from 'react'
import { ArrowLeft, CircleHelp, LoaderCircle, Settings2 } from 'lucide-react'
import { TABS, formatRoute, useRoute, type Tab } from '../../shared/route'
import { Banner } from '../../shared/ui'
import { AnnotatePage } from '../annotate/AnnotatePage'
import { ShortcutsDialog } from '../annotate/ShortcutsDialog'
import { AutoLabelPage } from '../auto-label/AutoLabelPage'
import { ClassesPage } from '../classes/ClassesPage'
import { ExportsPage } from '../exports/ExportsPage'
import { ImagesPage } from '../images/ImagesPage'
import { useUploads } from '../images/useUploads'
import { JobsMenu } from '../jobs/JobsMenu'
import { ProjectDialog } from './ProjectDialog'
import { ProjectProvider, useProject } from './useProject'

const TAB_NAMES: Record<Tab, string> = { annotate: '标注', images: '图片', classes: '类别', auto: '自动标注', exports: '导出' }

export function ProjectShell({ projectId }: { projectId: string }) {
  return <ProjectProvider key={projectId} projectId={projectId} fallback={error => <main className="opening">
    {error
      ? <><Banner kind="error">{error}</Banner><a className="button" href="#/"><ArrowLeft size={16} />回到全部项目</a></>
      : <p role="status"><LoaderCircle size={20} className="spin" />正在打开项目…</p>}
  </main>}>
    <Shell />
  </ProjectProvider>
}

function Shell() {
  const { project, images, offline, catchUp } = useProject()
  const [{ tab }, navigate] = useRoute()
  const uploads = useUploads()
  const [dialog, setDialog] = useState<'project' | 'keys' | null>(null)
  const waiting = images.filter(image => image.status === 'suggested').length
  useEffect(() => catchUp(), [tab, catchUp])

  return <div className="shell">
    <header className="topbar">
      <a className="icon-button" href="#/" aria-label="全部项目" title="全部项目"><ArrowLeft size={18} /></a>
      <button type="button" className="topbar-project" title="项目设置" onClick={() => setDialog('project')}>
        <h1>{project.name}</h1><Settings2 size={15} />
      </button>
      <nav aria-label="项目">
        {TABS.map(entry => <a key={entry} href={formatRoute({ projectId: project.id, tab: entry, image: null })}
          aria-current={entry === tab ? 'page' : undefined}
          onClick={event => { if (!event.ctrlKey && !event.metaKey) { event.preventDefault(); navigate({ tab: entry }) } }}>
          {TAB_NAMES[entry]}{entry === 'annotate' && waiting > 0 && <span className="badge" title={`${waiting} 张等你确认`}>{waiting}</span>}
        </a>)}
      </nav>
      <div className="topbar-side">
        <JobsMenu uploads={uploads} />
        <button type="button" className="icon-button" aria-label="快捷键" title="快捷键" onClick={() => setDialog('keys')}><CircleHelp size={18} /></button>
      </div>
    </header>
    {offline && <Banner kind="error">服务器没有回应，正在重试。没存的标注还在这个页面里，先别关。</Banner>}
    {/* 一直留着，只是藏起来：切到别的页再回来，正在看的图、缩放和没存完的改动都在 */}
    <div className="tab-annotate" hidden={tab !== 'annotate'}><AnnotatePage visible={tab === 'annotate'} /></div>
    {tab !== 'annotate' && <main className="page">
      {tab === 'images' && <ImagesPage uploads={uploads} />}
      {tab === 'classes' && <ClassesPage />}
      {tab === 'auto' && <AutoLabelPage />}
      {tab === 'exports' && <ExportsPage />}
    </main>}
    {dialog === 'project' && <ProjectDialog onClose={() => setDialog(null)} />}
    {dialog === 'keys' && <ShortcutsDialog onClose={() => setDialog(null)} />}
  </div>
}
