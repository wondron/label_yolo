import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { NO_PLACE } from '../../entities/labelCheck'
import { Frame, type NavItem } from '../../shared/Frame'
import {
  ArrowLeft, CircleHelp, Images, LayoutGrid, LoaderCircle, PackageCheck, ScanSearch, Settings2, Split, SquareDashedMousePointer, Tags, WandSparkles,
  type Icon,
} from '../../shared/icons'
import { useTitle } from '../../shared/page'
import { TABS, formatRoute, useRoute, type Tab } from '../../shared/route'
import { TipButton } from '../../shared/tip'
import { Banner } from '../../shared/ui'
import { AnnotatePage, type AnnotateHandle } from '../annotate/AnnotatePage'
import { ShortcutsDialog } from '../annotate/ShortcutsDialog'
import { AutoLabelPage } from '../auto-label/AutoLabelPage'
import { ClassesPage } from '../classes/ClassesPage'
import { ClassifiersPage } from '../classifiers/ClassifiersPage'
import { ExportsPage } from '../exports/ExportsPage'
import { ImagesPage } from '../images/ImagesPage'
import { useUploads } from '../images/useUploads'
import { JobsMenu } from '../jobs/JobsMenu'
import { LabelCheckPage } from '../label-check/LabelCheckPage'
import { ProjectDialog } from './ProjectDialog'
import { ProjectProvider, useProject, type OpenFailure } from './useProject'

const PAGES: Record<Tab, { name: string; what: string; icon: Icon }> = {
  annotate: { name: '标注', what: '一张张画框，改完自动保存', icon: SquareDashedMousePointer },
  images: { name: '图片', what: '导入图片和视频，看每一批标到哪儿了', icon: Images },
  classes: { name: '类别', what: '要识别的目标', icon: Tags },
  classifiers: { name: '分类器', what: '把一个类别的框再分成两类', icon: Split },
  auto: { name: '自动标注', what: '模型先标一遍，再由人确认', icon: WandSparkles },
  check: { name: '标注质检', what: '用模型查标好的图片，找出对不上的', icon: ScanSearch },
  exports: { name: '导出', what: '把标好的变成 YOLO 数据集', icon: PackageCheck },
}

export function ProjectShell({ projectId }: { projectId: string }) {
  return <ProjectProvider key={projectId} projectId={projectId} fallback={(failed, retry) => <Opening projectId={projectId} failed={failed} onRetry={retry} />}>
    <Shell />
  </ProjectProvider>
}

/** 项目里每一页的框。还没读到项目时也用它：读到以后看上去只是填进了内容，框不会闪一下。 */
function ProjectFrame({ projectId, name, counts = {}, onSettings, children, ...rest }: {
  projectId: string
  name: string
  counts?: Partial<Record<Tab, NavItem['count']>>
  onSettings?: () => void
  place?: string
  offline: boolean
  offlineNote?: string
  onRefresh: () => Promise<unknown>
  tools?: ReactNode
  children: ReactNode
}) {
  const [{ tab }, navigate] = useRoute()
  useTitle(PAGES[tab].name, name)
  const page = (entry: Tab): NavItem => ({
    ...PAGES[entry],
    href: formatRoute({ projectId, tab: entry, image: null }),
    onSelect: () => navigate({ tab: entry }),
    current: entry === tab,
    count: counts[entry],
  })
  const [first, ...others] = TABS
  return <Frame {...rest} name={name} title={PAGES[tab].name} what={PAGES[tab].what} groups={[
    { name: '标注', items: [page(first)] },
    { name: '数据管理', items: others.map(page) },
    { name: '项目', items: [
      { name: '全部项目', icon: LayoutGrid, href: '#/', onSelect: () => navigate({ projectId: null, image: null }) },
      ...(onSettings ? [{ name: '项目设置', icon: Settings2, onSelect: onSettings }] : []),
    ] },
  ]}>{children}</Frame>
}

function Opening({ projectId, failed, onRetry }: { projectId: string; failed: OpenFailure | null; onRetry: () => void }) {
  return <ProjectFrame projectId={projectId} name="" offline={failed?.offline ?? false} onRefresh={async () => onRetry()}>
    <div className="opening">
      {failed
        ? <><Banner kind="error">{failed.text}{failed.offline && '。服务一启动，这里会自动接上。'}</Banner><a className="button" href="#/"><ArrowLeft />回到全部项目</a></>
        : <p role="status"><LoaderCircle className="spin" />正在打开项目…</p>}
    </div>
  </ProjectFrame>
}

function Shell() {
  const { project, classes, images, offline, reread, catchUp } = useProject()
  const [{ tab }, navigate] = useRoute()
  const uploads = useUploads()
  const annotator = useRef<AnnotateHandle>(null)
  /** 标注质检页看到哪儿了：那一页换走就没了，回来时凭它接着看。 */
  const [checkPlace, setCheckPlace] = useState(NO_PLACE)
  const flush = useCallback(async () => { await annotator.current?.flush() }, [])
  const [dialog, setDialog] = useState<'project' | 'keys' | null>(null)
  const waiting = images.filter(image => image.status === 'suggested').length
  useEffect(() => catchUp(), [tab, catchUp])

  return <ProjectFrame projectId={project.id} name={project.name} place={project.path} onRefresh={reread}
    offline={offline} offlineNote="连不上服务器，正在重试。没存的标注还在，先别关。" onSettings={() => setDialog('project')}
    counts={{
      annotate: waiting > 0 ? { value: waiting, what: `${waiting} 张等你确认`, waiting: true } : undefined,
      images: { value: images.length, what: `${images.length} 张` },
      classes: { value: classes.length, what: `${classes.length} 个` },
    }}
    tools={<>
      <JobsMenu uploads={uploads} />
      <TipButton className="icon-button" label="快捷键" onClick={() => setDialog('keys')}><CircleHelp /></TipButton>
    </>}>
    {/* 一直留着，只是藏起来：切到别的页再回来，正在看的图、缩放和没存完的改动都在 */}
    <div className="tab-annotate" hidden={tab !== 'annotate'}><AnnotatePage ref={annotator} visible={tab === 'annotate'}
      onBack={checkPlace.focus ? () => navigate({ tab: 'check' }) : null} /></div>
    {/* 换一页就是新的一块，从头看起，不留着上一页滚到的位置 */}
    {tab !== 'annotate' && <div className="page" key={tab}>
      {tab === 'images' && <ImagesPage uploads={uploads} />}
      {tab === 'classes' && <ClassesPage />}
      {tab === 'classifiers' && <ClassifiersPage />}
      {tab === 'auto' && <AutoLabelPage />}
      {tab === 'check' && <LabelCheckPage place={checkPlace} onPlace={setCheckPlace} flush={flush}
        onRelabelled={id => annotator.current?.relabelled(id)} onAnnotate={image => navigate({ tab: 'annotate', image })} />}
      {tab === 'exports' && <ExportsPage />}
    </div>}
    {dialog === 'project' && <ProjectDialog onClose={() => setDialog(null)} />}
    {dialog === 'keys' && <ShortcutsDialog onClose={() => setDialog(null)} />}
  </ProjectFrame>
}
