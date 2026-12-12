import { test, expect, type Page } from '@playwright/test'
import { Service } from './local-service'

const service = new Service()
test.beforeEach(async ({ page }) => {
  test.setTimeout(55000)
  await service.start()
  await service.create(page, '人工摘录隔离项目')
  await page.getByRole('button', { name: '上传材料' }).click()
})
test.afterEach(async () => {
  await service.close()
  service.home = ''
  service.origin = ''
})

async function commit(page: Page) {
  const dialog = page.getByRole('dialog', { name: '人工摘录' })
  await dialog.getByLabel('对应指标').selectOption('classes')
  await dialog.getByLabel('摘录取值').fill('48')
  const reply = page.waitForResponse((r) => r.url().endsWith('/manual-evidence'))
  await dialog.getByRole('button', { name: '保存并核对' }).click()
  const result = await reply
  expect(result.ok()).toBe(true)
  const data = await result.json()
  await expect(page.getByLabel('办学规模', { exact: true })).toHaveValue('48')
  await expect(page.getByLabel('办学规模依据')).toHaveValue(data.candidate.candidate_id)
  const snapshot = await page.request.get(result.url().replace('/manual-evidence', '/workspace'))
  expect(snapshot.ok()).toBe(true)
  expect((await snapshot.json()).ledger).toBeNull()
  await page.getByRole('button', { name: '查看原文', exact: true }).click()
  await expect(page.locator('.ls-anchor[data-target=true]')).toContainText('人工摘录')
  return data
}

test('扫描件手动圈选形成候选，回看同一页和位置，未自动发布底账', async ({ page }) => {
  const errors: string[] = []
  page.on('pageerror', (e) => errors.push(e.message))
  const image = await page.evaluate(() => {
    const canvas = document.createElement('canvas')
    canvas.width = 640
    canvas.height = 220
    const ctx = canvas.getContext('2d')!
    ctx.fillStyle = 'white'
    ctx.fillRect(0, 0, 640, 220)
    ctx.fillStyle = 'black'
    ctx.font = '32px sans-serif'
    ctx.fillText('实用容量 48 班', 90, 100)
    return canvas.toDataURL('image/png').split(',')[1]
  })
  await page
    .getByLabel('选择文件')
    .setInputFiles({ name: '合成页图.png', mimeType: 'image/png', buffer: Buffer.from(image, 'base64') })
  await page.getByRole('button', { name: '框选录入' }).click({ timeout: 26000 })
  const dialog = page.getByRole('dialog', { name: '人工摘录' })
  const picture = dialog.getByRole('img', { name: '归档原件页图' })
  await expect(picture).toBeVisible()
  const rect = (await picture.boundingBox())!
  await page.mouse.move(rect.x + rect.width * 0.1, rect.y + rect.height * 0.23)
  await page.mouse.down()
  await page.mouse.move(rect.x + rect.width * 0.8, rect.y + rect.height * 0.65, { steps: 5 })
  await page.mouse.up()
  await expect(dialog.locator('.lme-box')).toBeVisible()
  await dialog.getByLabel('原文摘录').fill('实用容量 48 班')
  const { anchor } = await commit(page)
  expect(anchor.page).toBe(1)
  for (const [i, n] of [0.1, 0.23, 0.7, 0.42].entries()) expect(anchor.box[i]).toBeCloseTo(n, 2)
  await page.setViewportSize({ width: 390, height: 760 })
  await page.getByRole('button', { name: '查看圈选' }).click()
  const replay = page.getByRole('dialog', { name: '查看圈选' })
  await expect(replay.locator('.lme-box')).toBeVisible()
  await expect(replay.locator('textarea')).toHaveValue('实用容量 48 班')
  expect(await replay.evaluate((el) => el.scrollWidth <= el.clientWidth + 1)).toBe(true)
  expect(errors).toEqual([])
})

test('文字选取使用原件字符位置，数值不符时不新增候选', async ({ page }) => {
  await page
    .getByLabel('选择文件')
    .setInputFiles({ name: '合成原文.txt', mimeType: 'text/plain', buffer: Buffer.from('📝 实用容量48班') })
  await page.getByRole('button', { name: '摘录取值' }).click()
  const dialog = page.getByRole('dialog', { name: '人工摘录' })
  await dialog.getByLabel('原文摘录').fill('实用容量48班')
  await dialog.getByLabel('对应指标').selectOption('classes')
  await dialog.getByLabel('摘录取值').fill('49')
  await dialog.getByRole('button', { name: '保存并核对' }).click()
  await expect(dialog.getByRole('alert')).toContainText('请核对原件')
  const { anchor } = await commit(page)
  expect(anchor.origin_start).toBe(2)
  await page.getByRole('button', { name: '定位原文' }).click()
  await expect(page.locator('.ls-anchor').first()).toContainText('📝 实用容量48班')
  await expect(page.locator('.ls-anchor[data-target=true] mark[data-manual]')).toHaveText('实用容量48班')
})
