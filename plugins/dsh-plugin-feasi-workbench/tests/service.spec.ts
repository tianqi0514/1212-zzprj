import { test, expect } from '@playwright/test'
import { Service, navigate, initialLedger } from './local-service'
const service = new Service()
test.beforeEach(async () => {
  await service.start()
})
test.afterEach(async () => {
  await service.close()
  service.origin = ''
  service.home = ''
})
test('本地项目 · 从空库取证、共编、断网恢复、重启、回看原件并切换项目', async ({ page, context }) => {
  test.setTimeout(55000)
  page.setDefaultTimeout(6000)
  const errors: string[] = []
  page.on('pageerror', (e) => errors.push(e.message))
  await service.create(page)
  await initialLedger(page)
  const editor = page.getByRole('textbox', { name: '报告正文' })
  await expect(editor).toContainText('1,800 个')
  await expect(editor).toContainText('15.56 ㎡/生')
  await editor.click()
  await page.keyboard.press('ControlOrMeta+End')
  await page.keyboard.press('Enter')
  await page.keyboard.insertText('手工核对空间。')
  await expect(page.getByRole('status')).toHaveText('已保存')
  await context.setOffline(true)
  await page.keyboard.insertText('保留离线记录。')
  await expect(page.getByRole('alert')).toContainText('连接中断')
  await context.setOffline(false)
  await expect(page.getByRole('status')).toHaveText('已保存')
  await navigate(page, '项目事实')
  await navigate(page, '报告共编')
  await expect(page.getByTitle('撤销', { exact: true })).toBeEnabled()
  await service.stop()
  await service.start()
  await page.reload()
  await expect(editor).toContainText('手工核对空间。保留离线记录。')
  await editor
    .getByTitle(/查看原件/)
    .first()
    .click()
  await expect(page.locator('.ls-anchor[data-target=true]')).toContainText('36班')
  await page.locator('.lw-top button').click()
  await expect(editor).toContainText('36 班')
  await page.getByRole('button', { name: '切换项目' }).click()
  await service.newProject(page, '合成新项目')
  await expect(page.getByText('从项目资料开始')).toBeVisible()
  await expect(page.locator('body')).not.toContainText('保留离线记录')
  expect(errors).toEqual([])
})
test('本地项目 · 五档屏宽可进入模块、编辑、查证和使用抽屉', async ({ page }) => {
  test.setTimeout(55000)
  page.setDefaultTimeout(6000)
  await service.create(page, '北城合成项目'.repeat(10))
  await initialLedger(page)
  for (const [width, height] of [
    [1440, 900],
    [1280, 720],
    [820, 1024],
    [390, 844],
    [360, 740],
  ]) {
    await page.setViewportSize({ width, height })
    for (const name of ['报告共编', '项目事实', '技术标准', '三波次审校']) {
      await navigate(page, name)
      await expect(page.getByRole('navigation').getByRole('button', { name })).toBeInViewport()
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width)
      if (process.env.FEASI_CAPTURE)
        await page.screenshot({ path: process.env.FEASI_CAPTURE + '/' + width + '-' + name + '.png' })
    }
    await navigate(page, '报告共编')
    if (width < 740) {
      await page.getByTitle('目录', { exact: true }).click()
      await page.getByRole('button', { name: /5.2.2 总平面/ }).click()
      await expect(page.locator('.lw-heading')).toContainText('5.2.2')
      await page.getByTitle('目录', { exact: true }).click()
      await page.getByRole('button', { name: /第3章/ }).click()
      await page.getByTitle('项目导航').click()
      await page.getByRole('button', { name: '资料归档' }).first().click()
    } else await page.getByTitle('底账版本记录').click()
  }
})
test('同项目两窗口并发保留双方稿件，不自动覆写', async ({ page, context }) => {
  page.setDefaultTimeout(7500)
  await service.create(page)
  await initialLedger(page)
  const other = await context.newPage()
  await other.goto(page.url())
  const editor = (p: typeof page) => p.getByRole('textbox', { name: '报告正文' })
  await expect(editor(other)).toContainText('36 班')
  for (const [p, text] of [
    [page, '第一份意见'],
    [other, '第二份意见'],
  ] as const) {
    await editor(p).click()
    await p.keyboard.press('ControlOrMeta+End')
    await p.keyboard.press('Enter')
    await p.keyboard.insertText(text)
    if (p === page) await expect(p.getByRole('status')).toHaveText('已保存')
  }
  await expect(other.getByRole('alert')).toContainText('第一份意见')
  await expect(editor(other)).toContainText('第二份意见')
  await page.reload()
  await expect(editor(page)).toContainText('第一份意见')
  await expect(editor(page)).not.toContainText('第二份意见')
  other.once('dialog', (dialog) => dialog.accept())
  await other.getByText('放弃本页编辑').click()
  await expect(editor(other)).toContainText('第一份意见')
  await other.close()
})
test('标准库 · 授权原文、同号条文说明、返回检索位置', async ({ page }) => {
  page.setDefaultTimeout(7500)
  await service.create(page)
  await navigate(page, '技术标准')
  await page.getByRole('button', { name: /归档标准/ }).click()
  await expect(page.getByLabel('资料类型')).toHaveValue('standard')
  await page
    .getByLabel('选择文件')
    .setInputFiles({
      name: '合成标准.txt',
      mimeType: 'text/plain',
      buffer: Buffer.from('2.1.2 教学用房合成示例\n条文说明\n2.1.2 同号说明'),
    })
  await expect(page.locator('.ls-text').first()).toContainText('教学用房')
  await navigate(page, '技术标准')
  await page.getByLabel('检索原文').fill('教学用房')
  await page.locator('.lk-hit').first().click()
  await expect(page.locator('.lk-related').getByText('2.1.2 同号说明',{exact:true})).toBeVisible()
  await page.getByRole('button', { name: '查看原件', exact: true }).click()
  await expect(page.locator('.ls-anchor[data-target=true]')).toContainText('教学用房')
  await page.locator('.lw-top button').click()
  await expect(page.getByLabel('检索原文')).toHaveValue('教学用房')
})
