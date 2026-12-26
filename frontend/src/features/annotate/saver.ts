import { ApiError, errorMessage } from '../../shared/api'
import type { Snapshot } from './editor'

export type SaveState =
  | { kind: 'saved' }
  | { kind: 'unsaved' }
  | { kind: 'saving' }
  /** conflict：文件在别处被改过，再试多少次也没用，只能重新加载。 */
  | { kind: 'failed'; message: string; conflict: boolean }

interface Options {
  /** saved 是从文件的哪一版读出来的。 */
  version: string
  saved: Snapshot
  /** 盖在 version 上写一份，返回新的版本。 */
  save: (version: string, snapshot: Snapshot) => Promise<string>
  onState: (state: SaveState) => void
  /** 一份已经写进文件，它换掉的是 before。 */
  onSaved: (snapshot: Snapshot, before: Snapshot) => void
}

const DELAY_MS = 400
const RETRY_MS = 4000

/** 断网、服务器重启、登录过期：过一会儿可能就好了，值得自己再试。 */
const isPassing = (error: unknown) =>
  error instanceof ApiError && (error.status === null || error.status === 401 || error.status >= 500)

/**
 * 改完稍等一下就存。写入从不重叠：后一次用前一次返回的版本，写的时候又改了的，接着再写一次。
 *
 * 没存上时改动都留着，隔几秒自己再试，直到存上；冲突不试，要人来定。
 */
export class AnnotationSaver {
  private version: string
  private saved: Snapshot
  private current: Snapshot
  private timer: ReturnType<typeof setTimeout> | null = null
  private running: Promise<boolean> | null = null
  private abandoned = false
  /** 上一次没写成。再试的时候一直说「没存上」，不来回闪。 */
  private failing = false

  constructor(private readonly options: Options) {
    this.version = options.version
    this.saved = options.saved
    this.current = options.saved
  }

  get isSaved(): boolean {
    return this.current === this.saved
  }

  update(snapshot: Snapshot): void {
    if (this.abandoned || snapshot === this.current) return
    this.current = snapshot
    this.cancelTimer()
    if (this.running) return // 正在写的那个循环会接着写它
    if (this.isSaved) { this.settle(); return } // 撤销回了文件里的样子
    if (!this.failing) this.options.onState({ kind: 'unsaved' })
    this.timer = setTimeout(() => void this.flush(), DELAY_MS)
  }

  /** 现在就全部写完。没写成返回 false，改动还留着，可以再试。 */
  flush(): Promise<boolean> {
    this.cancelTimer()
    this.running ??= this.write().finally(() => { this.running = null })
    return this.running
  }

  /** 没存的不要了。 */
  discard(): void {
    this.cancelTimer()
    this.current = this.saved
  }

  /** 这张图要删了：什么也不再写。等正在写的那次结束才返回，免得图删了标注又冒出来。 */
  async abandon(): Promise<void> {
    this.abandoned = true
    this.discard()
    await this.running
  }

  private async write(): Promise<boolean> {
    while (!this.isSaved && !this.abandoned) {
      const snapshot = this.current
      if (!this.failing) this.options.onState({ kind: 'saving' })
      try {
        this.version = await this.options.save(this.version, snapshot)
      } catch (error) {
        if (this.abandoned) return false
        const conflict = error instanceof ApiError && error.code === 'ANNOTATION_CONFLICT'
        this.failing = true
        this.options.onState({ kind: 'failed', message: errorMessage(error), conflict })
        if (isPassing(error)) this.timer = setTimeout(() => void this.flush(), RETRY_MS)
        return false
      }
      const before = this.saved
      this.saved = snapshot
      this.options.onSaved(snapshot, before)
    }
    this.settle()
    return true
  }

  private settle(): void {
    this.failing = false
    this.options.onState({ kind: 'saved' })
  }

  private cancelTimer(): void {
    if (this.timer !== null) clearTimeout(this.timer)
    this.timer = null
  }
}
