import { useId, useState } from 'react'
import { stopJob } from '../../entities/api'
import { isActive, type Job } from '../../entities/types'
import { errorMessage } from '../../shared/api'
import { formatTime } from '../../shared/format'
import { ListTodo, LoaderCircle, Square } from '../../shared/icons'
import { CAN_POPOVER } from '../../shared/page'
import { useTip } from '../../shared/tip'
import { useToast } from '../../shared/toast'
import { Progress } from '../../shared/ui'
import type { Uploads } from '../images/useUploads'
import { useProject } from '../workspace/useProject'

const ENDED: Partial<Record<Job['status'], string>> = { cancelled: '已停止', queued: '排队中' }

/** 顶栏上的后台任务：平时只是一个图标，有事在做时显示进度，点开看全部。 */
export function JobsMenu({ uploads }: { uploads: Uploads }) {
  const { project, jobs, watch } = useProject()
  const toast = useToast()
  const panel = useId()
  const running = jobs.filter(isActive)
  const current = running.find(job => job.status === 'running') ?? running[0]
  const sending = uploads.groups.find(group => group.status === 'uploading')
  /** 在做什么，做到哪儿了。 */
  const [doing, progress] = sending ? ['正在上传', sending.kind === 'video' ? `${Math.floor(sending.fraction * 100)}%` : `${sending.done} / ${sending.total}`]
    : current ? current.status === 'queued' ? [`${current.title}，排队中`, ''] : [`正在${current.title}`, current.total > 0 ? `${current.done} / ${current.total}` : ''] : ['', '']
  const label = `${doing} ${progress}`.trim()
  const { attrs, tip } = useTip(label ? null : { text: '后台任务' })
  /** 只在没有 popover 的浏览器里用；有的话开合、点外面关掉都是浏览器在做。 */
  const [open, setOpen] = useState(false)

  async function stop(job: Job) {
    try {
      watch(await stopJob(project.id, job.id))
    } catch (error) {
      toast(errorMessage(error), 'error')
    }
  }

  return <>
    <button type="button" className={label ? 'job-pill' : 'icon-button'} {...attrs} aria-label={label ? `后台任务，${label}` : '后台任务'}
      {...(CAN_POPOVER ? { popoverTarget: panel } : { 'aria-expanded': open, onClick: () => setOpen(value => !value) })}>
      {label ? <><LoaderCircle className="spin" /><span>{doing}</span>{progress && <b>{progress}</b>}</> : <ListTodo />}
    </button>
    {tip}
    <section id={panel} className="jobs-panel" aria-label="后台任务" {...(CAN_POPOVER ? { popover: 'auto' } : { hidden: !open })}>
      <h2>后台任务</h2>
      {jobs.length === 0 && <p className="muted">还没有任务。抽帧、从文件夹导入、训练分类器、自动标注、标注质检和导出会在这里显示进度。</p>}
      <ul>{jobs.slice(0, 20).map(job => <li key={job.id} className={`job is-${job.status}`}>
        <div className="job-head"><b>{job.title}</b><time dateTime={job.created_at}>{formatTime(job.created_at)}</time></div>
        <p className="job-subject">{job.subject}</p>
        {job.status === 'running' && <Progress value={job.total > 0 ? job.done / job.total : null} label={`${job.title}进度`} />}
        <div className="job-foot">
          <span className={job.status === 'failed' ? 'is-error' : ''}>
            {job.status === 'running' ? [job.total > 0 ? `${job.done} / ${job.total}` : `已处理 ${job.done}`, job.note].filter(Boolean).join('，')
              : job.error ?? job.result ?? ENDED[job.status]}
          </span>
          {isActive(job) && <button type="button" className="text-button" aria-label={`停止${job.title}`} onClick={() => void stop(job)}><Square />停止</button>}
        </div>
      </li>)}</ul>
    </section>
  </>
}
