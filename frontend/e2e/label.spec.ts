import { expect, test } from '@playwright/test'
import { MODEL, addStripes, annotate, boxes, drawBox, imageFolder, login, openProject, pointAt, saved, uploadFolder } from './helpers'

test.beforeEach(async ({ page }) => { await login(page) })

test('新建项目，上传一整个文件夹，重复的不再存', async ({ page }, info) => {
  await page.getByRole('button', { name: '新建项目' }).click()
  await page.getByLabel('名字').fill('行人')
  await page.getByLabel('标签文件').setInputFiles({ name: 'human.txt', mimeType: 'text/plain', buffer: Buffer.from('human\r\nhead') })
  await page.locator('dialog').getByRole('button', { name: '新建项目' }).click()
  const folder = imageFolder(info, '本地照片', 5)
  await uploadFolder(page, folder, 5)
  await expect(page.locator('.batches > li')).toHaveCount(1)
  await expect(page.locator('.batch-name b')).toHaveText('本地照片')
  await page.getByLabel('选择文件夹').setInputFiles(folder)
  await expect(page.getByText('5 张已经有了')).toBeVisible()
  await expect(page.locator('.batches > li')).toHaveCount(1) // 没有多出一个空批次
})

test('画框、改类别、撤销，自动存好，刷新后还在', async ({ page }, info) => {
  const id = await openProject(page, '画框', ['human', 'head'])
  await uploadFolder(page, imageFolder(info, '照片', 2), 2)
  await page.getByRole('link', { name: '标注', exact: true }).click()
  await expect(page.locator('.progress-place')).toHaveText('1 / 2')
  await expect(page.locator('.toolbar .tool').first()).toBeEnabled()

  await drawBox(page, [0.3, 0.3], [0.6, 0.7])
  await expect(boxes(page)).toHaveCount(1)
  await page.keyboard.press('2') // 画好的框是选中的：改成 head
  await expect(page.locator('.canvas-label')).toHaveText('head')
  await page.keyboard.press('Control+z')
  await expect(page.locator('.canvas-label')).toHaveText('human')
  await page.keyboard.press('Control+y')
  await saved(page)

  const image = new URL(page.url()).hash.split('image=')[1]
  const [batch, name] = decodeURIComponent(image).split('/')
  const annotation = await (await page.request.get(`/api/projects/${id}/images/${batch}/${name}/annotation`)).json()
  expect(annotation.status).toBe('done')
  expect(annotation.boxes.map((box: { class_id: number }) => box.class_id)).toEqual([1])

  await page.reload()
  await expect(boxes(page)).toHaveCount(1)
  await expect(page.locator('.progress-place')).toHaveText('1 / 2')

  await page.keyboard.press('w')
  await expect(page.locator('.progress-place')).toHaveText('2 / 2')
  await expect(boxes(page)).toHaveCount(0)
  await page.keyboard.press('c') // 把上一张的框复制过来
  await expect(boxes(page)).toHaveCount(1)
  await saved(page)
  await expect(page.locator('.chip.is-done small')).toHaveText('2')
})

test('框上的字：平时不写，鼠标停在哪个框上写哪个的，选中的一直写着', async ({ page }) => {
  const id = await openProject(page, '框上的字', ['human', 'head'])
  await addStripes(page, id, '两张', 2)
  const { images: [first, second] } = await (await page.request.get(`/api/projects/${id}/images`)).json() as { images: { batch: string; name: string }[] }
  const human = { class_id: 0, x1: 0.1, y1: 0.2, x2: 0.55, y2: 0.8 }
  const head = { class_id: 1, x1: 0.45, y1: 0.2, x2: 0.9, y2: 0.6 } // 和 human 挨着，压住它一条
  await annotate(page, id, first, 'done', [human, head])
  await annotate(page, id, second, 'suggested', [{ ...human, confidence: 0.91 }, { ...head, x1: 0.96, x2: 1, confidence: 0.47 }])
  await page.goto(`/#/p/${id}/annotate?image=${first.batch}/${first.name}`)
  await page.reload()
  const labels = page.locator('.canvas-label')
  const highlighted = page.locator('.canvas-surface rect.is-hovered')
  await expect(boxes(page)).toHaveCount(2)
  await expect(labels).toHaveCount(0)

  await pointAt(page, 0.2, 0.4)
  await expect(labels).toHaveText(['human'])
  await expect(highlighted).toHaveCount(1)
  await pointAt(page, 0.7, 0.4)
  await expect(labels).toHaveText(['head'])
  await pointAt(page, 0.05, 0.05) // 没有框的地方
  await expect(labels).toHaveCount(0)
  await expect(highlighted).toHaveCount(0)
  await pointAt(page, 0.2, 0.4)
  await expect(labels).toHaveText(['human'])
  await page.mouse.move(5, 5) // 画布外面
  await expect(labels).toHaveCount(0)

  await pointAt(page, 0.2, 0.4)
  await expect(labels).toHaveText(['human'])
  await pointAt(page, 0.5, 0.4) // 两个框压着的地方：写着哪个，点一下选中的就是哪个
  await expect(labels).toHaveText(['head'])
  await page.mouse.down()
  await page.mouse.up()
  await pointAt(page, 0.2, 0.4)
  await expect(labels).toHaveText(['head', 'human'])
  await page.keyboard.down('h') // 暂时不显示框
  await expect(labels).toHaveCount(0)
  await page.keyboard.up('h')
  await expect(labels).toHaveText(['head', 'human'])
  await pointAt(page, 0.05, 0.05)
  await expect(labels).toHaveText(['head'])

  await page.keyboard.press('Escape') // 取消选中
  await expect(labels).toHaveCount(0)
  await page.keyboard.press('2')
  await page.mouse.down()
  await pointAt(page, 0.5, 0.75) // 正在画一个 head，比 human 还大，鼠标到了 human 上：只写手上这个的
  await expect(labels).toHaveText(['head'])
  await page.keyboard.press('Escape') // 不画了
  await expect(labels).toHaveText(['human'])
  await page.mouse.up()

  await page.keyboard.press('w') // 下一张是模型标的，等确认。鼠标没动，也写上
  await expect(labels).toHaveText(['human 91%'])
  await pointAt(page, 0.98, 0.4) // 框贴着图片右边，字放不下：往左挪，不切掉
  await expect(labels).toHaveText(['head 47%'])
  await expect(labels).toBeInViewport({ ratio: 0.9 })
  await pointAt(page, 0.2, 0.4)
  await page.mouse.wheel(0, -2000)
  await page.mouse.wheel(0, -2000)
  const canvas = (await page.locator('.canvas-surface').boundingBox())!
  await expect.poll(async () => (await boxes(page).first().boundingBox())!.x).toBeLessThan(canvas.x - 50) // 放大到框的左边在画面外
  await expect(labels).toHaveText(['human 91%'])
  await expect(labels).toBeInViewport({ ratio: 0.9 })
})

test('模型先标一遍，人确认过的才导出', async ({ page }, info) => {
  test.slow()
  const id = await openProject(page, '模型', ['head', 'human'])
  await uploadFolder(page, imageFolder(info, '照片', 4), 4)
  await page.getByRole('link', { name: '自动标注' }).click()
  await page.getByLabel('模型文件').setInputFiles(MODEL)
  await expect(page.getByLabel('模型的「human」对应')).toHaveValue('1') // 同名的自己对上，编号可以不一样
  await expect(page.getByLabel('模型的「green」对应')).toHaveValue('')
  await expect(page.getByText('模型不会标「head」')).toBeVisible()

  // 正在选的时候，别人给项目加了类别：这里跟着有，选好的不动
  await page.getByLabel('模型的「green」对应').selectOption({ label: 'head' })
  await expect(page.getByText('模型不会标')).toHaveCount(0)
  await page.request.post(`/api/projects/${id}/classes`, { data: { names: ['blue'] } })
  await expect(async () => {
    await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange'))) // 回到这个窗口
    await expect(page.getByLabel('模型的「blue」对应')).toHaveValue('2', { timeout: 300 })
  }).toPass()
  await expect(page.getByLabel('模型的「green」对应')).toHaveValue('0')
  await page.reload() // 选了就记住了，不用等开始标
  await expect(page.getByLabel('模型的「green」对应')).toHaveValue('0')
  await expect(page.getByLabel('模型的「blue」对应')).toHaveValue('2')

  await page.getByRole('button', { name: '开始标 4 张' }).click()
  // 一次只跑一个模型：可能排在别的测试训练的分类器后面
  await expect(page.getByText('自动标注完成：看了 4 张，在 4 张里标出 4 个框，等你确认')).toBeVisible({ timeout: 60_000 })

  await page.getByRole('button', { name: '一张张看' }).click()
  await pointAt(page, 0.5, 0.5) // 框占满整张图：换到下一张，鼠标也还停在框上
  await expect(page.locator('.canvas-label')).toContainText('human')
  for (const place of ['2 / 4', '3 / 4']) {
    await page.waitForTimeout(300) // 刚显示出来的四分之一秒里按 S 不算，免得连按两下
    await page.keyboard.press('s')
    await expect(page.locator('.progress-place')).toHaveText(place)
    await expect(page.locator('.canvas-label')).toContainText('human')
  }
  await expect(page.locator('.nav .badge')).toHaveText('2')

  await page.getByRole('link', { name: '导出' }).click()
  await expect(page.getByText('还有 2 张模型标的等你确认，这次不会导出')).toBeVisible()
  await page.getByRole('button', { name: '导出 2 张' }).click()
  await expect(page.getByText('导出完成：训练 1 张，验证 1 张')).toBeVisible()
  const [download] = await Promise.all([page.waitForEvent('download'), page.getByRole('link', { name: '下载 zip' }).click()])
  expect(download.suggestedFilename()).toMatch(/^模型_\d{8}_\d{6}\.zip$/)
})

test('服务器上已有的数据集：一层层选文件夹，标注一起进来', async ({ page }) => {
  await openProject(page, '服务器', ['human'])
  await page.getByRole('button', { name: '浏览…' }).click()
  const picker = page.locator('dialog')
  await expect(picker.locator('.picker-place code')).toHaveText(/shared$/) // 只开放了一个文件夹，直接从它里面开始
  await expect(picker.getByRole('button', { name: '上一层' })).toBeDisabled()
  await picker.getByRole('button', { name: 'old-dataset' }).click()
  await expect(picker.locator('.picker-place code')).toHaveText(/old-dataset$/)
  await expect(picker.getByRole('button', { name: '上一层' })).toBeEnabled()
  await picker.getByRole('button', { name: '用这个文件夹' }).click()
  await page.getByRole('button', { name: '导入', exact: true }).click()
  await expect(page.getByText('从文件夹导入完成：导入 3 张图片，3 张带标注；新加了类别：hat')).toBeVisible()
  await page.locator('.batches').getByRole('button', { name: /^标注「/ }).click()
  await expect(boxes(page)).toHaveCount(1)
  await expect(page.locator('.classes')).toContainText('hat') // 刚加的类别不用刷新页面就有

  await page.getByRole('link', { name: '图片' }).click()
  await page.getByLabel('服务器上的文件夹').fill(process.platform === 'win32' ? 'C:\\Windows' : '/etc')
  await page.getByRole('button', { name: '导入', exact: true }).click()
  await expect(page.getByText('没有开放这个位置')).toBeVisible()
})

test('两个窗口改同一张：后存的收到提示，不会盖掉先存的', async ({ page, context }, info) => {
  await openProject(page, '冲突', ['human'])
  await uploadFolder(page, imageFolder(info, '照片', 1), 1)
  await page.getByRole('link', { name: '标注', exact: true }).click()
  await expect(page.locator('.toolbar .tool').first()).toBeEnabled()
  const other = await context.newPage()
  await other.goto(page.url())
  await expect(other.locator('.toolbar .tool').first()).toBeEnabled()

  await drawBox(page, [0.2, 0.2], [0.4, 0.5])
  await saved(page)
  await drawBox(other, [0.5, 0.5], [0.8, 0.8])
  await expect(other.getByText('已经在别的窗口或工具里改过了')).toBeVisible()
  await other.getByRole('button', { name: /重新加载/ }).click()
  await expect(boxes(other)).toHaveCount(1)
  await drawBox(other, [0.5, 0.5], [0.8, 0.8])
  await saved(other)
  await expect(boxes(other)).toHaveCount(2)
})

test('上传到一半断了，能接着传，一张不少也不重复', async ({ page }, info) => {
  const id = await openProject(page, '断网', ['human'])
  let sent = 0
  await page.route('**/batches/*/images?*', route => ++sent > 6 ? route.abort() : route.continue())
  await page.getByLabel('选择文件夹').setInputFiles(imageFolder(info, '照片', 12))
  await expect(page.getByRole('button', { name: '接着传' })).toBeVisible()
  await page.unroute('**/batches/*/images?*')
  await page.getByRole('button', { name: '接着传' }).click()
  await expect(page.getByText('传完了，12 / 12 张')).toBeVisible()
  const { images } = await (await page.request.get(`/api/projects/${id}/images`)).json()
  expect(images).toHaveLength(12)
})
