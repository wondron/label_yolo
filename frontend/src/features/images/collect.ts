/** 选的、拖进来的文件，按「一批」分好组：一个文件夹里的图片是一批，散着的图片合成一批，视频各是各的。 */

export interface Collected {
  /** 每组图片，name 是批次的名字。 */
  images: { name: string; files: File[] }[]
  videos: File[]
  /** 不是图片也不是视频的，不上传。 */
  ignored: number
}

export interface FoundFile {
  file: File
  /** 在哪个文件夹里拖进来、选进来的；散着的是 null。 */
  folder: string | null
}

const extension = (name: string) => name.includes('.') ? name.split('.').at(-1)!.toLowerCase() : ''

export function collect(
  found: readonly FoundFile[], imageExtensions: readonly string[], videoExtensions: readonly string[], looseName: string,
): Collected {
  const groups = new Map<string, File[]>()
  const videos: File[] = []
  let ignored = 0
  for (const { file, folder } of found) {
    if (file.name.startsWith('.')) continue // 系统自己放的
    const kind = extension(file.name)
    if (imageExtensions.includes(kind)) {
      const name = folder ?? looseName
      groups.set(name, [...groups.get(name) ?? [], file])
    } else if (videoExtensions.includes(kind)) videos.push(file)
    else ignored++
  }
  return { images: [...groups].map(([name, files]) => ({ name, files })), videos, ignored }
}

/** 用「选择文件夹」选的：路径的第一段就是那个文件夹。 */
export function fromInput(files: FileList): FoundFile[] {
  return [...files].map(file => ({ file, folder: file.webkitRelativePath.split('/').length > 1 ? file.webkitRelativePath.split('/')[0] : null }))
}

async function readEntry(entry: FileSystemEntry, folder: string | null): Promise<FoundFile[]> {
  if (entry.isFile) {
    const file = await new Promise<File>((resolve, reject) => (entry as FileSystemFileEntry).file(resolve, reject))
    return [{ file, folder }]
  }
  const reader = (entry as FileSystemDirectoryEntry).createReader()
  const found: FoundFile[] = []
  for (;;) { // 一次最多给 100 个，读到空的才算完
    const entries = await new Promise<FileSystemEntry[]>((resolve, reject) => reader.readEntries(resolve, reject))
    if (entries.length === 0) return found
    for (const child of entries) found.push(...await readEntry(child, folder ?? entry.name))
  }
}

/** 拖进来的，可以有整个文件夹，也可以几个文件夹一起。要在 drop 事件里马上调：事件一过就读不到了。 */
export function fromDrop(items: DataTransferItemList): Promise<FoundFile[]> {
  const entries = [...items].map(item => item.webkitGetAsEntry()).filter(entry => entry !== null)
  return Promise.all(entries.map(entry => readEntry(entry, null))).then(parts => parts.flat())
}
