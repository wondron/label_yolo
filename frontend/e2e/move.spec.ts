import { expect, test, type Page } from '@playwright/test'
import { VIDEO, addStripes, boxes, drawBox, imageFolder, login, openProject, saved, uploadFolder } from './helpers'

test.beforeEach(async ({ page }) => { await login(page) })

/** 同一秒里建的几批按名字排：取的名字要让它一直排在最前面。 */
const FIRST = '一批照片'

const dialog = (page: Page) => page.locator('dialog[open]')
const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true })
const rows = (page: Page) => page.locator('.row')
const place = (page: Page) => page.locator('.progress-place')
const status = (page: Page) => page.locator('.work-foot .status')

async function openAnnotate(page: Page) {
  await page.getByRole('link', { name: '标注', exact: true }).click()
  await expect(page.locator('.toolbar .tool').first()).toBeEnabled()
}

/** 正在看的是哪张：「批次/图片名」。 */
const openImage = (page: Page) => new URLSearchParams(new URL(page.url()).hash.split('?')[1]).get('image')!

/** 直接问后端：这张图现在在哪一批，标成什么样。 */
async function find(page: Page, id: string, name: string) {
  const project = `/api/projects/${id}`
  const { batches } = await (await page.request.get(`${project}/batches`)).json() as { batches: { key: string; name: string }[] }
  const { images } = await (await page.request.get(`${project}/images`)).json() as { images: { batch: string; name: string }[] }
  const places = images.filter(image => image.name === name)
  expect(places).toHaveLength(1)
  const [{ batch }] = places
  const annotation = await (await page.request.get(`${project}/images/${batch}/${name}/annotation`)).json() as { status: string; boxes: object[] }
  return { batch: batches.find(entry => entry.key === batch)?.name, status: annotation.status, boxes: annotation.boxes.length }
}

test('筛出一批，挑几张挪到新建的一批：刚画的框先存好，标注跟着走，张数都对', async ({ page }, info) => {
  const id = await openProject(page, '挪图片', ['human', 'head'])
  await uploadFolder(page, imageFolder(info, FIRST, 6), 6)
  await uploadFolder(page, imageFolder(info, '别的', 2), 2)
  await openAnnotate(page)
  await page.getByLabel('只看哪一批').selectOption({ label: `${FIRST}（6）` })
  await rows(page).nth(1).click()
  await expect(place(page)).toHaveText('2 / 6')
  await expect(page.locator('.toolbar .tool').first()).toBeEnabled()
  const [, name] = openImage(page).split('/')

  await button(page, '选择').click()
  await rows(page).nth(1).click()
  await rows(page).nth(3).click({ modifiers: ['Shift'] })
  await expect(page.getByText('已选 3 张')).toBeVisible()
  // 画完马上就去挪，这时还没存。存得又慢：要等它存完再挪，不然这个框会留在原来那一批
  await page.route('**/annotation', async route => {
    if (route.request().method() === 'PUT') await page.waitForTimeout(800)
    await route.continue()
  })
  await drawBox(page, [0.3, 0.3], [0.6, 0.7])
  await button(page, '挪到另一批').click()
  await expect(dialog(page).getByRole('heading')).toHaveText('把 3 张图片挪到另一批')
  await expect(dialog(page).getByRole('radio', { name: FIRST })).toBeDisabled()
  await expect(dialog(page).getByText('选中的都在这一批')).toBeVisible()
  await expect(dialog(page).getByText('视频抽的帧')).toHaveCount(0)
  await dialog(page).getByLabel('新一批的名字').fill('挑出来的')
  await button(page, '挪过去').click()
  await expect(dialog(page)).toHaveCount(0)

  await expect(status(page)).toHaveText('挪了 3 张到「挑出来的」')
  await expect(place(page)).toHaveText('2 / 3') // 正在看的那张也挪走了：接着看原来那一批里的下一张
  await expect(boxes(page)).toHaveCount(0)
  await saved(page)
  await expect(rows(page)).toHaveCount(3)
  await expect(page.getByLabel('只看哪一批').locator('option')).toHaveText(['全部 3 批', `${FIRST}（3）`, '别的（2）', '挑出来的（3）'])
  expect(await find(page, id, name)).toEqual({ batch: '挑出来的', status: 'done', boxes: 1 })

  await page.getByLabel('只看哪一批').selectOption({ label: '挑出来的（3）' })
  await expect(place(page)).toHaveText('1 / 3')
  await expect(boxes(page)).toHaveCount(1)
  await expect(page.locator('.chip')).toHaveText(['全部3', '未标2', '已标1', '跳过0'])
  await page.getByRole('link', { name: '图片' }).click()
  await expect(page.locator('.batches .counts-text')).toHaveText([/已标 1 \/ 3/, /已标 0 \/ 2/, /已标 0 \/ 3/])
})

test('没挪成：说清楚为什么，勾选和没存上的改动都还在；好了再点一次就行', async ({ page }, info) => {
  const id = await openProject(page, '没挪成', ['human'])
  await uploadFolder(page, imageFolder(info, FIRST, 3), 3)
  await uploadFolder(page, imageFolder(info, '别的', 1), 1)
  await openAnnotate(page)
  await page.getByLabel('只看哪一批').selectOption({ label: `${FIRST}（3）` })
  const [, name] = openImage(page).split('/')
  let writable = false
  await page.route('**/annotation', route => writable || route.request().method() === 'GET' ? route.continue() : route.abort())
  await drawBox(page, [0.3, 0.3], [0.6, 0.7])
  await expect(page.locator('.save')).toHaveText('没存上')

  await button(page, '选择').click()
  await button(page, '全选').click()
  await button(page, '挪到另一批').click()
  await dialog(page).getByLabel('新一批的名字').fill('挑出来的')
  await button(page, '挪过去').click()
  await expect(dialog(page).getByRole('alert')).toContainText('正在看的这张有改动没存上，所以一张也没有挪')
  await expect(dialog(page).getByRole('radio')).toHaveCount(3) // 新建一批，和原来的两批：没有留下一个空的
  await button(page, '取消').click()
  await expect(page.getByText('已选 3 张')).toBeVisible()
  await expect(boxes(page)).toHaveCount(1)
  expect(await find(page, id, name)).toEqual({ batch: FIRST, status: 'pending', boxes: 0 })

  writable = true
  await page.route('**/images/move', route => route.fulfill({ status: 409, json: { error: 'BATCH_BUSY', detail: '这批图片正在自动标注，请等它做完，或者先停止' } }), { times: 1 })
  const batchList = `**/api/projects/${id}/batches`
  await page.route(batchList, route => route.request().method() === 'GET' ? route.abort() : route.continue()) // 列表也没读回来
  await button(page, '挪到另一批').click()
  await dialog(page).getByLabel('新一批的名字').fill('挑出来的')
  await button(page, '挪过去').click()
  await expect(dialog(page).getByRole('alert')).toContainText('这批图片正在自动标注，请等它做完，或者先停止')
  await expect(dialog(page).getByRole('radio', { name: /^挑出来的/ })).toBeChecked() // 已经建好了：再点一次不会又建一批
  await page.unroute(batchList)
  await page.route('**/images/move', async route => { // 过去了一张，磁盘就满了
    const { images, to } = route.request().postDataJSON() as { images: object[]; to: string }
    await page.request.post(route.request().url(), { data: { images: images.slice(1, 2), to } })
    await route.fulfill({ status: 500, json: { error: 'STORAGE_ERROR', detail: '磁盘满了' } })
  }, { times: 1 })
  await button(page, '挪过去').click()
  await expect(dialog(page).getByRole('alert')).toHaveText('挪动没成功：磁盘满了。已经挪过去 1 张，再点一次接着挪剩下的')
  await button(page, '挪过去').click()
  await expect(status(page)).toHaveText('挪了 2 张到「挑出来的」；1 张本来就在那里')
  await expect(page.getByText('已选 0 张')).toBeVisible()
  await expect(page.getByLabel('只看哪一批').locator('option')).toHaveText(['全部 3 批', `${FIRST}（0）`, '别的（1）', '挑出来的（3）'])
  await expect(place(page)).toHaveText('1 / 1') // 筛出来的都挪走了，没有下一张：还看着它
  await expect(page.locator('.toolbar-name small')).toHaveText('挑出来的')
  await expect(boxes(page)).toHaveCount(1)
  expect(await find(page, id, name)).toEqual({ batch: '挑出来的', status: 'done', boxes: 1 })
})

test('视频的帧挪走以后看得出是哪段视频的，再传一次视频也不会抽回来', async ({ page }) => {
  await openProject(page, '挪帧', ['human'])
  const upload = async (result: string) => {
    await page.getByLabel('选择视频').setInputFiles(VIDEO)
    await expect(page.locator('.toast', { hasText: result })).toBeVisible()
  }
  await upload('新增 5 帧')
  await openAnnotate(page)
  await expect(rows(page)).toHaveCount(5)
  await button(page, '选择').click()
  await rows(page).nth(1).click()
  await rows(page).nth(2).click()
  await button(page, '挪到另一批').click()
  await expect(dialog(page).getByText('验证的分数会虚高')).toBeVisible()
  await dialog(page).getByLabel('新一批的名字').fill('挑出来的')
  await page.keyboard.press('Enter')
  await expect(status(page)).toHaveText('挪了 2 张到「挑出来的」')
  await expect(rows(page).locator('.visually-hidden')).toHaveText(['第 0 帧', '第 30 帧', '第 40 帧', 'clip 第 10 帧', 'clip 第 20 帧'])

  await page.getByRole('link', { name: '图片' }).click()
  await upload('另外 2 帧已经在别的批次里，没有再抽')
  await expect(page.locator('.batches .counts-text')).toHaveText([/已标 0 \/ 2/, /已标 0 \/ 3/])
})

test('正在标的图被别的窗口挪走了：没存的改动存到它现在的地方', async ({ page }, info) => {
  const id = await openProject(page, '两个窗口', ['human'])
  await uploadFolder(page, imageFolder(info, FIRST, 2), 2)
  await openAnnotate(page)
  const [first, name] = openImage(page).split('/')
  const { key: second } = await (await page.request.post(`/api/projects/${id}/batches`, { data: { name: '那边' } })).json() as { key: string }
  const moveAway = async (batch: string, to: string) => {
    const response = await page.request.post(`/api/projects/${id}/images/move`, { data: { images: [{ batch, name }], to } })
    expect(await response.json()).toEqual({ moved: 1 })
  }
  /** 从这时起，这种请求都慢半秒。 */
  const slow = (url: string, method: string) => page.route(url, async route => {
    if (route.request().method() === method) await page.waitForTimeout(500)
    await route.continue()
  })

  await moveAway(first, second)
  await drawBox(page, [0.3, 0.3], [0.6, 0.7])
  await expect(page.locator('.save')).toHaveText('没存上')
  await expect(page.getByText('没有这张图片，可能已被删除，或者挪到别的批次去了')).toBeVisible()
  await slow('**/annotation', 'PUT') // 往原来的地方存的那次还没回话，已经知道它在别处了
  await button(page, '再试一次').click()
  await saved(page)
  await expect(page.locator('.toolbar-name small')).toHaveText('那边')
  await expect(boxes(page)).toHaveCount(1)
  expect(openImage(page)).toBe(`${second}/${name}`)
  expect(await find(page, id, name)).toEqual({ batch: '那边', status: 'done', boxes: 1 })

  await page.unrouteAll()
  await moveAway(second, first)
  await page.keyboard.press('Control+z') // 撤销也还在
  await expect(boxes(page)).toHaveCount(0)
  await expect(page.locator('.save')).toHaveText('没存上')
  await slow('**/images', 'GET') // 反过来：又没存上，过一会儿才知道它在哪儿
  await button(page, '再试一次').click()
  await saved(page)
  await expect(page.locator('.toolbar-name small')).toHaveText(FIRST)
  expect(await find(page, id, name)).toEqual({ batch: FIRST, status: 'pending', boxes: 0 })
})

test('只用键盘也能挪', async ({ page }, info) => {
  await openProject(page, '键盘', ['human'])
  await uploadFolder(page, imageFolder(info, FIRST, 4), 4)
  await openAnnotate(page)
  const press = async (...keys: string[]) => { for (const key of keys) await page.keyboard.press(key) }
  await button(page, '选择').focus()
  await press('Enter')
  await expect(button(page, '完成')).toBeFocused()
  await press('Tab', 'Tab', 'Tab', 'Space', 'Tab', 'Space')
  await expect(page.getByText('已选 2 张')).toBeVisible()
  await press('Shift+Tab', 'Shift+Tab', 'Shift+Tab')
  await expect(button(page, '挪到另一批')).toBeFocused()
  await press('Enter')
  await expect(dialog(page).getByLabel('新一批的名字')).toBeFocused()
  await page.keyboard.type('挑出来的')
  await press('Enter')
  await expect(status(page)).toHaveText('挪了 2 张到「挑出来的」')
  await expect(button(page, '挪到另一批')).toBeFocused()

  // 接着把全部都挪过去：上次挪到的那一批已经选好了，回车就行
  await press('Shift+Tab', 'Shift+Tab')
  await expect(button(page, '全选')).toBeFocused()
  await press('Enter')
  await expect(page.getByText('已选 4 张')).toBeVisible()
  await press('Tab', 'Tab', 'Enter')
  await expect(dialog(page).getByRole('radio', { name: /^挑出来的/ })).toBeFocused()
  await expect(dialog(page).getByRole('radio', { name: /^挑出来的/ })).toBeChecked()
  await press('Enter')
  await expect(status(page)).toHaveText('挪了 2 张到「挑出来的」；2 张本来就在那里')
  await expect(page.getByText('已选 0 张')).toBeVisible()
  await press('Shift+Tab', 'Enter')
  await expect(button(page, '选择')).toBeFocused()
})

test('传上来的全是已经有的图片，刚建的那一批里却有人挪进来一张：那一批不能收走', async ({ page }, info) => {
  const id = await openProject(page, '收走空批次', ['human'])
  const project = `/api/projects/${id}`
  const folder = imageFolder(info, FIRST, 2)
  await uploadFolder(page, folder, 2)
  const places = async () => {
    const { images } = await (await page.request.get(`${project}/images`)).json() as { images: { batch: string; name: string }[] }
    return images.map(({ batch, name }) => ({ batch, name }))
  }
  const [one] = await places()
  let to = ''
  await page.route('**/batches/*/images?*', async route => { // 正在传，别的窗口往这一批里挪了一张
    to = decodeURIComponent(/batches\/([^/]+)\/images/.exec(route.request().url())![1])
    await page.request.post(`${project}/images/move`, { data: { images: [one], to } })
    await route.continue()
  })
  await page.getByLabel('选择文件夹').setInputFiles(folder)
  await expect(page.getByText('传完了，2 / 2 张，2 张已经有了')).toBeVisible()
  await expect(page.locator('.batches > li')).toHaveCount(2)
  const now = await places()
  expect(now).toHaveLength(2)
  expect(now).toContainEqual({ batch: to, name: one.name })
})

test('分类器页开着的时候，图片在别的窗口里挪了：每一批的框数跟着变', async ({ page }) => {
  const id = await openProject(page, '挪了再数', ['human', 'back'])
  const project = `/api/projects/${id}`
  await page.request.post(`${project}/classifiers`, { data: { base_class: 0, picked_class: 1 } })
  await addStripes(page, id, FIRST, 4, [0, 1])
  await page.reload()
  await page.getByRole('link', { name: '分类器' }).click()
  const counted = page.locator('.count-table tbody tr')
  await expect(counted).toHaveText([/^一批照片\s*10 \/ 10\s*10 \/ 10$/])

  const { images } = await (await page.request.get(`${project}/images`)).json() as { images: { batch: string; name: string }[] }
  const { key } = await (await page.request.post(`${project}/batches`, { data: { name: '挑出来的' } })).json() as { key: string }
  const going = images.filter(image => image.name.startsWith('0_') || image.name.startsWith('1_')).map(({ batch, name }) => ({ batch, name }))
  await page.request.post(`${project}/images/move`, { data: { images: going, to: key } })
  await expect(async () => {
    await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange'))) // 回到这个窗口
    await expect(counted).toHaveText([/^一批照片\s*5 \/ 5\s*5 \/ 5$/, /^挑出来的\s*5 \/ 5\s*5 \/ 5$/], { timeout: 700 })
  }).toPass()
})
