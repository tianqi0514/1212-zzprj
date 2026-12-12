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
  await page.getByLabel('选择文件').setInputFiles({
    name: '合成标准.txt',
    mimeType: 'text/plain',
    buffer: Buffer.from('2.1.2 教学用房合成示例\n条文说明\n2.1.2 同号说明'),
  })
  await expect(page.locator('.ls-text').first()).toContainText('教学用房')
  await navigate(page, '技术标准')
  await page.getByLabel('检索原文').fill('教学用房')
  await page.locator('.lk-hit').first().click()
  await expect(page.locator('.lk-related').getByText('2.1.2 同号说明', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '查看原件', exact: true }).click()
  await expect(page.locator('.ls-anchor[data-target=true]')).toContainText('教学用房')
  await page.locator('.lw-top button').click()
  await expect(page.getByLabel('检索原文')).toHaveValue('教学用房')
})

import { join, resolve, sep } from 'node:path'
import { copyFileSync, mkdirSync, realpathSync, writeFileSync } from 'node:fs'
import { createHash } from 'node:crypto'
import type { Workspace } from '../src/api'
import { execFileSync } from 'node:child_process'

test('正文试算取消、确认、队列、真实下载与批注回流', async ({ page }) => {
  test.setTimeout(55000)
  page.setDefaultTimeout(8000)
  await service.create(page)
  await initialLedger(page)
  const editor = page.getByRole('textbox', { name: '报告正文' })
  const click = (name: string) => page.getByRole('button', { name, exact: true }).click()
  await editor.getByRole('button', { name: '36 班' }).click()
  for (const commit of [false, true]) {
    await click('调整取值')
    await page.getByLabel('拟议取值').fill('48')
    await click('查看影响')
    const dialog = page.getByRole('dialog')
    await expect(dialog).toContainText('2,400')
    await expect(dialog).toContainText('11.67')
    await expect(dialog).toContainText('15,400')
    if (!commit) {
      await click('取消')
      await expect(page.locator('.lw-bar')).toContainText('底账 v1')
      await expect(editor).toContainText('36 班')
    } else {
      await page.getByLabel('变更依据').fill('经讨论采用扩班方案')
      await click('确认发布 v2')
      await expect(editor).toContainText('48 班')
      await expect(editor).toContainText('11.67')
    }
  }
  await navigate(page, '项目事实')
  await click('确认本版')
  await click('确认使用本版')
  await expect(page.locator('.lm-bar')).toContainText('已确认')
  await navigate(page, '三波次审校')
  await click('三波次任务')
  await click('开始检查')
  await expect(page.locator('.lw-audit [role=status]')).toContainText('需处理')
  await click('交付与批注')
  await expect(page.getByRole('button', { name: '导出正式稿' })).toBeDisabled()
  await click('导出审阅稿')
  const pending = page.waitForEvent('download')
  await click('确认导出')
  const downloaded = await pending
  const review = join(service.home, 'test-review.docx')
  await downloaded.saveAs(review)
  if (process.env.FEASI_CHECK_PDF === '1') {
    await click('版式预览')
    const preview = page.getByRole('dialog')
    await expect(preview.getByRole('status')).toContainText('LibreOffice', { timeout: 30000 })
    await expect(preview.getByRole('link', { name: '保存 PDF' })).toBeVisible()
    await click('关闭版式预览')
  }
  const returned = join(service.home, 'test-comments.docx')
  execFileSync(
    process.env.PYTHON || 'python3.11',
    [
      '-B',
      '-c',
      `
from v2_workspace.test_ooxml import feedback_fixture,WATERMARK
from pathlib import Path
import sys,json,sqlite3,zipfile
home,review,returned=map(Path,sys.argv[1:])
with sqlite3.connect(home/'workbench-v2.sqlite3') as db:
    mapping=json.loads(db.execute("SELECT mapping FROM v2_artifacts").fetchone()[0])
with zipfile.ZipFile(review) as doc:
    text=doc.read("word/document.xml").decode()
    assert WATERMARK in text and '2,400' in text and '11.67' in text and '15,400' in text and '1,800' not in text
returned.write_bytes(feedback_fixture(review.read_bytes(),mapping))
`,
      service.home,
      review,
      returned,
    ],
    { cwd: resolve('../../services/feasi-engine') },
  )
  for (const n of [0, 4]) {
    await click('导入批注')
    await page.getByLabel('选择批注文件').setInputFiles(returned)
    await click('确认导入')
    await expect(page.locator('.ld-root')).toContainText('重复 ' + n)
  }
  await expect(page.locator('.ld-root')).toContainText('待人工定位')
  await navigate(page, '报告共编')
  await expect(editor).toContainText('48 班')
  await expect(editor).not.toContainText('请说明这一取值')
  const read = async (): Promise<Workspace> => {
    const project = new URL(page.url()).hash.slice('#project-'.length)
    const res = await page.request.get(service.origin + '/v2/projects/' + project + '/workspace', {
      headers: { 'X-Workbench': 'v2' },
    })
    expect(res.status()).toBe(200)
    return await res.json()
  }
  const before = await read()
  expect(before.feedback).toHaveLength(4)
  expect(before.feedback.every((c) => c.decision === null)).toBeTruthy()
  const answer = '本次办学规模按比选后采用的扩班方案确定。'
  await editor.locator('p').last().click()
  await page.keyboard.press('ControlOrMeta+ArrowRight')
  await page.keyboard.press('Enter')
  await page.keyboard.insertText(answer)
  await expect(page.locator('.lw-heading [role=status]')).toHaveText('已保存')
  await navigate(page, '三波次审校')
  await click('交付与批注')
  await page
    .locator('.ld-comment')
    .filter({ hasText: '请说明这一取值。' })
    .getByRole('button', { name: '处理批注' })
    .click()
  const feedback = page.getByRole('dialog')
  await feedback.getByLabel('对应章节').selectOption('sec.03')
  const target = feedback.getByLabel('对应段落')
  const id = await target.locator('option').filter({ hasText: answer }).getAttribute('value')
  expect(id).toBeTruthy()
  await target.selectOption(id!)
  await feedback.getByLabel('处理说明').fill('已在规模章节补充比选依据。')
  await click('确认处理')
  await expect(page.locator('.ld-feedback')).toContainText('3 条待处理')
  await page.locator('.ld-filter').getByText('已结', { exact: true }).click()
  await expect(page.locator('.ld-comment')).toContainText('已在规模章节补充比选依据。')
  await click('导出审阅稿')
  const nextDownload = page.waitForEvent('download')
  await click('确认导出')
  const next = join(service.home, 'review-after-feedback.docx')
  await (await nextDownload).saveAs(next)
  const final = await read()
  const resolved = final.feedback.filter((f) => f.decision === 'resolved')
  expect(resolved).toHaveLength(1)
  expect(final.draft!.version).toBeGreaterThan(before.draft!.version)
  expect(final.ledger!.sha256).toBe(before.ledger!.sha256)
  expect(resolved[0].decision_block).toBe(id)
  expect(resolved[0].decision_draft).toBe(final.draft!.sha256)
  const bytes = execFileSync(process.env.PYTHON || 'python3.11', [
    '-B',
    '-c',
    'import sys,zipfile;sys.stdout.buffer.write(zipfile.ZipFile(sys.argv[1]).read("word/document.xml"))',
    next,
  ])
  expect(bytes.toString()).toContain(answer)
  expect(bytes.toString()).toContain('2,400')
  expect(bytes.toString()).not.toContain('1,800')
  const dest = process.env.FEASI_ROUNDTRIP
  if (dest) {
    mkdirSync(dest, { recursive: true, mode: 0o700 })
    expect((realpathSync(dest) + sep).startsWith(realpathSync(resolve('../..')) + sep)).toBeFalsy()
    for (const [src, name] of [
      [review, 'review-before'],
      [returned, 'returned'],
      [next, 'review-after'],
    ])
      copyFileSync(src, join(dest, name + '.docx'), 1)
    writeFileSync(
      join(dest, 'review.json'),
      JSON.stringify(
        {
          synthetic: true,
          feedback_input: '由测试夹具添加批注',
          before: before.draft!.version,
          after: final.draft!.version,
          ledger: final.ledger!.sha256,
          feedback: final.feedback,
          files: final.files,
          xml_sha256: createHash('sha256').update(bytes).digest('hex'),
        },
        null,
        2,
      ),
      { flag: 'wx', mode: 0o600 },
    )
  }
  await page.reload()
  await expect(editor).toContainText(answer)
  await expect(editor).toContainText('48 班')
})

test('逐句采纳人工意见、对照并保留最新底账恢复旧稿', async ({ page }) => {
  page.setDefaultTimeout(8000)
  await service.create(page)
  await initialLedger(page)
  const click = (name: string) => page.getByRole('button', { name, exact: true }).click()
  const editor = page.getByRole('textbox', { name: '报告正文' })
  await editor.click()
  await page.keyboard.press('ControlOrMeta+End')
  await page.keyboard.press('Enter')
  await page.keyboard.insertText('按 36 班复核空间。')
  await expect(page.getByRole('status')).toHaveText('已保存')
  await editor.getByRole('button', { name: '36 班' }).click()
  await click('调整取值')
  await page.getByLabel('拟议取值').fill('48')
  await click('查看影响')
  await page.getByLabel('变更依据').fill('同意合成扩班方案')
  await click('确认发布 v2')
  await navigate(page, '三波次审校')
  await click('对照原句')
  await expect(page.getByRole('dialog')).toContainText('按 48 班复核空间')
  const held = page.getByLabel('同时更新本段原有的绑定值')
  if (await held.count()) {
    await expect(page.getByRole('button', { name: '采纳绑定' })).toBeDisabled()
    await held.check()
  }
  await click('采纳绑定')
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await navigate(page, '报告共编')
  await expect(editor.getByRole('button', { name: '48 班' })).toHaveCount(2)
  await page.getByTitle('底账版本记录').click()
  await page.getByText('对照处理前稿件 v3').click()
  await page.getByLabel('恢复原因').fill('撤销误选')
  page.once('dialog', (d) => d.accept())
  await click('恢复为新稿')
  await expect(page.getByRole('status')).toContainText('已生成稿件 v5')
  await navigate(page, '报告共编')
  await expect(editor.getByRole('button', { name: '48 班' })).toHaveCount(1)
  await expect(page.locator('.lw-bar')).toContainText('底账 v2')
})
