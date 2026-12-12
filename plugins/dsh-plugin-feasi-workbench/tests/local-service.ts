import { spawn, type ChildProcess } from 'node:child_process'
import { once } from 'node:events'
import { mkdtemp, rm } from 'node:fs/promises'
import { join, resolve } from 'node:path'
import { tmpdir } from 'node:os'
import { randomUUID } from 'node:crypto'
import { type Page, expect } from '@playwright/test'

export class Service {
  home = ''
  origin = ''
  proc?: ChildProcess
  async start() {
    if (!this.home) this.home = await mkdtemp(join(tmpdir(), 'workbench-test-'))
    const port = this.origin ? new URL(this.origin).port : '0'
    const child = (this.proc = spawn(
      process.env.PYTHON || 'python3.11',
      ['-B', '-m', 'v2_workspace', '--data', this.home, '--port', port],
      {
        cwd: resolve('../../services/feasi-engine'),
        stdio: ['ignore', 'pipe', 'inherit'],
      },
    ))
    this.origin = await new Promise<string>((ok, fail) => {
      const timer = setTimeout(() => fail(new Error('本机服务启动超时')), 10000)
      child.once('error', (err) => {
        clearTimeout(timer)
        fail(err)
      })
      child.once('exit', () => {
        clearTimeout(timer)
        fail(new Error('本机服务已停止'))
      })
      child.stdout.on('data', (line) => {
        const match = /http:\/\/127\.0\.0\.1:\d+/.exec(String(line))
        if (match) {
          clearTimeout(timer)
          ok(match[0])
        }
      })
    })
  }
  async stop() {
    if (this.proc && this.proc.exitCode === null && this.proc.signalCode === null) {
      const ended = once(this.proc, 'exit')
      this.proc.kill('SIGINT')
      await ended
    }
  }
  async close() {
    await this.stop()
    if (this.home) await rm(this.home, { recursive: true, force: true })
  }
  async create(page: Page, project = '合成学校试点') {
    await page.goto(this.origin)
    await page.getByLabel('用户名').fill('writer')
    await page.getByLabel('密码').fill(randomUUID())
    await page.getByRole('button', { name: '创建并登录' }).click()
    await this.newProject(page, project)
  }
  async newProject(page: Page, project: string) {
    await page.getByRole('button', { name: '新建项目', exact: true }).click()
    await page.getByLabel('项目名称').fill(project)
    await page.getByRole('button', { name: '创建并打开' }).click()
    await expect(page.locator('.lw-bar')).toContainText(project)
  }
}
export const navigate = (page: Page, name: string) =>
  page.getByRole('navigation').getByRole('button', { name, exact: true }).click()
export async function initialLedger(page: Page) {
  await page.getByRole('button', { name: '上传材料' }).click()
  await page
    .getByLabel('选择文件')
    .setInputFiles({
      name: '任务书.txt',
      mimeType: 'text/plain',
      buffer: Buffer.from(
        '合成任务书\n办学规模36班\n每班人数50人\n地上建筑面积28000㎡\n总用地面积32000㎡\n地上建安单价5500元/㎡',
      ),
    })
  await page.getByRole('button', { name: /办学规模 36 班/ }).click()
  await expect(page.getByLabel('办学规模', { exact: true })).toHaveValue('36')
  await page.getByRole('button', { name: /选入无冲突值/ }).click()
  await page.getByRole('button', { name: '预览变更', exact: true }).click()
  await page.getByLabel('决策依据').fill('核对任务书')
  await page.getByRole('button', { name: '确认发布 v1' }).click()
  await expect(page.locator('.lm-bar')).toContainText('底账 v1')
  await navigate(page, '报告共编')
  await expect(page.getByRole('textbox', { name: '报告正文' })).toContainText('36 班')
}
