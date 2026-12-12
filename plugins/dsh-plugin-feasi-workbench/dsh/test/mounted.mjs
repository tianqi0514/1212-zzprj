// Real browser, proxy, Unix socket, queue, files and SQLite. Only the outer DSH shell/identity is a fixture.
import { chromium, expect } from '@playwright/test'
import { createServer } from 'node:http'
import { once } from 'node:events'
import { spawn } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { mkdtempSync, existsSync, rmSync, readFileSync } from 'node:fs'
import { setTimeout as delay } from 'node:timers/promises'
import assert from 'node:assert/strict'
import { serverRoutes } from '../server.js'

const tmp = mkdtempSync('/tmp/feasi-run-')
const endpoint = tmp + '/run/service.sock'
const child = spawn(process.env.PYTHON || 'python3.11',
  ['-B', '-m', 'v2_workspace.dsh_server', '--data', tmp + '/db', '--socket', endpoint],
  { cwd: fileURLToPath(new URL('../../../../services/feasi-engine/', import.meta.url)), stdio: 'inherit' })
const stopped = once(child, 'exit')
let browser, proxy
let user = '顾问'
const denied = []
const shell = createServer((req, res) => {
  if (req.url === '/') {
    res.setHeader('Content-Type', 'text/html')
    return res.end('<iframe src="/writing-v2/" referrerpolicy="no-referrer" width="1360" height="825"></iframe>')
  }
  if (req.url === '/favicon.ico') return res.writeHead(204).end()
  res.on('finish', () => {
    if (res.statusCode >= 400) denied.push([req.method, req.url, req.headers.origin, res.statusCode])
  })
  return proxy(req, res, () => res.writeHead(404).end())
})
try {
  for (let i = 0; i < 150 && !existsSync(endpoint) && child.exitCode === null; i++) await delay(50)
  assert.ok(existsSync(endpoint))
  await once(shell.listen(0, '127.0.0.1'), 'listening')
  const origin = 'http://writing.invalid:' + shell.address().port
  proxy = serverRoutes(origin, endpoint)
  globalThis.__DSH_FEASI_AUTH__ = {
    authenticateRequest: () => ({username:user}),
    hasPermission: (_, key) => key === 'module.write'
  }
  browser = await chromium.launch({
    channel: process.env.PW_CHANNEL || 'chrome',
    args: ['--host-resolver-rules=MAP writing.invalid 127.0.0.1', '--no-proxy-server']
  })
  const page = await browser.newPage({viewport:{width:1440,height:900}, locale:'zh-CN'})
  page.setDefaultTimeout(6500)
  await page.goto(origin)
  assert.equal(await page.evaluate(() => window.isSecureContext), false)
  const frame = page.frameLocator('iframe')
  const button = name => frame.getByRole('button', {name, exact:true})
  const click = name => button(name).click()
  const go = name => frame.getByRole('navigation').getByRole('button', {name,exact:true}).click()
  await click('新建项目')
  await frame.getByLabel('项目名称').fill('隔离验证学校')
  await click('创建并打开')
  await click('上传材料')
  await frame.getByLabel('选择文件').setInputFiles({
    name:'合成任务书.txt',mimeType:'text/plain',
    buffer:Buffer.from('合成任务书\n办学规模36班\n每班人数50人\n地上建筑面积28000㎡\n总用地面积32000㎡\n地上建安单价5500元/㎡')
  })
  await frame.getByRole('button', {name:/办学规模 36 班/}).click()
  await frame.getByRole('button', {name:/选入无冲突值/}).click()
  await click('预览变更')
  await frame.getByLabel('决策依据').fill('复验合成文件')
  await click('确认发布 v1')
  await expect(frame.locator('.lm-bar')).toContainText('底账 v1')
  await go('报告共编')
  const editor = frame.getByRole('textbox', {name:'报告正文'})
  await expect(editor).toContainText('1,800')
  await editor.click()
  await page.keyboard.press('ControlOrMeta+End')
  await page.keyboard.press('Enter')
  await page.keyboard.insertText('合成测试。')
  await expect(frame.getByRole('status')).toHaveText('已保存')
  await go('项目事实')
  await click('确认本版')
  await click('确认使用本版')
  await expect(frame.locator('.lm-bar')).toContainText('已确认')
  await go('三波次审校')
  await click('交付与批注')
  await click('导出审阅稿')
  const downloaded = page.waitForEvent('download')
  await click('确认导出')
  const file = await downloaded
  assert.match(file.suggestedFilename(), /\.docx$/)
  assert.equal(readFileSync(await file.path()).subarray(0,2).toString(),'PK')
  assert.deepEqual(denied,[])
  user = '其他用户'
  await page.reload()
  await expect(frame.getByText('还没有项目')).toBeVisible()
  console.log('PASS mounted HTTP iframe, private socket, create, upload, save, confirm, DOCX and account isolation')
} catch (error) {
  console.error('Gateway failures (synthetic):', denied)
  throw error
} finally {
  if (browser) await browser.close()
  shell.close()
  if (child.exitCode === null) child.kill('SIGTERM')
  await stopped
  rmSync(tmp,{recursive:true,force:true})
  delete globalThis.__DSH_FEASI_AUTH__
}
