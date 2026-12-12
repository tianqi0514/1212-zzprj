// Browser contract test: all navigation is fulfilled in memory; no live profile or server.
import { chromium } from '@playwright/test'
import { build } from 'esbuild'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import assert from 'node:assert/strict'
import { apply } from '../index.js'

const client = readFileSync(new URL('../client.js', import.meta.url), 'utf8')
const fixture = process.argv.includes('--fixture')
const preview = fixture
  ? '<!doctype html><body>Local workbench preview</body>'
  : readFileSync(new URL('../../dist/index.html', import.meta.url), 'utf8')
const entry = await build({
  stdin: {
    contents: `
      import React from 'react'
      import { createRoot } from 'react-dom/client'
      const slots = new Map()
      window.__ModuleLoader__ = { load(definition) {
        const plugin = definition.factory(() => React)
        plugin.apply({
          slots: {
            inject: (id, fn) => fn(),
            register: (spec, view) => slots.set(spec.name, { spec, view })
          },
          connection: { rpc: { call: (channel, method, data) => window.rpc(channel, method, data) } }
        })
        const { spec, view } = slots.get('main')
        const sidebar = slots.get('sidebar.panellist').spec
        if (sidebar.id !== spec.key || sidebar.order !== 6 || sidebar.label() !== '推演写作 2.0') throw Error('Slot mismatch')
        createRoot(document.querySelector('main')).render(React.createElement(view, spec.inject()))
      } }
    `,
    resolveDir: fileURLToPath(new URL('..', import.meta.url))
  },
  bundle: true, write: false, define: { 'process.env.NODE_ENV': '"production"' }
})
let call
apply({ connection: { rpc: { handle: (channel, fn) => { call = fn } } } })
const browser = await chromium.launch({ channel: process.env.PW_CHANNEL || 'chrome' })
try {
  const context = await browser.newContext({ serviceWorkers: 'block' })
  const shell = 'http://localhost:4231/'
  const target = 'http://127.0.0.1:4173/'
  await context.addCookies([{ name: 'testOnly', value: 'synthetic', url: shell }])
  const page = await context.newPage()
  const errors = []
  const seen = []
  page.on('pageerror', error => errors.push(error.message))
  page.setDefaultTimeout(6000)
  await page.route('**/*', async route => {
    const req = route.request()
    if (req.url() === shell) return route.fulfill({ contentType: 'text/html', body: '<main></main>' })
    if (req.url().split('#')[0] === target) {
      seen.push(await req.allHeaders())
      return route.fulfill({ contentType: 'text/html', body: preview })
    }
    return route.abort()
  })
  await page.exposeFunction('rpc', (channel, method, payload) => {
    assert.equal(channel, '/feasi-workbench-v2')
    return call(method, payload, new AbortController().signal, { principal: { kind: 'owner' } })
  })
  await page.goto(shell)
  await page.addScriptTag({ content: entry.outputFiles[0].text })
  await page.addScriptTag({ content: client })
  const open = page.getByRole('button', { name: '打开本地演示' })
  await open.waitFor()
  assert.equal(seen.length, 0)
  await open.click()
  const frame = page.frameLocator('iframe[title="推演写作 2.0 本地演示"]')
  await frame.locator(fixture ? 'body' : '#root > *').first().waitFor()
  assert.equal(seen.length, 1)
  assert.equal(seen[0].cookie, undefined)
  assert.equal(seen[0].referer, undefined)
  assert.deepEqual(await page.frame({ url: target + '#dsh-embedded' }).evaluate(() => {
    localStorage.setItem('test', 'ok')
    return [window.credentialless, document.cookie, localStorage.getItem('test')]
  }), [true, '', 'ok'])
  if (!fixture) {
    assert.equal(await frame.locator('.ds-rail').count(), 0, 'Nested DSH navigation')
    const tabs = frame.getByRole('navigation', { name: '推演写作模块' })
    const current = tabs.locator('button[aria-current="page"]')
    assert.equal(await current.innerText(), '报告共编')
    const trial = frame.getByLabel('试算值', { exact: true })
    assert.equal(await trial.inputValue(), '48')
    await trial.fill('49')
    await frame.locator('.diff strong').filter({hasText:'2,450'}).first().waitFor()
    await trial.fill('48')
    await frame.locator('.diff strong').filter({hasText:'2,400'}).first().waitFor()
    for (const label of ['项目事实', '技术标准', '三波次审校', '报告共编']) {
      await tabs.getByRole('button', { name: new RegExp('^' + label) }).click()
      await current.filter({ hasText: label }).waitFor()
    }
  }
  // Simulate the server contract separately. No live DSH, user account or network request.
  const server = await context.newPage()
  const base = 'https://dsh.invalid/'
  await context.addCookies([{ name: 'fixtureSso', value: 'synthetic', url: base, httpOnly: true, sameSite: 'Strict' }])
  const requests = []
  server.setDefaultTimeout(6000)
  server.on('pageerror', error => errors.push(error.message))
  await server.route('**/*', async route => {
    const req = route.request()
    if (req.url() === base) return route.fulfill({ contentType: 'text/html', body: '<main></main>' })
    if (req.url() !== base + 'writing-v2/') return route.abort()
    const headers = await req.allHeaders()
    requests.push({ method: req.method(), session: headers.cookie === 'fixtureSso=synthetic' })
    if (requests.length === 1) {
      return route.fulfill({ status: 503, contentType: 'text/html', body: 'temporary outage' })
    }
    return route.fulfill({ contentType: 'text/html', body:
      '<!doctype html><meta charset="utf-8"><meta name="feasi-service" content="v2">' +
      '<form action="/writing-v2/" method="POST"><button>验证表单</button></form>' +
      '<a download="synthetic.txt" href="data:text/plain,test">下载合成结果</a>' })
  })
  await server.exposeFunction('rpc', (channel, method, payload) => {
    assert.equal(channel, '/feasi-workbench-v2')
    assert.equal(method, 'preview')
    assert.deepEqual(payload, {})
    return { ok: true, value: { mode: 'server', path: '/writing-v2/' } }
  })
  await server.goto(base)
  await server.addScriptTag({ content: entry.outputFiles[0].text })
  await server.addScriptTag({ content: client })
  await server.getByRole('alert').getByRole('button', { name: '重试' }).click()
  const app = server.frameLocator('iframe[title="推演写作 2.0"]')
  await app.getByRole('button', { name: '验证表单' }).waitFor()
  const serviceFrame = server.locator('iframe')
  assert.equal(await serviceFrame.getAttribute('src'), '/writing-v2/')
  assert.equal(await serviceFrame.getAttribute('sandbox'), null)
  assert.equal(await serviceFrame.getAttribute('credentialless'), null)
  const posted = server.waitForResponse(r => r.url() === base + 'writing-v2/' && r.request().method() === 'POST')
  await app.getByRole('button', { name: '验证表单' }).click()
  await posted
  const download = server.waitForEvent('download')
  await app.getByText('下载合成结果').click()
  assert.equal((await download).suggestedFilename(), 'synthetic.txt')
  assert.deepEqual(requests, ['GET', 'GET', 'POST'].map(method => ({ method, session: true })))
  assert.deepEqual(errors, [])
  console.log('PASS', fixture ? 'fixture' : 'dist/index.html', 'with simulated DSH, local preview and same-origin service fixture')
} finally {
  await browser.close()
}
