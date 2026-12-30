import { readFileSync } from 'node:fs'
import { expect, test, type Page, type TestInfo } from '@playwright/test'
import { MODEL, annotate, boxes, drawBox, imageFolder, login, openProject, pointAt, saved, uploadFolder } from './helpers'

test.beforeEach(async ({ page }) => { await login(page) })

interface Ref { batch: string; name: string }

/** 图都是红的，模型在每张上都只找到一个占满整张的 human。它的 green 对到 head，所以 head 也比，只是一个也找不到。 */
const WHOLE = { x1: 0, y1: 0, x2: 1, y2: 1 }
const HUMAN = { class_id: 0, ...WHOLE }
const SMALL_HEAD = { class_id: 1, x1: 0.1, y1: 0.1, x2: 0.3, y2: 0.3 }

const button = (page: Page, name: string | RegExp) => page.getByRole('button', { name, exact: typeof name === 'string' })
const card = (page: Page, { name }: Ref) => page.locator(`.checked[data-image="${name}"]`)
const cards = (page: Page) => page.locator('.checked')
const zoom = (page: Page) => page.locator('dialog[open]')
const left = (page: Page) => page.locator('.checked-panel .panel-head [role=status]')
/** 刚显示出来的四分之一秒里按 A、S 不算，免得连按两下。 */
const look = (page: Page) => page.waitForTimeout(350)

/** 建好项目，有模型，和标好的几张图；打开质检页。marks：每张图标了哪些框。 */
async function prepare(page: Page, info: TestInfo, name: string, marks: readonly (readonly object[])[]): Promise<{ id: string; images: Ref[] }> {
  const id = await openProject(page, name, ['human', 'head'])
  await page.request.post(`/api/projects/${id}/models?name=best.onnx`, { data: readFileSync(MODEL) })
  await page.request.put(`/api/projects/${id}/auto-label`, { data: { model: 'best', confidence: 0.25, class_map: { green: 1 } } })
  await uploadFolder(page, imageFolder(info, '门口', marks.length), marks.length)
  const { images } = await (await page.request.get(`/api/projects/${id}/images`)).json() as { images: Ref[] }
  for (const [index, image] of images.entries()) await annotate(page, id, image, 'done', marks[index])
  await page.reload()
  await page.getByRole('link', { name: '标注质检' }).click()
  return { id, images }
}

async function check(page: Page, count: number, result: string) {
  await button(page, `开始检查 ${count} 张`).click()
  await expect(page.getByText(`标注质检完成：${result}`)).toBeVisible({ timeout: 60_000 }) // 可能排在别的测试训练的分类器后面
}

/** 直接问后端：现在标着哪几类。version 是按文件内容算的，一样就是一个字节也没变。 */
async function labels(page: Page, id: string, { batch, name }: Ref): Promise<{ classes: number[]; version: string }> {
  const found = await (await page.request.get(`/api/projects/${id}/images/${batch}/${name}/annotation`)).json() as { version: string; boxes: { class_id: number }[] }
  return { classes: found.boxes.map(box => box.class_id), version: found.version }
}

test('标注质检：列出和模型对不上的，按模型改、不改、撤销，标注文件跟着变', async ({ page }, info) => {
  const { id, images } = await prepare(page, info, '质检', [[], [{ ...HUMAN, class_id: 1 }], [HUMAN, SMALL_HEAD], [{ ...HUMAN, x2: 0.3 }], [HUMAN]])
  const [missing, wrong, extra, shifted, right] = images
  await check(page, 5, '比了 5 张，4 张和模型对不上，一共 4 处')

  // 汇总，和按类别的表
  await expect(page.getByRole('list', { name: '会比的类别' }).getByRole('listitem')).toHaveText(['human', 'head模型里叫 green'])
  await expect(page.locator('.figures dd:nth-of-type(1)')).toHaveText(['5', '4', '1', '1', '1', '1'])
  await expect(page.locator('.check-classes tbody tr')).toHaveText(['human310012', 'head201102']) // 比过的框、四种差异、合计
  await expect(cards(page)).toHaveCount(4)
  await expect(card(page, right)).toHaveCount(0)
  await expect(cards(page).first()).toHaveAttribute('data-image', extra.name) // 多标算 1，差得最多
  await expect(card(page, missing)).toContainText('漏标模型找到「human」（置信度 0.')
  await expect(card(page, wrong)).toContainText('类别不同标注是「head」，模型说是「human」')
  await expect(card(page, shifted)).toContainText('没对齐「human」的框没对齐，重叠只有 0.30')
  await expect(left(page)).toHaveText('4 张都还没处理')

  // 按模型改：文件真的变了；撤销：一个字节也不差
  const before = await labels(page, id, extra)
  await card(page, extra).getByRole('button', { name: '删掉' }).click()
  await expect(card(page, extra)).toContainText('已删掉')
  await expect(left(page)).toHaveText('还有 3 张没处理，共 4 张')
  expect((await labels(page, id, extra)).classes).toEqual([0])
  await card(page, extra).getByRole('button', { name: '撤销第 1 处' }).click()
  await expect(left(page)).toHaveText('4 张都还没处理')
  expect(await labels(page, id, extra)).toEqual(before)
  // 不改：文件不动
  const kept = await labels(page, id, shifted)
  await card(page, shifted).getByRole('button', { name: '不改' }).click()
  await expect(card(page, shifted)).toContainText('没改')
  expect(await labels(page, id, shifted)).toEqual(kept)
  await card(page, wrong).getByRole('button', { name: '改成「human」' }).click()
  await expect(card(page, wrong)).toContainText('已改成「human」')
  expect((await labels(page, id, wrong)).classes).toEqual([0])

  // 处理过的还在原位；能只看没处理的，点表里的数只看那一类的那种差异；刷新以后都还在
  await expect(cards(page)).toHaveCount(4)
  await page.getByLabel('只看没处理的').check()
  await expect(cards(page)).toHaveCount(2)
  await page.reload()
  await expect(left(page)).toHaveText('还有 2 张没处理，共 4 张')
  await button(page, '只看「human」漏标的，1 处').click()
  await expect(cards(page)).toHaveCount(1)
  await expect(card(page, missing)).toBeInViewport()
  await expect(page.getByRole('group', { name: '只看哪种差异' }).getByRole('button', { name: '漏标' })).toHaveAttribute('aria-pressed', 'true')
  await button(page, '清除筛选').click()
  await expect(cards(page)).toHaveCount(4)
})

test('放大看，用键盘一路处理下去；只看没处理的时翻页，一张不漏', async ({ page }, info) => {
  const { id } = await prepare(page, info, '键盘', Array.from({ length: 26 }, () => []))
  const detects: string[] = []
  page.on('request', request => { if (request.url().endsWith('/detect')) detects.push(request.url()) })
  await check(page, 26, '比了 26 张，26 张和模型对不上，一共 26 处')
  const list = await (await page.request.get(`/api/projects/${id}/label-check/images?limit=30`)).json() as { images: Ref[] }
  const order = list.images
  await page.getByLabel('只看没处理的').check()
  await expect(page.locator('.checked-pages .muted')).toHaveText('第 1–24 张，共 26 张')

  await cards(page).nth(21).locator('.checked-picture').click()
  const picture = zoom(page).locator('.shot img')
  const showing = async (at: number) => {
    await expect(picture).toHaveAttribute('src', new RegExp(`/${order[at].name}/file$`))
    await expect(picture).toHaveJSProperty('complete', true)
    await look(page)
  }
  await showing(21)
  await expect(zoom(page)).toContainText('第 22 / 26 张')
  await page.keyboard.press('a') // 按模型改，看下一张
  await showing(22)
  expect((await labels(page, id, order[21])).classes).toEqual([0])
  await page.keyboard.press('s') // 不改，看下一张
  await showing(23)
  expect((await labels(page, id, order[22])).classes).toEqual([])
  await page.keyboard.press('ArrowLeft') // 回头看：处理过的写着怎么处理的，能撤销重来
  await showing(22)
  await expect(zoom(page)).toContainText('没改')
  await zoom(page).getByRole('button', { name: '撤销第 1 处' }).click()
  await expect(zoom(page).getByRole('button', { name: '加上' })).toBeVisible()
  await page.keyboard.press('a')
  await showing(23)
  expect((await labels(page, id, order[22])).classes).toEqual([0])
  await page.keyboard.press('s') // 这一页的最后一张：接着翻页。前面处理掉的几张已经不列了，不能多跳过去
  await showing(24)
  await page.keyboard.press('s')
  await showing(25)
  await page.keyboard.press('s') // 全部的最后一张：留在它上面
  await expect(zoom(page)).toContainText('没改')
  await expect(zoom(page).getByRole('button', { name: '下一张' })).toBeDisabled()
  await page.keyboard.press('Escape')
  await expect(zoom(page)).toHaveCount(0)
  await expect(left(page)).toHaveText('还有 21 张没处理，共 26 张')
  await page.keyboard.press('a') // 没在放大看：不管用
  expect(detects).toEqual([]) // 标注页藏着，它的 A（让模型标这一张）也没有跟着响应
})

/** 在标注页上把那个多标的小框删掉。 */
async function removeSmallHead(page: Page) {
  await expect(boxes(page)).toHaveCount(2)
  await pointAt(page, 0.2, 0.2)
  await page.mouse.down()
  await page.mouse.up()
  await page.keyboard.press('Delete')
  await expect(boxes(page)).toHaveCount(1)
}

test('去标注页改一张再回来：还在原来那一张，写着已经对得上；质检页改过的，标注页看到的也是新的', async ({ page }, info) => {
  const marks = [...Array.from({ length: 8 }, () => [HUMAN, SMALL_HEAD]), [], [HUMAN]]
  const { id } = await prepare(page, info, '来回', marks)
  await check(page, 10, '比了 10 张，9 张和模型对不上，一共 9 处')
  await page.getByLabel('只看哪个类别').selectOption({ label: 'head（8 处）' })
  await expect(cards(page)).toHaveCount(8)
  const seventh = { batch: '', name: await cards(page).nth(6).getAttribute('data-image') as string }

  // 放大看着去标注页，删掉多标的，不等它存完就回来
  await card(page, seventh).locator('.checked-picture').click()
  await expect(zoom(page).locator('.shot img')).toHaveJSProperty('complete', true)
  await look(page)
  await page.keyboard.press('e')
  await expect(page).toHaveURL(new RegExp(`annotate\\?image=.*${seventh.name}$`))
  await removeSmallHead(page)
  await button(page, '回到标注质检').click()
  await expect(zoom(page)).toContainText('标注改过了，现在和模型对得上')
  await expect(zoom(page)).toContainText('第 7 / 8 张')
  await page.keyboard.press('Escape')
  await expect(card(page, seventh)).toBeInViewport()
  await expect(cards(page)).toHaveCount(8) // 还是原来的筛选
  await expect(left(page)).toHaveText('还有 8 张没处理，共 9 张')

  // 只看没处理的：改好的那张回来就不列了，接着放大看排到它那个位置上来的
  await page.getByLabel('只看没处理的').check()
  await expect(cards(page)).toHaveCount(7)
  const next = await cards(page).nth(2).getAttribute('data-image') as string
  await cards(page).nth(1).locator('.checked-picture').click()
  await zoom(page).getByRole('button', { name: /^去标注页改这一张/ }).click()
  await removeSmallHead(page)
  await button(page, '回到标注质检').click()
  await expect(zoom(page).locator('.shot img')).toHaveAttribute('src', new RegExp(`/${next}/file$`))
  await expect(zoom(page)).toContainText('第 2 / 6 张')
  await page.keyboard.press('Escape')
  await page.getByLabel('只看没处理的').uncheck()
  await expect(cards(page)).toHaveCount(8)

  // 点卡片上的去标注页，什么也没改，用浏览器的后退回来
  const first = { batch: '', name: await cards(page).first().getAttribute('data-image') as string }
  await card(page, first).getByRole('button', { name: '去标注页改这一张' }).click()
  await expect(boxes(page)).toHaveCount(2)
  await page.goBack()
  await expect(card(page, first)).toBeInViewport()
  await expect(zoom(page)).toHaveCount(0)
  // 在这里按模型改。标注页一直开着这一张：过去看到的是改过的，接着改也存得上
  await card(page, first).getByRole('button', { name: '删掉' }).click()
  await expect(card(page, first)).toContainText('已删掉')
  await page.getByRole('link', { name: '标注', exact: true }).click()
  await expect(page).toHaveURL(new RegExp(`annotate\\?image=.*${first.name}$`))
  await expect(button(page, '回到标注质检')).toHaveCount(0) // 不是从质检页过来改一张的
  await expect(boxes(page)).toHaveCount(1)
  await drawBox(page, [0.55, 0.55], [0.6, 0.6])
  await expect(boxes(page)).toHaveCount(2)
  await saved(page)
  await expect(page.locator('.canvas-alerts')).toHaveCount(0)
  const { images } = await (await page.request.get(`/api/projects/${id}/images`)).json() as { images: Ref[] }
  expect((await labels(page, id, images.find(image => image.name === first.name)!)).classes).toHaveLength(2)
})
