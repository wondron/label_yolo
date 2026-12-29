import { describe, expect, it } from 'vitest'
import { isFrame, shortName, splitName } from './images'

const HOME = '厨房_01_0a1b2c3d'

describe('图片的名字', () => {
  it('上传的去掉内容指纹，视频的帧说是第几帧', () => {
    expect(shortName({ batch: '照片_1a2b3c', name: 'IMG_0042_0123456789ab' })).toBe('IMG_0042')
    expect(shortName({ batch: HOME, name: `${HOME}_000040` })).toBe('第 40 帧')
    expect(shortName({ batch: HOME, name: `${HOME}_1234567` })).toBe('第 1234567 帧')
  })

  it('帧挪到别的批次以后，还看得出是哪段视频的第几帧', () => {
    expect(shortName({ batch: '朝向_1a2b3c', name: `${HOME}_000040` })).toBe('厨房_01 第 40 帧')
    // 视频那一批删掉以后换个名字再传，新的一批里挪进来原来的帧
    expect(shortName({ batch: '改了名_0a1b2c3d', name: `${HOME}_000040` })).toBe('厨房_01 第 40 帧')
  })

  it('长得像帧的图片不算', () => {
    const batch = '照片_1a2b3c'
    for (const [name, short] of [
      [`${HOME}_123456789012`, HOME], // 内容指纹碰巧全是数字
      [`${HOME}_000040_0123456789ab`, `${HOME}_000040`], // 导出的帧又当成图片传上来
      ['000040_0123456789ab', '000040'],
    ]) {
      expect(isFrame({ batch, name }), name).toBe(false)
      expect(shortName({ batch, name }), name).toBe(short)
    }
    expect(isFrame({ batch, name: `${HOME}_000040` })).toBe(true)
  })

  it('一行放不下时，最后几个字、第几帧都留着', () => {
    expect(splitName('IMG_20261226_140533')).toEqual(['IMG_20261226_', '140533'])
    expect(splitName('厨房_01 第 1234 帧')).toEqual(['厨房_01 ', '第 1234 帧'])
    expect(splitName('第 5 帧')).toEqual(['', '第 5 帧'])
    expect(splitName('a1')).toEqual(['', 'a1'])
  })
})
