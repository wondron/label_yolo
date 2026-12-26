/** 后端接口返回的数据，字段名和接口一样，见 backend/app/schemas。 */

/** pending 还没标；suggested 模型标的、等人确认；done 标好了；skipped 跳过。 */
export type ImageStatus = 'pending' | 'suggested' | 'done' | 'skipped'

export interface Counts {
  total: number
  pending: number
  suggested: number
  done: number
  skipped: number
}

export interface Project {
  id: string
  name: string
  description: string
  created_at: string
  path: string
  classes: string[]
  counts: Counts
}

export interface MissingProject { path: string; problem: string }

export interface ServerSettings {
  version: string
  /** 数据放在服务器的哪儿。 */
  data_dir: string
  /** 服务器上的路径长什么样，Windows 和 Linux 不一样。 */
  path_example: string
  image_extensions: string[]
  video_extensions: string[]
  max_image_bytes: number
  max_video_bytes: number
  default_interval_seconds: number
}

export interface Session { required: boolean; logged_in: boolean }

/** 服务器上的一个文件夹。path 是 null 时是最上面一层，列的是能从哪儿开始看。 */
export interface ServerFolder {
  path: string | null
  /** 上一层；空字符串是回到最上面那张列表，null 是上面没有了。 */
  parent: string | null
  folders: { name: string; path: string }[]
  /** 直接放在里面的图片数，不算子文件夹。 */
  images: number
}

export interface VideoSource {
  width: number
  height: number
  fps: number
  duration_seconds: number
  interval_seconds: number
  complete: boolean
  warning: string | null
}

/** 服务器记着的一批图片。 */
export interface BatchRecord {
  key: string
  name: string
  kind: 'images' | 'video' | 'folder'
  created_at: string
  video: VideoSource | null
}

/** 加上从图片列表里数出来的。 */
export interface Batch extends BatchRecord {
  counts: Counts
  /** 封面用哪张图。 */
  cover: string | null
}

export interface ImageRef { batch: string; name: string }

export interface ImageEntry extends ImageRef {
  status: ImageStatus
  has_boxes: boolean
  /** 用到了哪些类别；没向后端要就是 null。 */
  class_ids: number[] | null
}

/** 两个角，占图片宽高的比例。 */
export interface Box {
  class_id: number
  x1: number
  y1: number
  x2: number
  y2: number
  /** 只有模型标的才有。 */
  confidence?: number | null
}

export interface Annotation {
  status: ImageStatus
  version: string
  boxes: Box[]
}

export interface ClassUsage { id: number; name: string; done_boxes: number; other_boxes: number }

export interface Job {
  id: string
  kind: 'extract' | 'folder' | 'auto_label' | 'export'
  title: string
  subject: string
  batches: string[]
  status: 'queued' | 'running' | 'finished' | 'cancelled' | 'failed'
  done: number
  total: number
  note: string | null
  result: string | null
  error: string | null
  created_at: string
}

export interface Model {
  name: string
  size_bytes: number
  added_at: string
  classes: string[]
  problem: string | null
}

/** 模型的类别名对到项目的哪个类别；null 是不要。 */
export type ClassMap = Record<string, number | null>

export interface AutoLabelChoices {
  model: string | null
  confidence: number
  /** 只有亲手选过的；没选过的按同名对上，见 matchClasses。 */
  class_map: ClassMap
}

export interface AutoLabelInfo { models: Model[]; choices: AutoLabelChoices }

export type SplitMode = 'tail' | 'batch' | 'random'

export interface Subset { images: number; backgrounds: number; boxes: Record<string, number> }

export interface DatasetExport {
  name: string
  path: string
  created_at: string
  split: SplitMode
  val_ratio: number
  classes: string[]
  train: Subset
  val: Subset
}

export function isActive(job: Job): boolean {
  return job.status === 'queued' || job.status === 'running'
}

export function imageId({ batch, name }: ImageRef): string {
  return `${batch}/${name}`
}
