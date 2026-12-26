import { describe, expect, it } from 'vitest'
import { collect, type FoundFile } from './collect'

const found = (name: string, folder: string | null = null): FoundFile => ({ file: new File(['x'], name), folder })
const sort = (files: FoundFile[]) => collect(files, ['jpg', 'png'], ['mp4'], '散着的')

describe('把选的文件分成一批批', () => {
  it('一个文件夹一批，散着的合成一批，视频各是各的', () => {
    const { images, videos, ignored } = sort([
      found('1.JPG', '白天'), found('2.png', '白天'), found('1.jpg', '晚上'), found('a.jpg'), found('b.jpg'), found('门口.MP4', '白天'), found('说明.txt', '白天'),
    ])
    expect(images.map(({ name, files }) => [name, files.length])).toEqual([['白天', 2], ['晚上', 1], ['散着的', 2]])
    expect(videos.map(file => file.name)).toEqual(['门口.MP4'])
    expect(ignored).toBe(1)
  })

  it('系统自己放的文件不算', () => {
    expect(sort([found('.DS_Store', '白天'), found('._1.jpg', '白天')])).toEqual({ images: [], videos: [], ignored: 0 })
  })
})
