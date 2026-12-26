import { mkdirSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { expect, type Page, type TestInfo } from '@playwright/test'

export const PASSWORD = 'e2e-password'
export const MODEL = 'e2e/.tmp/colours.onnx'

/** 一张纯色的 BMP；seed 改一个角上的像素，让每张内容都不一样。 */
function bitmap([red, green, blue]: readonly number[], seed: number, width = 64, height = 48): Buffer {
  const data = Buffer.alloc(54 + width * height * 3)
  data.write('BM')
  data.writeUInt32LE(data.length, 2)
  data.writeUInt32LE(54, 10)
  data.writeUInt32LE(40, 14)
  data.writeInt32LE(width, 18)
  data.writeInt32LE(height, 22)
  data.writeUInt16LE(1, 26)
  data.writeUInt16LE(24, 28)
  for (let at = 54; at < data.length; at += 3) data.set([blue, green, red], at)
  data.writeUInt16LE(seed, 54)
  return data
}

const RED = [240, 20, 20]
let lastSeed = 0

/** 在硬盘上放一个文件夹，里面几张红色的图，分在两个子文件夹里。 */
export function imageFolder(info: TestInfo, name: string, count: number): string {
  const root = info.outputPath(name)
  for (let index = 0; index < count; index++) {
    const folder = join(root, index % 2 ? '晚上' : '白天')
    mkdirSync(folder, { recursive: true })
    writeFileSync(join(folder, `img${index}.bmp`), bitmap(RED, ++lastSeed))
  }
  return root
}

export async function login(page: Page) {
  await page.goto('/')
  await page.getByLabel('访问密码').fill(PASSWORD)
  await page.getByRole('button', { name: '登录' }).click()
  await expect(page.getByRole('heading', { name: 'YOLO 标注' })).toBeVisible()
  await expect(page.getByRole('button', { name: '新建项目' })).toBeVisible()
}

/** 直接用接口建好项目，打开它的一页。 */
export async function openProject(page: Page, name: string, classes: string[], tab = 'images'): Promise<string> {
  const response = await page.request.post('/api/projects', { data: { name, classes } })
  expect(response.status()).toBe(201)
  const { id } = await response.json() as { id: string }
  await page.goto(`/#/p/${id}/${tab}`)
  await expect(page.getByRole('heading', { name, level: 1 })).toBeVisible()
  return id
}

export async function uploadFolder(page: Page, folder: string, count: number) {
  await page.getByLabel('选择文件夹').setInputFiles(folder)
  await expect(page.getByText(`传完了，${count} / ${count} 张`)).toBeVisible()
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

export const boxes = (page: Page) => page.locator('.canvas-surface rect[data-box]')
export const saved = (page: Page) => expect(page.locator('.save')).toHaveText('已保存')
