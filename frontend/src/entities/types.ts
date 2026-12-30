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
  kind: 'extract' | 'folder' | 'auto_label' | 'export' | 'train' | 'label_check'
  title: string
  subject: string
  /** 训练的是哪个分类器（它的 name）；别的任务是 null。 */
  target: string | null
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

/** 分类器的两个类别各一个数：base 是原来的类别，picked 是挑出来的类别。 */
export interface BoxPair { base: number; picked: number }

/** 某个阈值下，留作检验的框里两个类别各认对了几个。 */
export interface CheckResult { threshold: number; base_right: number; picked_right: number }

/** 上一次训练的情况。 */
export interface Training {
  trained_at: string
  train_images: number
  val_images: number
  train_boxes: BoxPair
  /** 留作检验、没有拿来训练的框。某一类可能一个也没有。 */
  val_boxes: BoxPair
  /** 按现在的阈值。 */
  current: CheckResult
  /** 几个阈值下的结果，阈值从小到大。 */
  table: CheckResult[]
  warning: string | null
}

/** 分类器：把一个类别的框再分成两类。 */
export interface Classifier {
  /** 两个类别的编号，比如「1-2」。只当标识用，不给人看。 */
  name: string
  /** 从哪个类别里挑。 */
  base_class: number
  /** 挑出来算哪个类别。 */
  picked_class: number
  /** 自动标注时用它。没训练好时开着也不起作用，见 problem。 */
  enabled: boolean
  threshold: number
  /** 框的短边不到这么多像素，不拿来训练，自动标注时也不判。 */
  min_side: number
  flip: boolean
  created_at: string
  /** 自动标注时用不了它的原因；能用是 null。 */
  problem: string | null
  training: Training | null
}

export interface ClassifierList {
  classifiers: Classifier[]
  /** 这台机器训练不了的原因，话里带着怎么装；能训练是 null。 */
  training_problem: string | null
}

/** large：短边不小于最小边的，训练用得上的只有这些。 */
export interface BoxCount { total: number; large: number }

export interface BatchBoxes { batch: string; base: BoxCount; picked: BoxCount }

export interface BoxCounts {
  /** 按多大的最小边数的。 */
  min_side: number
  /** 每个类别至少要有几个够大的，才能训练。 */
  needed: number
  batches: BatchBoxes[]
}

/** 标注质检里的一处差异。missing 漏标：模型找到了，标注里没有；extra 多标：反过来；class 类别不同；shifted 没对齐。 */
export type DifferenceKind = 'missing' | 'extra' | 'class' | 'shifted'

/** apply 按模型的改标注；keep 看过了不改；undo 撤销这两种。 */
export type FixAction = 'apply' | 'keep' | 'undo'

export interface Difference {
  /** 在这张图里的编号，处理时用它指这一处。 */
  id: number
  /** open 还没处理；applied 按模型的改了；kept 不改。 */
  state: 'open' | 'applied' | 'kept'
  kind: DifferenceKind
  /** 标注的框；漏标的没有。 */
  label: Box | null
  /** 模型的框；多标的没有。 */
  found: Box | null
  /** 两个框的重叠；只有一个框时没有。 */
  iou: number | null
}

/** 和模型对不上的一张图片。 */
export interface CheckedImage extends ImageRef {
  width: number
  height: number
  /** 检查时差多少，列表按它从大到小排。以后处理了也不变。 */
  score: number
  /** 检查以后标注变过。 */
  changed: boolean
  /** 不再是标好的图片了（删了、跳过了，或者标注读不出来）：没有可处理的。 */
  gone: boolean
  /** 还差着的，和按模型改过的。在别处改好了的不再列，所以可能是空的。 */
  differences: Difference[]
}

/** 一个类别：比过几个它的标注框，几种差异各几处。wrong：标注是这一类，模型说是别的类。 */
export interface CheckedClass { class_id: number; labels: number; missing: number; extra: number; wrong: number; shifted: number }

/** 最近一次标注质检的设置和汇总。 */
export interface LabelCheck {
  /** 每检查一次换一个。 */
  id: string
  status: Job['status']
  model: string
  confidence: number
  iou: number
  device: string | null
  batches: string[]
  total: number
  done: number
  /** 真的比了几张：开始以后又跳过的、读不出来的不算。 */
  compared: number
  unreadable: number
  /** 对不上的有几张，其中几张还有没处理的。 */
  differing: number
  open: number
  /** 检查时每种差异各几处，处理以后也不变。 */
  counts: Record<DifferenceKind, number>
  classes: CheckedClass[]
  /** 模型标不出来的类别，和它们有几个框没比。 */
  skipped: { class_id: number; boxes: number }[]
  error: string | null
  started_at: string
  finished_at: string | null
}

export interface CheckedImages {
  /** 是哪一次检查的；没检查过是 null。 */
  check: string | null
  total: number
  offset: number
  open: number
  images: CheckedImage[]
}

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
  /** 并掉的类别 -> 并进了哪个类别，都是名字；没并过是空的。 */
  merged: Record<string, string>
}

export function isActive(job: Job): boolean {
  return job.status === 'queued' || job.status === 'running'
}

export function imageId({ batch, name }: ImageRef): string {
  return `${batch}/${name}`
}

/** imageId 反过来。 */
export function imageRef(id: string): ImageRef {
  const [batch, name] = id.split('/')
  return { batch, name }
}
