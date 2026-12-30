import { expect, test, type Page } from '@playwright/test'
import { MODEL, addStripes, login, openProject, pointAt } from './helpers'

test.beforeEach(async ({ page }) => { await login(page) })

/** 改分类器的一项设置，等后端存好了再往下走：页面上是先改过来再去存的。 */
const saved = (page: Page, act: () => Promise<void>) =>
  Promise.all([page.waitForResponse(response => response.request().method() === 'PATCH'), act()])

test('建一个分类器，训练好，自动标注时用上', async ({ page }) => {
  test.slow() // 真的训练，还要先加载 PyTorch
  const id = await openProject(page, '分类器', ['human'], 'classifiers')
  const { training_problem } = await (await page.request.get(`/api/projects/${id}/classifiers`)).json() as { training_problem: string | null }
  test.skip(training_problem !== null, `这里训练不了：${training_problem}`)

  await expect(page.getByRole('heading', { name: '还没有分类器' })).toBeVisible()
  await page.getByRole('button', { name: '新建分类器' }).click()
  const dialog = page.locator('dialog[open]')
  await dialog.getByLabel('从哪个类别里挑').selectOption({ label: 'human' })
  await dialog.getByLabel('挑出来算哪个类别').selectOption({ label: '加一个新类别…' })
  await dialog.getByLabel('新类别的名字').fill('back')
  await dialog.getByRole('button', { name: '新建分类器' }).click()
  await expect(page.locator('.classifiers > li')).toContainText('还没有训练')
  await expect(page.getByRole('heading', { name: '还没有标好的图片' })).toBeVisible()

  await addStripes(page, id, '标好的', 10, [0, 1])
  await addStripes(page, id, '没标过的', 2)
  await page.reload()
  const total = page.getByRole('row', { name: /^勾上的一共/ })
  const start = page.getByRole('button', { name: '开始训练' })
  await expect(total).toHaveText(/25 \/ 25\s*25 \/ 25$/)
  await page.getByLabel('最小边').fill('150') // 只剩每张那个 200 像素的框够大
  await expect(total.getByText('还差 15 个')).toHaveCount(2)
  await expect(start).toBeDisabled()
  await page.getByLabel('最小边').fill('90')
  await start.click()

  await expect(page.getByRole('heading', { name: '检验结果' })).toBeVisible({ timeout: 90_000 })
  await expect(page.getByText('训练用了 8 张图片，里面有「human」20 个框、「back」20 个。下面是拿另外 2 张没参加训练的检验出来的。')).toBeVisible()
  await expect(page.getByRole('radio', { name: /^0\.5/ })).toBeChecked()
  await saved(page, () => page.getByRole('row', { name: /^0\.6/ }).click()) // 点一行就换成那个阈值
  await expect(page.getByText(/训练好的，阈值 0\.6，最小边 90 像素$/)).toBeVisible()
  await page.reload()
  await expect(page.getByRole('radio', { name: /^0\.6/ })).toBeChecked()

  const use = page.getByRole('checkbox', { name: /^自动标注时用它/ })
  await saved(page, () => use.uncheck())
  await page.getByRole('link', { name: '自动标注' }).click()
  await page.getByLabel('模型文件').setInputFiles(MODEL) // 每张图标一个占满整张的 human
  await expect(page.getByLabel('模型的「human」对应')).toHaveValue('0')
  await expect(page.getByText('模型不会标「back」')).toBeVisible()
  await page.getByRole('link', { name: '分类器' }).click()
  await saved(page, () => use.check())
  await page.getByRole('link', { name: '自动标注' }).click()
  await expect(page.getByText('标成「human」或「back」的框，短边不小于 90 像素的，会由分类器再分成这两类。')).toBeVisible()
  await expect(page.getByText('模型不会标')).toHaveCount(0) // 还是没有哪一行选了 back，可是分类器挑得出来
  await page.getByRole('button', { name: '开始标 2 张' }).click()
  await expect(page.getByText('自动标注完成：看了 2 张，在 2 张里标出 2 个框，分类器挑出 1 个「back」，等你确认')).toBeVisible({ timeout: 60_000 })

  await page.getByRole('button', { name: '一张张看' }).click()
  await pointAt(page, 0.5, 0.5) // 框占满整张图：停在上面才写着是哪个类别
  await expect(page.locator('.canvas-label')).toContainText('human') // 横条纹的
  await page.keyboard.press('w')
  await expect(page.locator('.canvas-label')).toContainText('back') // 竖条纹的
})

test('导出时把两个类别并成一个，不想并的可以不勾', async ({ page }) => {
  const id = await openProject(page, '合并', ['human', 'back', 'hat'])
  await page.request.post(`/api/projects/${id}/classifiers`, { data: { base_class: 0, picked_class: 1 } }) // 没训练过的也算
  await addStripes(page, id, '人', 4, [0, 1])
  await addStripes(page, id, '帽子', 2, [2, 2])
  await page.goto(`/#/p/${id}/exports`)
  await page.reload()

  const merge = page.getByLabel('把「back」并进「human」')
  await expect(merge).toBeChecked()
  await page.getByRole('button', { name: '导出 6 张' }).click()
  const latest = page.locator('.exports > li').first()
  await expect(latest.locator('thead th')).toHaveText(['', '图片', '没有目标的', 'human', 'hat'])
  await expect(latest.getByText('导出时「back」并进了「human」。')).toBeVisible()

  await merge.uncheck()
  await page.getByRole('button', { name: '导出 6 张' }).click()
  await expect(page.locator('.exports > li')).toHaveCount(2)
  await expect(latest.locator('thead th')).toHaveText(['', '图片', '没有目标的', 'human', 'back', 'hat'])
  await expect(latest.getByText('并进了')).toHaveCount(0)
})

test('删类别：有分类器用到它的，先说清楚分类器会一起删掉', async ({ page }) => {
  const id = await openProject(page, '删类别', ['human', 'back', 'hat'], 'classes')
  await page.request.post(`/api/projects/${id}/classifiers`, { data: { base_class: 0, picked_class: 1 } })
  await page.getByRole('button', { name: '删除「hat」' }).click() // 没有分类器用到它：直接删
  await expect(page.getByLabel('类别「hat」的名字')).toHaveCount(0)

  await page.getByRole('button', { name: '删除「back」' }).click()
  const dialog = page.locator('dialog[open]')
  await expect(dialog.getByText('从「human」里挑「back」')).toBeVisible()
  await expect(dialog.getByText('这个分类器会一起删掉')).toBeVisible()
  await dialog.getByRole('button', { name: '连分类器一起删' }).click()
  await expect(page.getByLabel('类别「back」的名字')).toHaveCount(0)
  await page.getByRole('link', { name: '分类器' }).click()
  await expect(page.getByRole('heading', { name: '还没有分类器' })).toBeVisible()
})
