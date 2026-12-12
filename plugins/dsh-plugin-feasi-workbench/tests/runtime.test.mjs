import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { isDSHMount, workbenchPath, randomUUID, sha256Hex, draftStorageKey } from '../src/runtime.ts'
import { api, accountHeader, command } from '../src/api.ts'
import { ensureIds } from '../src/identity.ts'

test('prefix only the workbench mount and preserve query parameters', () => {
  const path = '/v2/projects/abc/jobs/def/events?after=19'
  for (const page of ['/', '/index.html', '/writing-v2-preview/', '/dsh/writing-v2/']) {
    assert.equal(isDSHMount(page), false)
    assert.equal(workbenchPath(path, page), path)
  }
  for (const page of ['/writing-v2/', '/writing-v2', '/writing-v2/index.html']) {
    assert.ok(isDSHMount(page))
    assert.equal(workbenchPath(path, page), '/writing-v2' + path)
  }
  for (const invalid of [
    'https://example.invalid/v2/session',
    '//foreign/v2/session',
    '/v2/../secret',
    '/v2/%2e%2e/secret',
    '/v2/abc%2fsecret',
    '/writing-v2/v2/session',
  ]) {
    assert.throws(() => workbenchPath(invalid, '/writing-v2/'))
  }
})

test('UUIDs, editor identities and full SHA-256 work without secure-context APIs', async () => {
  const secure = Object.getOwnPropertyDescriptor(globalThis, 'crypto')
  const random = crypto.getRandomValues.bind(crypto)
  try {
    Object.defineProperty(globalThis, 'crypto', { configurable: true, value: { getRandomValues: random } })
    const nodes = ensureIds({ type: 'doc', content: [{ type: 'paragraph' }, { type: 'paragraph' }] })
    const ids = [
      randomUUID(),
      command({ revision: 1 }).command_id,
      ...nodes.content.map((x) => x.attrs.blockId),
    ]
    assert.equal(new Set(ids).size, ids.length)
    for (const id of ids)
      assert.match(id, /^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/)
    for (const data of [Buffer.from('abc'), Buffer.alloc(0), Buffer.alloc(1100000, 0xef)]) {
      assert.equal(await sha256Hex(new Blob([data])), createHash('sha256').update(data).digest('hex'))
    }
    Object.defineProperty(globalThis, 'crypto', { configurable: true, value: {} })
    assert.throws(() => randomUUID())
  } finally {
    Object.defineProperty(globalThis, 'crypto', secure)
  }
})

test('mounted session requests pin the current account and do not follow redirects', async () => {
  const calls = [],
    previous = globalThis.fetch
  globalThis.location = { pathname: '/writing-v2/' }
  globalThis.fetch = async (url, init) => {
    calls.push({ url, init })
    return Response.json({ user: url.endsWith('/logout') ? null : '甲乙', setup: false, sso: true })
  }
  try {
    const session = await api('/v2/session')
    assert.ok(session.sso)
    await api('/v2/projects/x/documents/main/sections/1', { content: '合成' }, 'PATCH')
    assert.equal(calls[1].url, '/writing-v2/v2/projects/x/documents/main/sections/1')
    assert.equal(calls[1].init.headers['X-Expected-User'], encodeURIComponent('甲乙'))
    assert.equal(calls[1].init.headers['X-Workbench'], 'v2')
    assert.equal(calls[1].init.mode, 'same-origin')
    assert.equal(calls[1].init.redirect, 'error')
    assert.equal(calls[1].init.credentials, 'same-origin')
    await api('/v2/logout', {})
    assert.deepEqual(accountHeader(), {})
  } finally {
    globalThis.fetch = previous
    delete globalThis.location
  }
})

test('isolate drafts by mount, project and user, keep existing root drafts readable', () => {
  assert.equal(draftStorageKey('a', 'b', '/'), 'feasi-unsaved/a/b')
  const scoped = draftStorageKey('a', 'b', '/writing-v2/')
  assert.equal(scoped, draftStorageKey('a', 'b', '/writing-v2/index.html'))
  assert.notEqual(scoped, draftStorageKey('a', 'b', '/'))
  assert.notEqual(scoped, draftStorageKey('a', 'c', '/writing-v2/'))
  assert.notEqual(scoped, draftStorageKey('c', 'b', '/writing-v2/'))
})
