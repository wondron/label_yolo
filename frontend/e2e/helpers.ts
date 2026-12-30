import { mkdirSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { expect, type Page, type TestInfo } from '@playwright/test'

export const PASSWORD = 'e2e-password'
export const MODEL = 'e2e/.tmp/colours.onnx'
/** 5 秒的一段，每秒抽一张是 5 张。 */
export const VIDEO = 'e2e/.tmp/clip.mp4'

type Colour = readonly [red: number, green: number, blue: number]

/** 一张 BMP，每个点什么颜色由 paint 说；seed 改一个角上的像素，让每张内容都不一样。宽要是 4 的倍数。 */
function bitmap(paint: (x: number, y: number) => Colour, seed: number, width = 64, height = 48): Buffer {
  const data = Buffer.alloc(54 + width * height * 3)
  data.write('BM')
  data.writeUInt32LE(data.length, 2)
  data.writeUInt32LE(54, 10)
  data.writeUInt32LE(40, 14)
  data.writeInt32LE(width, 18)
  data.writeInt32LE(height, 22)
  data.writeUInt16LE(1, 26)
  data.writeUInt16LE(24, 28)
  for (let index = 0; index < width * height; index++) {
    const [red, green, blue] = paint(index % width, Math.floor(index / width))
    data.set([blue, green, red], 54 + index * 3)
  }
  data.writeUInt16LE(seed, 54)
  return data
}

const RED: Colour = [240, 20, 20]
let lastSeed = 0

/** 在硬盘上放一个文件夹，里面几张红色的图，分在两个子文件夹里。 */
export function imageFolder(info: TestInfo, name: string, count: number): string {
  const root = info.outputPath(name)
  for (let index = 0; index < count; index++) {
    const folder = join(root, index % 2 ? '晚上' : '白天')
    mkdirSync(folder, { recursive: true })
    writeFileSync(join(folder, `img${index}.bmp`), bitmap(() => RED, ++lastSeed))
  }
  return root
}

export async function login(page: Page) {
  await page.goto('/')
  await page.getByLabel('访问密码').fill(PASSWORD)
  await page.getByRole('button', { name: '登录' }).click()
  await expect(page.getByRole('heading', { name: '全部项目', level: 1 })).toBeVisible()
  await expect(page.getByRole('button', { name: '新建项目' })).toBeVisible()
}

/** 直接用接口建好项目，打开它的一页。 */
export async function openProject(page: Page, name: string, classes: string[], tab = 'images'): Promise<string> {
  const response = await page.request.post('/api/projects', { data: { name, classes } })
  expect(response.status()).toBe(201)
  const { id } = await response.json() as { id: string }
  await page.goto(`/#/p/${id}/${tab}`)
  await expect(page.locator('.nav-head b')).toHaveText(name)
  return id
}

export async function uploadFolder(page: Page, folder: string, count: number) {
  await page.getByLabel('选择文件夹').setInputFiles(folder)
  await expect(page.getByText(`传完了，${count} / ${count} 张`)).toBeVisible()
}

/** 直接用接口写一张图的标注。 */
export async function annotate(page: Page, id: string, image: { batch: string; name: string }, status: string, boxes: readonly object[]) {
  const annotation = `/api/projects/${id}/images/${image.batch}/${image.name}/annotation`
  const { version } = await (await page.request.get(annotation)).json() as { version: string }
  const saved = await page.request.put(annotation, { data: { version, status, boxes } })
  expect(saved.status()).toBe(200)
}

/** 四个角各一个 100 像素见方的框，再加一个整张 200 像素见方的。 */
const FIVE = [[0, 0, 0.5, 0.5], [0.5, 0, 1, 0.5], [0, 0.5, 0.5, 1], [0.5, 0.5, 1, 1], [0, 0, 1, 1]] as const

/**
 * 用接口加一批黑白条纹图：一张横的、一张竖的，轮着来。
 *
 * marked：横的、竖的各是哪一类。给了就都标好，每张 5 个框；不给就是没标过的。
 */
export async function addStripes(page: Page, id: string, batchName: string, count: number, marked?: readonly [across: number, upright: number]) {
  const project = `/api/projects/${id}`
  const { key } = await (await page.request.post(`${project}/batches`, { data: { name: batchName } })).json() as { key: string }
  for (let index = 0; index < count; index++) {
    const seed = ++lastSeed
    const upright = index % 2
    const thick = 6 + seed * 5 % 9 // 粗细、从哪儿开始，每张不一样
    const content = bitmap((x, y) => Math.floor(((upright ? x : y) + seed * 3) / thick) % 2 ? [235, 235, 235] : [20, 20, 20], seed, 200, 200)
    const image = await (await page.request.post(`${project}/batches/${key}/images?name=${index}.bmp`, { data: content })).json() as { batch: string; name: string }
    if (marked) await annotate(page, id, image, 'done', FIVE.map(([x1, y1, x2, y2]) => ({ class_id: marked[upright], x1, y1, x2, y2 })))
  }
}

/** 在画布中间拖出一个框。 */
export async function drawBox(page: Page, from: [number, number], to: [number, number]) {
  const canvas = (await page.locator('.canvas-surface svg').boundingBox())!
  const at = ([x, y]: [number, number]) => [canvas.x + canvas.width * x, canvas.y + canvas.height * y] as const
  await page.mouse.move(...at(from))
  await page.mouse.down()
  await page.mouse.move(...at(to), { steps: 5 })
  await page.mouse.up()
}

/** 鼠标移到图片上的一点：占图片宽高的比例，和标注里的坐标一样。图片还没显示出来就等它。 */
export async function pointAt(page: Page, x: number, y: number) {
  const image = page.locator('.canvas-surface > img')
  await expect(image).toBeVisible()
  const { x: left, y: top, width, height } = (await image.boundingBox())!
  await page.mouse.move(left + width * x, top + height * y)
}

export const boxes = (page: Page) => page.locator('.canvas-surface rect[data-box]')
export const saved = (page: Page) => expect(page.locator('.save')).toHaveText('已保存')
