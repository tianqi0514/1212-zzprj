import { test, expect } from '@playwright/test'
import { execFileSync } from 'node:child_process'
import { pathToFileURL } from 'node:url'
test('试算、发布、锁定、保留手改、刷新、导出审阅稿', async ({ page }) => {
  const errors: string[] = []
  page.on('pageerror', (e) => errors.push(e.message))
  await page.goto('/')
  const editor = page.locator('.tiptap')
  await expect(editor).toContainText('1,800')
  await editor.locator('p').last().click()
  await page.keyboard.press('End')
  await page.keyboard.insertText('人工保留内容')
  await page.getByText('锁定本章').click()
  await expect(editor).toHaveAttribute('contenteditable', 'false')
  await page.getByText('核对并发布').click()
  await expect(page.getByText('确认发布 v2')).toBeDisabled()
  await page.locator('textarea').fill('合成比选意见')
  await page.getByText('确认发布 v2').click()
  await expect(editor).toContainText('1,800')
  await page.getByRole('button', { name: '导出审阅稿' }).click()
  await expect(page.getByText('下载 Word 审阅稿')).toBeDisabled()
  await page.getByLabel('关闭', { exact: true }).click()
  await page.reload()
  await expect(editor).toContainText('人工保留内容')
  await page.getByText('核对差异').click()
  await page.getByText('确认合入当前值').click()
  await expect(editor).toContainText('2,400')
  await expect(editor).toContainText('人工保留内容')
  await page.getByRole('button', { name: '导出审阅稿' }).click()
  const file = page.waitForEvent('download')
  await page.getByText('下载 Word 审阅稿').click()
  const output = await file
  expect(output.suggestedFilename()).toContain('v2-审阅稿.docx')
  const xml = execFileSync(
    'python3',
    [
      '-c',
      'import zipfile,sys,xml.etree.ElementTree as e; print("".join(e.fromstring(zipfile.ZipFile(sys.argv[1]).read("word/document.xml")).itertext()))',
      await output.path()!,
    ],
    { encoding: 'utf8' },
  )
  for (const needle of ['合成比选意见', '人工保留内容', '2,400', '11.67', '15,400', '不得报批'])
    expect(xml).toContain(needle)
  expect(xml).not.toContain('1,800')
  expect(errors).toEqual([])
})
test('行内来源、比选和解锁章节同步', async ({ page }) => {
  await page.goto('/')
  await page.locator('.tiptap .cite').first().click()
  await page.getByRole('button', { name: /比选意见/ }).click()
  await page.getByText('核对并发布').click()
  await page.getByText('确认发布 v2').click()
  await expect(page.locator('.tiptap')).toContainText('2,400')
  await page.getByText('重置示例').click()
  await page.getByText('确认重置').click()
  await expect(page.locator('.tiptap')).toContainText('1,800')
})
test('独立单文件在手机宽度可阅读，不加载网络资源', async ({ page }) => {
  const network: string[] = []
  page.on('request', (r) => {
    if (r.url().startsWith('http')) network.push(r.url())
  })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(pathToFileURL(process.cwd() + '/dist/index.html').href)
  await expect(page.locator('h1')).toBeVisible()
  await page.getByText('推演与审校').click()
  await expect(page.getByLabel('试算值')).toHaveValue('48')
  await page.getByText('试算值', { exact: true }).first().waitFor()
  expect(await page.evaluate(() => document.body.scrollWidth)).toBeLessThanOrEqual(390)
  expect(network).toEqual([])
})

test('连续修改两项后仍按字段追溯依据', async ({ page }) => {
  await page.goto('/')
  await page.getByText('核对并发布').click()
  await page.locator('textarea').fill('学校规模决策')
  await page.getByText('确认发布 v2').click()
  await page.locator('select').selectOption('price')
  await page.getByLabel('试算值').fill('5600')
  await page.getByText('核对并发布').click()
  await page.locator('textarea').fill('单价另行测算')
  await page.getByText('确认发布 v3').click()
  await page.locator('.tiptap .chip').first().click()
  await expect(page.locator('.evidence')).toContainText('v2 · 学校规模决策')
  await expect(page.locator('.evidence')).not.toContainText('单价另行测算')
})
test('段内复制粘贴保留变量和引用，手写数量在出件前提示', async ({ page }) => {
  await page.goto('/')
  const p = page.locator('.tiptap p').first()
  const n = await page.locator('.tiptap .chip').allTextContents()
  const cites = await page.locator('.tiptap .cite').allTextContents()
  await p.click()
  await page.keyboard.press('Home')
  await page.keyboard.press('ControlOrMeta+a')
  await page.keyboard.press('ControlOrMeta+c')
  await page.keyboard.press('ArrowRight')
  await page.keyboard.press('Enter')
  await page.keyboard.press('ControlOrMeta+v')
  await expect(page.locator('.tiptap .cite')).toHaveText([...cites, ...cites])
  await expect(page.locator('.tiptap .chip')).toHaveText([...n, ...n])
  await page.keyboard.insertText('36 班')
  await page.getByRole('button', { name: '导出审阅稿' }).click()
  await expect(page.locator('dialog')).toContainText('第 3 章有未绑定的手写数值')
})
