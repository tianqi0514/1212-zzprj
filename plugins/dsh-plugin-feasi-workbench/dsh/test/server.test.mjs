import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createServer, request } from 'node:http'
import { mkdtempSync, rmSync } from 'node:fs'
import { join } from 'node:path'
import { once } from 'node:events'
import { apply } from '../index.js'
import { serverRoutes } from '../server.js'

const user = { username: '测试.user', enabled: true }
const owner = { principal: { kind: 'owner' } }
const origin = 'http://dsh.example.test:3080'
const auth = {
  getUserByPeer: peer => peer === owner ? user : null,
  authenticateRequest: req => req.headers.cookie === 'test=allowed' ? user : null,
  hasPermission: (u, permission) => u === user && permission === 'module.write'
}

test('Server RPC requires authenticated DSH identity with write module enabled', async t => {
  let rpc, routes
  const ctx = {
    on(channel, fn) { assert.equal(channel, 'webserver/request'); routes = fn },
    connection: { rpc: { handle(name, fn) { assert.equal(name, '/feasi-workbench-v2'); rpc = fn } } }
  }
  t.after(() => { delete globalThis.__DSH_FEASI_AUTH__ })
  assert.throws(() => apply(ctx, {mode:'server', publicOrigin: origin + '/extra'}))
  assert.throws(() => apply(ctx, {mode:'invalid'}))
  apply(ctx, { mode: 'server', publicOrigin: origin })
  assert.equal(typeof routes, 'function')
  const call = (peer, data = {}) => rpc('preview', data, null, peer)
  assert.equal((await call(owner)).ok, false)
  globalThis.__DSH_FEASI_AUTH__ = auth
  assert.equal((await call({...owner})).ok, false)
  assert.equal((await call(owner, {user:'admin'})).ok, false)
  assert.deepEqual((await call(owner)).value, {mode:'server', path:'/writing-v2/'})
})

test('Mounted gateway filters identities and paths, preserves bytes and refuses a lost backend', async t => {
  const root = mkdtempSync('/tmp/feasi-dsh-')
  const target = join(root, 'app.sock')
  const host = join(root, 'dsh.sock')
  const requests = []
  const worker = createServer(async (req, res) => {
    const chunks = []
    for await (const chunk of req) chunks.push(chunk)
    requests.push({url:req.url, headers:req.headers, body:Buffer.concat(chunks)})
    res.writeHead(200, { 'X-Layout':'%7B%7D', 'Set-Cookie':'not-allowed=1', 'X-Frame-Options':'DENY' })
    res.end(Buffer.from([0, 255, 16]))
  })
  const gateway = serverRoutes(origin, target)
  const dsh = createServer((req, res) => gateway(req, res, () => res.writeHead(204).end()))
  t.after(() => {
    dsh.close()
    if (worker.listening) worker.close()
    delete globalThis.__DSH_FEASI_AUTH__
    rmSync(root, {recursive:true,force:true})
  })
  await once(worker.listen(target), 'listening')
  await once(dsh.listen(host), 'listening')
  const call = (path, headers = {}, body = null) => new Promise((resolve, reject) => {
    const req = request({
      socketPath: host, path, agent: false, method: body ? 'POST' : 'GET',
      headers: {host:new URL(origin).host, cookie:'test=allowed', ...headers}
    }, async res => {
      const chunks = []
      for await (const c of res) chunks.push(c)
      resolve({status: res.statusCode, headers: res.headers, bytes: Buffer.concat(chunks)})
    })
    req.on('error',reject)
    req.end(body)
  })
  const base = '/writing-v2/'
  assert.equal((await call('/api/feasi')).status, 204)
  assert.equal((await call(base)).status, 503)
  globalThis.__DSH_FEASI_AUTH__ = auth
  assert.equal((await call(base, {cookie:'wrong=1'})).status, 401)
  assert.equal((await call(base, {host:'other.example'})).status, 403)
  assert.equal((await call(base, {'sec-fetch-site':'cross-site'})).status, 403)
  for (const resource of ['v2/login','v2/logout','v2/setup','v2/other']) {
    assert.equal((await call(base+resource)).status, 404)
  }
  globalThis.__DSH_FEASI_AUTH__ = {...auth, hasPermission: () => false}
  assert.equal((await call(base)).status, 403)
  globalThis.__DSH_FEASI_AUTH__ = auth
  const path = base + 'v2/projects'
  const data = Buffer.from([0, 0, 23, 255])
  assert.equal((await call(path, {'x-workbench':'v2'}, data)).status, 403)
  assert.equal((await call(path, {origin}, data)).status, 403)
  assert.equal(requests.length, 0)
  const page = await call(base)
  assert.equal(page.headers['x-frame-options'],'SAMEORIGIN')
  assert.equal(page.headers['set-cookie'],undefined)
  assert.match(page.headers['content-security-policy'],/frame-ancestors 'self'/)
  const response = await call(path, {origin,'x-workbench':'v2', 'x-feasi-actor':'someone', 'x-command-id':'abc'}, data)
  assert.equal(response.status,200)
  assert.equal(response.headers['x-layout'],'%7B%7D')
  assert.deepEqual(response.bytes,Buffer.from([0,255,16]))
  const saved = requests[1]
  assert.equal(saved.url,'/v2/projects')
  assert.equal(saved.headers['x-feasi-actor'],encodeURIComponent(user.username))
  assert.equal(saved.headers['x-command-id'],'abc')
  assert.equal(saved.headers.origin,'http://localhost')
  assert.equal(saved.headers.host,'localhost')
  assert.equal(saved.headers.cookie,undefined)
  assert.deepEqual(saved.body,data)
  await new Promise(resolve => worker.close(resolve))
  assert.equal((await call(base)).status,503)
})
