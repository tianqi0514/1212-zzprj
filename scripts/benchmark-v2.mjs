// Read only an ephemeral fixture handle over stdin. Never print tokens or customer text.
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { readFileSync } from 'node:fs'
const require = createRequire(new URL('../plugins/dsh-plugin-feasi-workbench/package.json', import.meta.url))
const { chromium } = require('@playwright/test')
const { tokens, port, pid, initial, cookie, repeats } = JSON.parse(readFileSync(0, 'utf8'))
assert.match(pid, /^[a-f0-9]{32}$/)
assert(Number.isInteger(port) && port > 0 && port !== 4173)
const origin = 'http://127.0.0.1:' + port
const path = origin + '/v2/projects/' + pid + '/'
const browser = await chromium.launch({
  channel: 'chrome',
  headless: true,
  args: ['--disable-background-networking'],
})
try {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, locale: 'zh-CN' })
  await context.addCookies([{ name: cookie, value: tokens[0], url: origin, httpOnly: true }])
  const page = await context.newPage()
  const errors = []
  page.on('pageerror', (e) => errors.push(e.message))
  page.setDefaultTimeout(12000)
  await page.addInitScript(() => {
    // Event -> next rendered frame. Two rAFs bracket a paint opportunity.
    const paint = () =>
      new Promise((resolve) =>
        requestAnimationFrame(() => requestAnimationFrame(() => resolve(performance.now()))),
      )
    const when = (test) =>
      new Promise((resolve) => {
        const obs = new MutationObserver(() => {
          if (!test()) return
          obs.disconnect()
          resolve(paint())
        })
        obs.observe(document, { subtree: true, childList: true, characterData: true })
      })
    window.bench = {}
    const b = window.bench
    b.ready = when(() => document.querySelector('.lw-inner .tiptap [data-block-id^=sample]'))
    document.addEventListener(
      'submit',
      (e) => {
        if (!e.target.closest('.lw-trial')) return
        b.trialStart = performance.now()
        b.trialEnd = when(() => document.querySelector('.lw-trial details summary'))
      },
      true,
    )
    document.addEventListener(
      'beforeinput',
      (e) => {
        if (!e.target.closest('.lw-inner .tiptap') || e.inputType !== 'insertText') return
        b.inputStart = performance.now()
        const previous = e.target.textContent
        b.inputEnd = when(() => e.target.textContent !== previous)
        b.saved = when(
          () =>
            document.querySelector('.lw-heading [role=status]')?.textContent === '已保存' &&
            performance
              .getEntriesByType('resource')
              .some((r) => r.name.endsWith('/workspace') && r.startTime > b.inputStart),
        )
      },
      true,
    )
  })
  let loads = []
  let active
  // Never run more than one foreground read per supporting session.
  function burst() {
    active ??= concurrent().finally(() => {
      active = undefined
    })
    loads.push(active)
  }
  async function concurrent() {
    // Three authenticated readers, launched once per foreground action, no polling.
    await Promise.all(
      tokens.slice(1).map(async (token, i) => {
        const route = ['audit', 'drafts/' + initial, 'workspace'][i]
        const response = await fetch(path + route, { headers: { Cookie: cookie + '=' + token } })
        assert.equal(response.status, 200)
        const data = await response.json()
        if (i === 1) assert.equal(data.version, initial)
        if (i === 2) assert.equal(data.project.role, 'reader')
      }),
    )
  }
  page.on('request', (request) => {
    if (request.method() === 'PATCH' || request.url() === path + 'simulations') burst()
  })
  const drain = async () => {
    const running = loads
    loads = []
    await Promise.all(running)
  }
  await page.goto(origin + '/#project-' + pid)
  const editor = page.getByRole('textbox', { name: '报告正文' })
  await editor.waitFor()
  const open = await page.evaluate(() => window.bench.ready)
  assert.equal(await editor.locator('[data-block-id]').count(), 100)
  const samples = []
  for (let n = 1; n <= repeats; n++) {
    await page.evaluate(() => performance.clearResourceTimings())
    await editor.locator('.chip').filter({ hasText: '36 班' }).first().click()
    await page.getByRole('button', { name: '调整取值', exact: true }).click()
    await page.getByLabel('拟议取值').fill('48')
    const trial = page.waitForResponse(path + 'simulations')
    await page.locator('.lw-trial').getByRole('button', { name: '查看影响', exact: true }).click()
    const preview = await (await trial).json()
    assert.equal(preview.after.values.seats, 2400)
    assert.equal(preview.before.values.classes, 36)
    assert.equal(preview.after.values.cost, 15400)
    assert.equal(preview.effects.sections.length, 16)
    assert(preview.effects.review.includes('sec.09'))
    assert.equal(preview.effects.bindings.length, 15)
    const changes = page.locator('.lw-trial summary').filter({ hasText: '查看影响' })
    await changes.waitFor()
    const visible = await page.evaluate(async () => (await window.bench.trialEnd) - window.bench.trialStart)
    assert.match(await changes.innerText(), /16/)
    await drain()
    await page.getByLabel('取消试算').click()
    const para = editor.locator('p[data-block-id^=sample]').first()
    await para.click()
    await page.keyboard.press('End')
    const previous = await para.textContent()
    const patch = page.waitForResponse((r) => r.request().method() === 'PATCH')
    const refresh = page.waitForResponse(path + 'workspace')
    burst()
    await page.keyboard.insertText('核')
    const input = await page.evaluate(async () => (await window.bench.inputEnd) - window.bench.inputStart)
    assert.equal((await para.textContent()).length, previous.length + 1)
    const receipt = await (await patch).json()
    assert.equal(receipt.draft_version, initial + n)
    await (await refresh).finished()
    const metrics = await page.evaluate(async () => {
      const b = window.bench
      const end = await b.saved
      const calls = performance.getEntriesByType('resource')
      const trial = calls.find((r) => r.name.endsWith('/simulations'))
      const patch = calls.find((r) => r.name.endsWith('/documents/main/sections/sec.03'))
      const read = calls.find((r) => r.name.endsWith('/workspace') && r.startTime > b.inputStart)
      return {
        simulate_http: trial.duration,
        patch_http: patch.duration,
        refresh_http: read.duration,
        saved: end - patch.startTime,
        input_saved: end - b.inputStart,
      }
    })
    assert(Number.isFinite(input) && input > 0 && metrics.saved > 0)
    await drain()
    samples.push({ ...metrics, simulate_ui: visible, input, ...(n === 1 ? { open } : {}) })
  }
  assert.deepEqual(errors, [])
  process.stdout.write(JSON.stringify({ samples, chrome: browser.version() }))
} finally {
  await browser.close()
}
