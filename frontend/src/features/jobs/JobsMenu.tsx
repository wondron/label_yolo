import { useEffect, useRef, useState } from 'react'
import { ListTodo, LoaderCircle, Square } from 'lucide-react'
import { stopJob } from '../../entities/api'
import { isActive, type Job } from '../../entities/types'
import { errorMessage } from '../../shared/api'
import { formatTime } from '../../shared/format'
import { Progress, useToast } from '../../shared/ui'
import type { Uploads } from '../images/useUploads'
import { useProject } from '../workspace/useProject'

const ENDED: Partial<Record<Job['status'], string>> = { cancelled: '已停止', queued: '排队中' }

/** 顶栏上的后台任务：平时只是一个图标，有事在做时显示进度，点开看全部。 */
export function JobsMenu({ uploads }: { uploads: Uploads }) {
  const { project, jobs, watch } = useProject()
  const toast = useToast()
  const [open, setOpen] = useState(false)
  const root = useRef<HTMLDivElement>(null)
  const running = jobs.filter(isActive)
  const current = running.find(job => job.status === 'running') ?? running[0]
  const sending = uploads.groups.find(group => group.status === 'uploading')
  const label = sending ? `正在上传 ${sending.kind === 'video' ? `${Math.floor(sending.fraction * 100)}%` : `${sending.done} / ${sending.total}`}`
    : current ? `正在${current.title}${current.total > 0 ? ` ${current.done} / ${current.total}` : ''}` : null

  useEffect(() => {
    if (!open) return
    const close = (event: Event) => {
      if (event instanceof KeyboardEvent ? event.key === 'Escape' : !root.current?.contains(event.target as Node)) setOpen(false)
    }
    window.addEventListener('pointerdown', close)
    window.addEventListener('keydown', close)
    return () => { window.removeEventListener('pointerdown', close); window.removeEventListener('keydown', close) }
  }, [open])

  async function stop(job: Job) {
    try {
      watch(await stopJob(project.id, job.id))
    } catch (error) {
      toast(errorMessage(error), 'error')
    }
  }

  return <div className="jobs" ref={root}>
    <button type="button" className={`jobs-button ${label ? 'is-running' : ''}`} aria-expanded={open} aria-label={label ?? '后台任务'}
      title="后台任务" onClick={() => setOpen(value => !value)}>
      {label ? <><LoaderCircle size={16} className="spin" />{label}</> : <ListTodo size={18} />}
    </button>
    {open && <div className="jobs-panel" role="dialog" aria-label="后台任务">
      {jobs.length === 0 && <p className="muted">还没有任务。抽帧、从文件夹导入、自动标注和导出会在这里显示进度。</p>}
      <ul>{jobs.slice(0, 20).map(job => <li key={job.id}>
        <div className="job-head"><b>{job.title}</b><span title={job.subject}>{job.subject}</span><time>{formatTime(job.created_at)}</time></div>
        {job.status === 'running' && <Progress value={job.total > 0 ? job.done / job.total : null} label={`${job.title}进度`} />}
        <div className="job-foot">
          <span className={job.status === 'failed' ? 'is-error' : ''}>
            {job.status === 'running' ? [job.total > 0 ? `${job.done} / ${job.total}` : `已处理 ${job.done}`, job.note].filter(Boolean).join('，')
              : job.error ?? job.result ?? ENDED[job.status]}
          </span>
          {isActive(job) && <button type="button" className="text-button" onClick={() => void stop(job)}><Square size={12} />停止</button>}
        </div>
      </li>)}</ul>
    </div>}
  </div>
}
