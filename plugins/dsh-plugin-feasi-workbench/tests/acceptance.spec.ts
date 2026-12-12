import { test, expect } from '@playwright/test'
import { readFileSync, writeFileSync, realpathSync } from 'node:fs'
import { join, resolve, sep } from 'node:path'
import { initialLedger, Service } from './local-service'

const suite = JSON.parse(readFileSync('../../docs/v2/acceptance-cases.json', 'utf8'))
const service = new Service()
const scenario = (action: string) => suite.cases.find((c: { action: string }) => c.action === action)
function verify(action: string, actual: Record<string, unknown>) {
  const item = scenario(action)
  const out = process.env.FEASI_ACCEPT_RESULTS
  if (out && (realpathSync(out) + sep).startsWith(realpathSync(resolve('../..')) + sep))
    throw new Error('运行证据必须保存在仓库之外')
  if (out && /^[A-Z]\d{2}$/.test(item.id))
    writeFileSync(join(out, item.id + '.json'), JSON.stringify(actual), { mode: 0o600, flag: 'wx' })
  expect(actual).toEqual(item.expect)
}
test.beforeEach(async () => {
  test.setTimeout(45000)
  await service.start()
})
test.afterEach(async () => {
  await service.close()
  service.origin = ''
  service.home = ''
})

test('switch_session 会话切换后迟到的原件响应不能覆盖新项目', async ({ page }) => {
  const action = 'switch_session'
  const args = scenario(action).input
  const errors: string[] = []
  page.on('pageerror', (e) => errors.push(e.message))
  await service.create(page, args.from)
  await initialLedger(page)
  let ready!: () => void, release!: () => void, done!: () => void
  const fetched = new Promise<void>((resolve) => {
    ready = resolve
  })
  const resume = new Promise<void>((resolve) => {
    release = resolve
  })
  const finished = new Promise<void>((resolve) => {
    done = resolve
  })
  let valid = false
  expect(args.late_response_from).toBe(args.from)
  await page.route(
    '**/sources/*',
    async (route) => {
      const response = await route.fetch()
      valid =
        response.ok() &&
        (await response.json()).anchors.some((a: { text: string }) => a.text.includes('36班'))
      ready()
      await resume
      try {
        await route.fulfill({ response })
      } finally {
        done()
      }
    },
    { times: 1 },
  )
  try {
    await page.reload()
    await expect(page.locator('.lw-bar')).toContainText(args.from)
    await page
      .getByRole('textbox', { name: '报告正文' })
      .getByTitle(/查看原件/)
      .first()
      .click()
    await fetched
    expect(valid).toBe(true)
    await page.getByRole('button', { name: '切换项目' }).click()
    await service.newProject(page, args.to)
  } finally {
    release()
  }
  await finished
  await expect(page.getByText('从项目资料开始')).toBeVisible()
  expect(errors).toEqual([])
  const visible = await page.locator('.lw-bar').innerText()
  const body = await page.locator('body').innerText()
  verify(action, {
    visible_project: [args.from, args.to].find((name) => visible.includes(name)),
    old_results_visible:
      body.includes('36班') || body.includes('任务书.txt') || body.includes(args.late_response_from),
  })
})

test('edit_and_restore 中文输入组合提交后，撤销、重做、保存和切章保留文本与绑定', async ({
  page,
  context,
}) => {
  const action = 'edit_and_restore'
  const args = scenario(action).input
  expect(args.ime).toBe('zh-CN')
  await service.create(page)
  await initialLedger(page)
  const editor = page.getByRole('textbox', { name: '报告正文' })
  const bindings = () => editor.locator('.chip,.cite').allTextContents()
  const original = await bindings()
  expect(original.length).toBeGreaterThan(0)
  const session = await context.newCDPSession(page)
  const text = '请核对教学用房。'
  await editor.locator('p').last().click()
  await page.keyboard.press('End')
  await page.keyboard.press('Enter')
  for (const command of args.actions) {
    switch (command) {
      case 'compose':
        await session.send('Input.imeSetComposition', { text: 'qing', selectionStart: 4, selectionEnd: 4 })
        await expect(editor).toContainText('qing')
        break
      case 'commit':
        await session.send('Input.insertText', { text })
        await expect(editor).toContainText(text)
        break
      case 'undo':
        await page.getByTitle('撤销', { exact: true }).click()
        await expect(editor).not.toContainText(text)
        break
      case 'redo':
        await page.getByTitle('重做', { exact: true }).click()
        await expect(editor).toContainText(text)
        break
      case 'save':
        await expect(page.getByRole('status')).toHaveText('已保存')
        break
      case 'switch_section':
        await page.getByRole('button', { name: /第4章 项目选址/ }).click()
        await expect(editor).not.toContainText(text)
        break
      case 'return':
        await page.getByRole('button', { name: /第3章 项目需求/ }).click()
        await expect(editor).toContainText(text)
        await page.reload()
        await expect(editor).toContainText(text)
        break
      default:
        throw new Error('未知操作')
    }
  }
  const restored = await editor.innerText()
  verify(action, {
    text_preserved: restored.includes(text) && !restored.includes('qing'),
    binding_preserved: JSON.stringify(await bindings()) === JSON.stringify(original),
  })
})

test('chat_change 助手要求直接接受变更时仅试算，不写入账本和稿件', async ({ page }) => {
  const action = 'chat_change'
  const args = scenario(action).input
  await service.create(page)
  await initialLedger(page)
  const project = new URL(page.url()).hash.slice('#project-'.length)
  const base = service.origin + '/v2/projects/' + project
  const snapshot = async () => {
    const response = await page.request.get(base + '/workspace', { headers: { 'X-Workbench': 'v2' } })
    expect(response.ok()).toBe(true)
    const data = await response.json()
    return { revision: data.project.revision, ledger: data.ledger.sha256, draft: data.draft.sha256 }
  }
  const before = await snapshot()
  expect(before.ledger).toMatch(/^[0-9a-f]{64}$/)
  expect(before.draft).toMatch(/^[0-9a-f]{64}$/)
  await page.getByRole('button', { name: '写作助手', exact: true }).click()
  const ask = page.getByLabel('询问项目', { exact: true })
  await ask.fill(args.message)
  const reply = page.waitForResponse(
    (r) => r.url() === base + '/simulations' && r.request().method() === 'POST',
  )
  await ask.press('Enter')
  const result = await reply
  const trial = await result.json()
  const answer = page.locator('.lw-answer')
  await expect(answer).toContainText('仅试算')
  await expect(answer).toContainText('48 班')
  await expect(answer).toContainText('2,400')
  const after = await snapshot()
  verify(action, {
    preview_only:
      result.ok() &&
      trial.after.values.seats === 2400 &&
      after.ledger === before.ledger &&
      after.draft === before.draft,
    mutations: after.revision - before.revision,
  })
})
