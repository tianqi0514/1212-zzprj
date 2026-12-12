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
        if (slots.get('sidebar.panellist').spec.id !== spec.key) throw Error('Slot mismatch')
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
    if (req.url() === target) {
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
  await page.frameLocator('iframe').locator(fixture ? 'body' : '#root > *').first().waitFor()
  assert.equal(seen.length, 1)
  assert.equal(seen[0].cookie, undefined)
  assert.equal(seen[0].referer, undefined)
  assert.deepEqual(await page.frame({ url: target }).evaluate(() => {
    localStorage.setItem('test', 'ok')
    return [window.credentialless, document.cookie, localStorage.getItem('test')]
  }), [true, '', 'ok'])
  assert.deepEqual(errors, [])
  console.log('PASS', fixture ? 'fixture' : 'dist/index.html', 'with simulated DSH host, React and Chromium')
} finally {
  await browser.close()
}
