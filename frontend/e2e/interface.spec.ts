import { expect, test, type Page } from '@playwright/test'
import { PASSWORD, addStripes, drawBox, imageFolder, login, openProject, uploadFolder } from './helpers'

test.beforeEach(async ({ page }) => { await login(page) })

const dialog = (page: Page) => page.locator('dialog[open]')
const button = (page: Page, name: string | RegExp) => page.getByRole('button', { name })

/** 装作不认识 closedby 的浏览器：点外面、连按 Esc 都得页面自己管。 */
async function forgetClosedby(page: Page) {
  await page.addInitScript(() => {
    delete (HTMLDialogElement.prototype as { closedBy?: string }).closedBy
    const set = Element.prototype.setAttribute
    Element.prototype.setAttribute = function (name, value) { if (name !== 'closedby') set.call(this, name, value) }
  })
  await page.reload()
}

test('确认删除：焦点先在取消上，顺手一个回车删不掉东西', async ({ page }, info) => {
  await openProject(page, '删一批', ['human'])
  await uploadFolder(page, imageFolder(info, '照片', 2), 2)
  await button(page, '删除「照片」').focus()
  await page.keyboard.press('Enter')
  await expect(dialog(page).getByRole('button', { name: '取消' })).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(dialog(page)).toHaveCount(0)
  await expect(button(page, '删除「照片」')).toBeFocused() // 焦点回到打开它的那个按钮
  await expect(page.locator('.batches > li')).toHaveCount(1)

  await button(page, '删除「照片」').click()
  await dialog(page).getByRole('button', { name: '删除这一批' }).click()
  await expect(page.getByRole('heading', { name: '还没有图片', exact: true })).toBeVisible()
  await expect(page.locator('main')).toBeFocused() // 那个按钮也跟着没了，从内容区接着走
})

for (const old of [false, true]) {
  const where = old ? '（不认识 closedby 的浏览器）' : ''

  test(`弹窗：没填过的点外面就关，填到一半的点歪了还在；里面又开一层时 Esc 只关上面那层${where}`, async ({ page }) => {
    if (old) await forgetClosedby(page)
    await button(page, '新建项目').click()
    await expect(dialog(page).getByLabel('名字')).toBeFocused()
    await page.mouse.click(5, 450)
    await expect(dialog(page)).toHaveCount(0)

    await button(page, '新建项目').click()
    await dialog(page).getByLabel('名字').fill('填了一半')
    await page.mouse.click(5, 450)
    await expect(dialog(page).getByLabel('名字')).toHaveValue('填了一半')
    await page.keyboard.press('Escape')
    await expect(dialog(page)).toHaveCount(0)

    await button(page, '打开已有项目').click()
    await button(page, '浏览…').click()
    await expect(dialog(page)).toHaveCount(2)
    await expect(button(page, 'old-dataset')).toBeFocused()
    await page.keyboard.press('Escape')
    await expect(dialog(page)).toHaveCount(1)
    await expect(button(page, '浏览…')).toBeFocused()
  })

  test(`正在提交时连按 Esc，弹窗不会自己没了；这时登录过期，登录完接着提交${where}`, async ({ page, context }, info) => {
    if (old) await forgetClosedby(page)
    await openProject(page, '改名', ['human'])
    await uploadFolder(page, imageFolder(info, '照片', 1), 1)
    await button(page, '给「照片」改名').click()
    await dialog(page).getByLabel('名字').fill('门口')

    let release = () => {}
    await page.route('**/batches/*', async route => { await new Promise<void>(done => { release = done }); await route.continue() }, { times: 1 })
    await context.clearCookies() // 登录过期了，页面还不知道
    await button(page, '保存').click()
    await expect(button(page, '保存')).toHaveAttribute('aria-disabled', 'true')
    await page.keyboard.press('Escape')
    await page.keyboard.press('Escape')
    await expect(dialog(page)).toHaveCount(1)
    release()

    await page.getByLabel('访问密码').fill(PASSWORD) // 盖在弹窗上面，点得到
    await button(page, '登录').click()
    await expect(dialog(page)).toHaveCount(1)
    await expect(dialog(page).getByLabel('名字')).toHaveValue('门口')
    await button(page, '保存').click()
    await expect(page.locator('.batch-name')).toHaveText('门口')
  })
}

test('弹窗关掉，焦点自动还回按钮：它的说明气泡不会自己冒出来，人来看才出来', async ({ page }, info) => {
  await openProject(page, '说明气泡', ['human'])
  await uploadFolder(page, imageFolder(info, '照片', 1), 1)
  // 封面显示出来的时候会长高，把按钮往下顶：不等它的话，鼠标刚停上去，按钮就从下面跑掉了
  await expect(page.locator('.card-cover img')).toHaveJSProperty('complete', true)
  const opener = button(page, '给「照片」改名')
  const tip = page.locator('.tip:popover-open')
  /** 等一秒，看弹着哪些。浏览器停半秒就弹，page.clock 管不到它，只能真等。 */
  const tipsAfterWait = async () => {
    await page.waitForTimeout(1000)
    return tip.allTextContents()
  }

  await opener.hover()
  expect(await tipsAfterWait()).toEqual(['改名']) // 该出来的，这样等得到：下面等不到就是真的没有
  await opener.click()
  await dialog(page).getByRole('button', { name: '取消' }).click()
  await expect(opener).toBeFocused()
  expect(await tipsAfterWait()).toEqual([])
  await opener.hover()
  await expect(tip).toHaveText('改名')

  await opener.click()
  await expect(dialog(page)).toHaveCount(1)
  await page.keyboard.press('Escape') // 鼠标没动过，弹窗没了又正好在按钮上
  await expect(opener).toBeFocused()
  expect(await tipsAfterWait()).toEqual([])
  await page.mouse.move(5, 5)
  await opener.hover()
  await expect(tip).toHaveText('改名')
  await page.mouse.move(5, 5)

  await page.keyboard.press('Shift+Tab')
  await page.keyboard.press('Tab')
  await expect(tip).toHaveText('改名')
  await page.keyboard.press('Enter')
  await expect(dialog(page)).toHaveCount(1)
  await page.keyboard.press('Escape')
  await expect(opener).toBeFocused()
  expect(await tipsAfterWait()).toEqual([])
  await page.keyboard.press('Tab')
  await page.keyboard.press('Shift+Tab')
  await expect(tip).toHaveText('改名')
})

test('输入法选字时按回车，不会把拼音存成类别名', async ({ page }) => {
  await openProject(page, '输入法', ['human'], 'classes')
  const name = page.getByLabel('类别「human」的名字')
  await name.fill("ren'ti")
  // 真的输入法在选字的那一下就是这样发的
  await name.dispatchEvent('keydown', { key: 'Enter', keyCode: 229, isComposing: true })
  await expect(name).toBeFocused()
  await name.fill('人体')
  await name.press('Enter')
  await expect(page.getByLabel('类别「人体」的名字')).toBeVisible()
})

test('提示：停在上面就不走，弹窗开着时等弹窗关了再出来', async ({ page }) => {
  await openProject(page, '提示', ['human'], 'classes')
  await page.clock.install()
  const add = async (name: string) => {
    await page.getByLabel('要加的类别，一行一个').fill(name)
    await button(page, '加类别').click()
    await expect(page.getByLabel(`类别「${name}」的名字`)).toBeVisible()
  }
  const toast = page.locator('.toast')
  await add('head')
  await toast.hover()
  await page.clock.runFor(20_000)
  await expect(toast).toBeVisible()
  await page.mouse.move(5, 5)
  await page.clock.runFor(6_000)
  await expect(toast).toHaveCount(0)

  await add('hat')
  await button(page, '项目设置').click()
  await page.clock.runFor(20_000)
  await expect(toast).toBeHidden()
  await page.keyboard.press('Escape')
  await page.clock.runFor(500)
  await expect(toast).toBeVisible()
})

test('连不上服务器：说清楚，正在看的图不动，连上了自己接着来', async ({ page }, info) => {
  await openProject(page, '断线', ['human'])
  await uploadFolder(page, imageFolder(info, '照片', 1), 1)
  await page.getByRole('link', { name: '标注', exact: true }).click()
  await expect(page.locator('.toolbar .tool').first()).toBeEnabled()
  const canvas = () => page.locator('.canvas').boundingBox()
  const before = await canvas()

  await page.keyboard.press('q') // 第一张再往前：画布下面说一句
  await expect(page.getByText('已经是第一张了')).toBeVisible()
  expect(await canvas()).toEqual(before)

  await page.route('**/api/**', route => route.abort())
  await button(page, '重新读取').click()
  await expect(page.getByText('没存的标注还在，先别关')).toBeVisible()
  await expect(page.locator('.nav-state')).toContainText('连不上')
  await drawBox(page, [0.3, 0.3], [0.6, 0.7])
  await expect(page.locator('.save')).toHaveText('没存上')
  expect(await canvas()).toEqual(before)

  await page.unroute('**/api/**')
  await expect(page.locator('.nav-state')).toContainText('服务已连接')
  await expect(page.locator('.save')).toHaveText('已保存') // 过几秒自己补存，不用人点
})

test('刚交的任务：之前发出去、晚到的那次读取不会把它从页面上抹掉', async ({ page }) => {
  const id = await openProject(page, '晚到', ['human'], 'exports')
  await addStripes(page, id, '人', 2, [0, 0])
  const held: (() => void)[] = [] // 头两次读任务的回答先压着：交之前一次，交之后一次
  await page.route('**/jobs', async route => {
    if (held.length === 2) return route.continue()
    const response = await route.fetch()
    await new Promise<void>(done => { held.push(done) })
    await route.fulfill({ response })
  })
  await page.reload()
  await expect.poll(() => held.length).toBe(1)
  await button(page, '导出 2 张').click()
  await expect.poll(() => held.length).toBe(2)

  const late = page.waitForResponse('**/jobs')
  held[0]!()
  await (await late).finished()
  await page.waitForTimeout(200) // 会抹掉的话，这时已经抹掉了
  await expect(button(page, /^正在导出/)).toBeVisible()
  held[1]!()
  await expect(page.locator('.exports > li')).toHaveCount(1)
})

test('每一页：标签上的标题跟着变，只有一个一级标题；手机上从抽屉换页，不会左右晃', async ({ page }, info) => {
  await openProject(page, '换页', ['human'])
  await uploadFolder(page, imageFolder(info, '照片', 3), 3)
  const pages = [['标注', /^标注(，|$)/], ['图片', /^图片/], ['类别', /^类别/], ['分类器', '分类器'], ['自动标注', '自动标注'], ['标注质检', '标注质检'],
    ['导出', '导出']] as const
  for (const phone of [false, true]) {
    if (phone) await page.setViewportSize({ width: 390, height: 844 })
    for (const [title, link] of pages) {
      if (phone) await button(page, '打开导航').click()
      await page.getByRole('navigation').getByRole('link', { name: link }).click()
      await expect(page).toHaveTitle(`${title} - 换页 - YOLO 标注`)
      await expect(page.getByRole('heading', { level: 1 })).toHaveText(title)
      await expect(page.getByRole('main')).toHaveCount(1)
      await expect(dialog(page)).toHaveCount(0)
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0)
    }
  }
})
