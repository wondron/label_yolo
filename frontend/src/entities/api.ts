import { request, upload } from '../shared/api'
import type { ClassifierChange } from './classifiers'
import { checkQuery, type CheckFilter } from './labelCheck'
import type {
  Annotation, AutoLabelChoices, AutoLabelInfo, BatchRecord, Box, BoxCounts, CheckedImage, CheckedImages, Classifier, ClassifierList, ClassUsage,
  DatasetExport, FixAction, ImageEntry, ImageRef, ImageStatus, Job, LabelCheck, MissingProject, Model, Project, ServerFolder, ServerSettings, Session,
  SplitMode,
} from './types'

const project = (id: string) => `/api/projects/${id}`
const image = (id: string, { batch, name }: ImageRef) => `${project(id)}/images/${encodeURIComponent(batch)}/${encodeURIComponent(name)}`
const classifier = (id: string, name: string) => `${project(id)}/classifiers/${encodeURIComponent(name)}`

export const imageUrl = (id: string, ref: ImageRef) => `${image(id, ref)}/file`
export const thumbUrl = (id: string, ref: ImageRef) => `${image(id, ref)}/thumb`
export const downloadUrl = (id: string, name: string) => `${project(id)}/exports/${encodeURIComponent(name)}/download`
export const classifierDownloadUrl = (id: string, name: string) => `${classifier(id, name)}/download`

// -- 服务 --------------------------------------------------------------------------------------

export const getSession = () => request<Session>('/api/session', { action: '连接服务器' })
export const login = (password: string) => request<Session>('/api/login', { method: 'POST', json: { password }, action: '登录' })
export const browseFolder = (path: string | null, signal?: AbortSignal) =>
  request<ServerFolder>(`/api/folders${path ? `?${new URLSearchParams({ path })}` : ''}`, { signal, action: '打开文件夹' })

// -- 项目 --------------------------------------------------------------------------------------

export const getSettings = (signal?: AbortSignal) => request<ServerSettings>('/api/settings', { signal, action: '读取设置' })
export const listProjects = (signal?: AbortSignal) =>
  request<{ projects: Project[]; missing: MissingProject[] }>('/api/projects', { signal, action: '读取项目' })
export const getProject = (id: string, signal?: AbortSignal) => request<Project>(project(id), { signal, action: '打开项目' })
export const createProject = (json: { name: string; description: string; classes: string[]; path: string | null }) =>
  request<Project>('/api/projects', { method: 'POST', json, action: '新建项目' })
export const openProject = (path: string) =>
  request<Project>('/api/projects/open', { method: 'POST', json: { path }, action: '打开项目' })
export const updateProject = (id: string, json: { name?: string; description?: string }) =>
  request<Project>(project(id), { method: 'PATCH', json, action: '保存' })
export const removeProject = (id: string) => request<null>(project(id), { method: 'DELETE', action: '移出列表' })

// -- 类别 --------------------------------------------------------------------------------------

interface Classes { classes: { id: number; name: string }[] }
const names = ({ classes }: Classes) => classes.map(entry => entry.name)

export const listClasses = async (id: string) => names(await request<Classes>(`${project(id)}/classes`, { action: '读取类别' }))
export const addClasses = async (id: string, added: string[]) =>
  names(await request<Classes>(`${project(id)}/classes`, { method: 'POST', json: { names: added }, action: '加类别' }))
export const renameClass = async (id: string, classId: number, name: string) =>
  names(await request<Classes>(`${project(id)}/classes/${classId}`, { method: 'PATCH', json: { name }, action: '改名' }))
export const deleteClass = async (id: string, classId: number) =>
  names(await request<Classes>(`${project(id)}/classes/${classId}`, { method: 'DELETE', action: '删除类别' }))
export const getClassUsage = (id: string, signal?: AbortSignal) =>
  request<{ classes: ClassUsage[] }>(`${project(id)}/classes/usage`, { signal, action: '统计框数' })

// -- 图片 --------------------------------------------------------------------------------------

export const listBatches = async (id: string) =>
  (await request<{ batches: BatchRecord[] }>(`${project(id)}/batches`, { action: '读取批次' })).batches
export const createBatch = (id: string, name: string) =>
  request<BatchRecord>(`${project(id)}/batches`, { method: 'POST', json: { name }, action: '新建批次' })
export const renameBatch = (id: string, key: string, name: string) =>
  request<null>(`${project(id)}/batches/${encodeURIComponent(key)}`, { method: 'PATCH', json: { name }, action: '改名' })
/** onlyIfEmpty：里面有图片就留着，不算出错。 */
export const deleteBatch = (id: string, key: string, { onlyIfEmpty = false } = {}) =>
  request<null>(`${project(id)}/batches/${encodeURIComponent(key)}${onlyIfEmpty ? '?only_if_empty=true' : ''}`, { method: 'DELETE', action: '删除' })
export const uploadImage = (id: string, key: string, file: File, signal: AbortSignal) =>
  upload<ImageRef & { duplicate: boolean }>(`${project(id)}/batches/${encodeURIComponent(key)}/images`, file, {
    query: { name: file.name }, signal, action: '上传',
  })
export const uploadVideo = (
  id: string, file: File, intervalSeconds: number, signal: AbortSignal, onProgress: (fraction: number) => void,
) => upload<{ batch: string; job: Job }>(`${project(id)}/videos`, file, {
  query: { name: file.name, interval_seconds: String(intervalSeconds) }, signal, onProgress, action: '上传',
})
export const importFolder = (id: string, path: string, unknownClasses: 'add' | 'drop') =>
  request<Job>(`${project(id)}/folder`, { method: 'POST', json: { path, unknown_classes: unknownClasses }, action: '导入' })

export const listImages = async (id: string, classes: boolean) =>
  (await request<{ images: ImageEntry[] }>(`${project(id)}/images${classes ? '?classes=true' : ''}`, { action: '读取图片' })).images
export const deleteImages = (id: string, images: ImageRef[]) =>
  request<{ deleted: number }>(`${project(id)}/images/delete`, {
    method: 'POST', json: { images: images.map(({ batch, name }) => ({ batch, name })) }, action: '删除',
  })
export const moveImages = (id: string, images: ImageRef[], to: string) =>
  request<{ moved: number }>(`${project(id)}/images/move`, {
    method: 'POST', json: { images: images.map(({ batch, name }) => ({ batch, name })), to }, action: '挪动',
  })
export const getAnnotation = (id: string, ref: ImageRef, signal?: AbortSignal) =>
  request<Annotation>(`${image(id, ref)}/annotation`, { signal, action: '读取标注' })
export const saveAnnotation = (id: string, ref: ImageRef, version: string, status: ImageStatus, boxes: readonly Box[]) =>
  request<Annotation>(`${image(id, ref)}/annotation`, {
    method: 'PUT', action: '保存',
    json: {
      version, status,
      boxes: boxes.map(({ class_id, x1, y1, x2, y2, confidence }) => ({
        class_id, x1, y1, x2, y2, confidence: status === 'suggested' ? confidence ?? 1 : null,
      })),
    },
  })

// -- 分类器 ------------------------------------------------------------------------------------

export const listClassifiers = (id: string, signal?: AbortSignal) =>
  request<ClassifierList>(`${project(id)}/classifiers`, { signal, action: '读取分类器' })
export const createClassifier = (id: string, json: { base_class: number; picked_class: number }) =>
  request<Classifier>(`${project(id)}/classifiers`, { method: 'POST', json, action: '新建分类器' })
export const updateClassifier = (id: string, name: string, json: ClassifierChange) =>
  request<Classifier>(classifier(id, name), { method: 'PATCH', json, action: '改分类器' })
export const deleteClassifier = (id: string, name: string) => request<null>(classifier(id, name), { method: 'DELETE', action: '删除分类器' })
export const countBoxes = (id: string, name: string, minSide: number, signal?: AbortSignal) =>
  request<BoxCounts>(`${classifier(id, name)}/boxes?min_side=${minSide}`, { signal, action: '数框' })
export const trainClassifier = (id: string, name: string, json: { batches: string[]; min_side: number; flip: boolean }) =>
  request<Job>(`${classifier(id, name)}/train`, { method: 'POST', json, action: '开始训练' })

// -- 自动标注 ----------------------------------------------------------------------------------

export const getAutoLabel = (id: string, signal?: AbortSignal) =>
  request<AutoLabelInfo>(`${project(id)}/auto-label`, { signal, action: '读取模型' })
export const uploadModel = (id: string, file: File, signal: AbortSignal, onProgress: (fraction: number) => void) =>
  upload<Model>(`${project(id)}/models`, file, { query: { name: file.name }, signal, onProgress, action: '上传模型' })
export const deleteModel = (id: string, name: string) =>
  request<null>(`${project(id)}/models/${encodeURIComponent(name)}`, { method: 'DELETE', action: '删除模型' })
export const saveChoices = (id: string, json: AutoLabelChoices) =>
  request<null>(`${project(id)}/auto-label`, { method: 'PUT', json, action: '记住选择' })
export const startAutoLabel = (id: string, json: AutoLabelChoices & { batches: string[] }) =>
  request<Job>(`${project(id)}/auto-label`, { method: 'POST', json, action: '开始标注' })
export const detectImage = (id: string, ref: ImageRef, json: AutoLabelChoices) =>
  request<{ device: string; boxes: Box[] }>(`${image(id, ref)}/detect`, { method: 'POST', json, action: '模型标注' })
export const settleSuggestions = (id: string, batches: string[], accept: boolean) =>
  request<{ images: number }>(`${project(id)}/suggestions/${accept ? 'confirm' : 'clear'}`, {
    method: 'POST', json: { batches }, action: accept ? '确认' : '清除',
  })

// -- 标注质检 ----------------------------------------------------------------------------------

export const getLabelCheck = async (id: string, signal?: AbortSignal) =>
  (await request<{ check: LabelCheck | null }>(`${project(id)}/label-check`, { signal, action: '读取质检结果' })).check
export const startLabelCheck = (id: string, json: { model: string; confidence: number; iou: number; batches: string[] }) =>
  request<Job>(`${project(id)}/label-check`, { method: 'POST', json, action: '开始检查' })
export const listCheckedImages = (id: string, filter: CheckFilter, offset: number, limit: number, signal?: AbortSignal) =>
  request<CheckedImages>(`${project(id)}/label-check/images?${checkQuery(filter, offset, limit)}`, { signal, action: '读取对不上的图片' })
const FIXES: Record<FixAction, string> = { apply: '按模型改', keep: '标明不改', undo: '撤销' }
/** check：看的是哪一次的结果，已经重新检查过就不会动。listed：图片列表里这一张现在的样子。 */
export const fixDifferences = (id: string, name: string, json: { check: string; action: FixAction; differences: number[] }) =>
  request<{ image: CheckedImage; check: LabelCheck; listed: ImageEntry }>(`${project(id)}/label-check/images/${encodeURIComponent(name)}`, {
    method: 'POST', json, action: FIXES[json.action],
  })

// -- 导出、任务 --------------------------------------------------------------------------------

export const listExports = async (id: string) =>
  (await request<{ exports: DatasetExport[] }>(`${project(id)}/exports`, { action: '读取导出记录' })).exports
/** merge_classes：把哪个类别并进哪个类别，都是编号，只影响导出来的。 */
export const startExport = (id: string, json: { batches: string[]; split: SplitMode; val_ratio: number; merge_classes: Record<number, number> }) =>
  request<Job>(`${project(id)}/exports`, { method: 'POST', json, action: '导出' })
export const deleteExport = (id: string, name: string) =>
  request<null>(`${project(id)}/exports/${encodeURIComponent(name)}`, { method: 'DELETE', action: '删除' })
export const listJobs = async (id: string) =>
  (await request<{ jobs: Job[] }>(`${project(id)}/jobs`, { action: '读取任务' })).jobs
export const stopJob = (id: string, jobId: string) =>
  request<Job>(`${project(id)}/jobs/${jobId}`, { method: 'DELETE', action: '停止' })
