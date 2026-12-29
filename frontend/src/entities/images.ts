import type { ImageRef } from './types'

/**
 * 视频抽的帧：<视频名>_<视频指纹前 8 位>_<第几帧>，去掉最后一段就是视频那一批的 key。
 * 上传的图片最后是 12 位的内容指纹，不会认错。见 backend/app/repositories/images.py。
 */
const FRAME = /^((.+)_[0-9a-f]{8})_(\d{6,11})$/

export function isFrame({ name }: ImageRef): boolean {
  return FRAME.test(name)
}

/** 给人看的名字：去掉后面的内容指纹，剩下原来的文件名。视频的帧说是第几帧；挪到了别的批次，再说是哪段视频。 */
export function shortName({ batch, name }: ImageRef): string {
  const frame = FRAME.exec(name)
  if (!frame) return name.replace(/_[0-9a-f]{12}$/, '')
  const [, home, video, index] = frame
  return `${home === batch ? '' : `${video} `}第 ${Number(index)} 帧`
}

/** 一行放不下时从前一截的末尾省略，后一截一直留着：同一台相机拍的，往往只有最后几个字不一样；视频的帧要看得到是第几帧。 */
export function splitName(name: string): [head: string, tail: string] {
  const [, head, tail] = /^(.*?)(第 \d+ 帧|.{6})$/su.exec(name) ?? [null, '', name]
  return [head, tail]
}
