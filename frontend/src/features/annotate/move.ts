import { imageRef, type ImageEntry, type ImageRef } from '../../entities/types'
import { formatCount } from '../../shared/format'

/** ids 里的图片，现在有几张在 batch 这一批。按图片名认：全项目不重复，挪了也不变。 */
export function countIn(batch: string, ids: readonly string[], images: readonly ImageEntry[]): number {
  const names = new Set(images.filter(image => image.batch === batch).map(image => image.name))
  return ids.filter(id => names.has(imageRef(id).name)).length
}

/**
 * 挪完说的那句话。to：挪到的那一批叫什么；there：选中的里面本来就在那一批的；
 * gone：已经不在原来的批次里的，别的窗口刚删掉或者挪走了。
 */
export function movedText(to: string, { moved, there, gone }: { moved: number; there: number; gone: number }): string {
  return [
    moved > 0 && `挪了 ${formatCount(moved)} 张到「${to}」`,
    there > 0 && `${formatCount(there)} 张本来就在${moved > 0 ? '那里' : `「${to}」里`}`,
    gone > 0 && `${formatCount(gone)} 张没挪成，已经不在原来的批次里了`,
  ].filter(Boolean).join('；')
}

/** 对一张图做一件事。ref 是它现在在哪儿，挪了别处会改；做到一半它被挪走了，就到新的地方再做一次。 */
export async function following<T>(ref: ImageRef, act: () => Promise<T>): Promise<T> {
  for (;;) {
    const { batch } = ref
    try {
      return await act()
    } catch (error) {
      if (ref.batch === batch) throw error
    }
  }
}
