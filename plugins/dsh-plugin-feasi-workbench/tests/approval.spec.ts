import { execFileSync } from 'node:child_process'
import { createHash, randomUUID } from 'node:crypto'
import { mkdtemp, readFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { test, expect, type BrowserContext, type Page } from '@playwright/test'
import { Service, navigate } from './local-service'

const accounts = ['synthetic-writer', 'synthetic-review', 'synthetic-approve', 'synthetic-reader'] as const
type Actor = (typeof accounts)[number]
const python = process.env.PYTHON || 'python3.11'
const engine = resolve('../../services/feasi-engine')
const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true })
const status = (page: Page) => page.locator('.ld-state strong')

async function sign(page: Page, name: string, actor: Actor, note: string) {
  await button(page, name).click()
  const dialog = page.getByRole('dialog', { name, exact: true })
  await expect(dialog).toContainText(actor)
  const submit = dialog.getByRole('button', { name: '确认' + name, exact: true })
  await expect(submit).toBeDisabled()
  await dialog.getByLabel('核对意见').fill(note)
  if (name === '专业复核') {
    await expect(submit).toBeDisabled()
    await dialog.getByRole('checkbox', { name: /本项目无适用强条/ }).check()
  }
  const posted = page.waitForResponse((r) => r.request().method() === 'POST' && r.url().endsWith('/audit'))
  await submit.click()
  expect((await posted).status()).toBe(200)
  await expect(dialog).not.toBeVisible()
}

test('合成全书 · 独立账号提交、复核、批准正式稿，撤销后旧下载立即失效', async ({ browser }) => {
  test.setTimeout(75000)
  const service = new Service()
  const sessions: BrowserContext[] = []
  const errors: string[] = []
  const credentials = Object.fromEntries(accounts.map((user) => [user, randomUUID()]))
  async function login(user: Actor) {
    const context = await browser.newContext({ locale: 'zh-CN', viewport: { width: 1440, height: 900 } })
    sessions.push(context)
    const page = await context.newPage()
    page.setDefaultTimeout(8000)
    page.on('pageerror', (e) => errors.push(e.message))
    await page.goto(service.origin)
    await page.getByLabel('用户名').fill(user)
    await page.getByLabel('密码').fill(credentials[user])
    await button(page, '登录').click()
    await page.getByRole('button', { name: /合成全书签署测试/ }).click()
    await navigate(page, '三波次审校')
    await button(page, '交付与批注').click()
    return page
  }
  try {
    service.home = await mkdtemp(join(tmpdir(), 'workbench-approval-'))
    execFileSync(python, ['-B', '-m', 'v2_workspace.test_browser_fixture', service.home], {
      cwd: engine,
      input: JSON.stringify(credentials),
    })
    await service.start()
    const writer = await login('synthetic-writer')
    await expect(status(writer)).toHaveText('待提交全书')
    await expect(button(writer, '导出正式稿')).toBeDisabled()
    await sign(writer, '提交全书复核', 'synthetic-writer', '合成稿已逐节补齐，提交独立复核。')
    await expect(status(writer)).toHaveText('待专业复核')
    await expect(button(writer, '专业复核')).toHaveCount(0)
    await expect(button(writer, '批准正式稿')).toHaveCount(0)

    const reviewer = await login('synthetic-review')
    await expect(status(reviewer)).toHaveText('待专业复核')
    await sign(reviewer, '专业复核', 'synthetic-review', '本次仅为隔离合成项目，未引入实际强条。')
    await expect(status(reviewer)).toHaveText('待批准')
    await expect(button(reviewer, '批准正式稿')).toHaveCount(0)
    await expect(button(reviewer, '导出正式稿')).toBeDisabled()

    const approver = await login('synthetic-approve')
    await expect(status(approver)).toHaveText('待批准')
    await expect(button(approver, '导出正式稿')).toBeDisabled()
    await sign(approver, '批准正式稿', 'synthetic-approve', '已核对合成演练稿和独立复核意见。')
    await expect(status(approver)).toHaveText('已批准')
    await approver.getByText('本版签署记录', { exact: true }).click()
    const signatures = approver.locator('.ld-summary').filter({ hasText: '本版签署记录' })
    await expect(signatures).toContainText('synthetic-review')
    await expect(signatures).toContainText('synthetic-approve')
    await button(approver, '导出正式稿').click()
    const exported = approver.waitForResponse(
      (r) => r.request().method() === 'POST' && r.url().endsWith('/exports'),
    )
    const downloaded = approver.waitForEvent('download')
    await button(approver, '确认导出').click()
    const record = await (await exported).json()
    expect(record.kind).toBe('final')
    const file = await downloaded
    expect(file.suggestedFilename()).toMatch(/^正式稿-v\d+\.docx$/)
    const bytes = await readFile(await file.path())
    expect(createHash('sha256').update(bytes).digest('hex')).toBe(record.sha256)
    execFileSync(
      python,
      [
        '-B',
        '-c',
        `
import io,sys,zipfile
from v2_workspace.ooxml_parts import WATERMARK
with zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read())) as doc:
    xml=doc.read("word/document.xml").decode()
    assert all(v in xml for v in ("合成项目边界","1,800","15.56","15,400"))
    assert WATERMARK not in xml and "word/comments.xml" not in doc.namelist()
`,
      ],
      { cwd: engine, input: bytes },
    )

    const reader = await login('synthetic-reader')
    await expect(status(reader)).toHaveText('已批准')
    await expect(button(reader, '导出正式稿')).toBeDisabled()
    await expect(button(reader, '撤销批准')).toHaveCount(0)
    await expect(button(reader, '下载')).toBeEnabled()
    const staleDownloads: string[] = []
    reader.on('download', (d) => staleDownloads.push(d.suggestedFilename()))
    await sign(approver, '撤销批准', 'synthetic-approve', '合成演练撤销，停止发放本版。')
    await expect(status(approver)).toHaveText('待批准')
    await expect(button(approver, '导出正式稿')).toBeDisabled()
    await expect(button(approver, '下载')).toBeDisabled()

    // A reader who had the approved version open must still be stopped by the server.
    const denied = reader.waitForResponse((r) => r.url().endsWith('/exports/' + record.export_id + '/file'))
    await button(reader, '下载').click()
    expect((await denied).status()).toBe(409)
    await expect(reader.locator('.ld-root [role=alert]')).toContainText('批准已失效')
    await reader.getByTitle('刷新审校').click()
    await expect(status(reader)).toHaveText('待批准')
    await expect(button(reader, '下载')).toBeDisabled()
    await expect(reader.locator('.ld-file')).toHaveCount(1)
    expect(staleDownloads).toEqual([])
    expect(errors).toEqual([])
  } finally {
    try {
      await Promise.all(sessions.map((c) => c.close()))
    } finally {
      await service.close()
    }
  }
})
