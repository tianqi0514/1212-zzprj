import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import vm from 'node:vm'
import { apply } from '../index.js'

const read = path => readFileSync(new URL('../' + path, import.meta.url), 'utf8')
const owner = { principal: { kind: 'owner' } }
const signal = new AbortController().signal

function mount(config) {
  let endpoint
  apply({ connection: { rpc: {
    handle(channel, handler) {
      assert.equal(channel, '/feasi-workbench-v2')
      assert.equal(endpoint, undefined)
      endpoint = handler
    }
  } } }, config)
  return endpoint
}

test('Only one owner RPC, no caller-selected URL or business data', async () => {
  const query = mount()
  assert.deepEqual(await query('preview', {}, signal, owner), {
    ok: true, value: { origin: 'http://127.0.0.1:4173' }
  })
  for (const peer of [undefined, {}, { principal: { kind: 'guest' } }, { ...owner, signal: AbortSignal.abort() }]) {
    assert.equal((await query('preview', {}, signal, peer)).ok, false)
  }
  assert.equal((await query('preview', {}, AbortSignal.abort(), owner)).ok, false)
  assert.equal((await query('write', {}, signal, owner)).ok, false)
  assert.equal((await query('preview', { project: 'a' }, signal, owner)).ok, false)
})

test('Literal IPv4 loopback address, unprivileged port and no other URL parts', async () => {
  for (const bad of [null, '', 'https://127.0.0.1:4173', 'http://localhost:4173',
    'http://127.0.0.1:1023', 'http://127.0.0.1:65536', 'http://127.0.0.1:4173/',
    'http://127.0.0.1:4173?x=y', 'http://user@127.0.0.1:4173', 'http://127.0.0.1:4173#part',
    'http://127.0.0.1:4173@other.invalid', 'http://0.0.0.0:4173']) {
    assert.throws(() => mount({ previewOrigin: bad }), TypeError)
  }
  const origin = 'http://127.0.0.1:4512'
  assert.deepEqual((await mount({ previewOrigin: origin })('preview', {}, signal, owner)).value, { origin })
})

function client(host = 'http://localhost:12345', credentialless = true, mockReply) {
  let registration, effect, state = [], cursor
  const slots = new Map()
  const window = {
    __ModuleLoader__: { load(def) { registration = def } },
    HTMLIFrameElement: { prototype: credentialless ? { credentialless: false } : {} },
    location: new URL(host)
  }
  const manifest = JSON.parse(read('package.json'))
  assert.equal(manifest.engines.dsh, '0.2.3-alpha.4')
  assert.ok(read(manifest.dsh.bundle.patch).includes('name: ' + manifest.name + '\n'))
  vm.runInNewContext(read(manifest.exports['./client']), { window, AbortController })
  assert.equal(registration.id, manifest.name)
  const plugin = registration.factory(dep => {
    assert.equal(dep, 'react')
    return {
      useState(initial) {
        const index = cursor++
        if (!(index in state)) state[index] = initial
        return [state[index], value => { state[index] = value }]
      },
      useEffect(fn) { effect = fn },
      useCallback(fn) { return fn },
      createElement: (type, props, ...children) => ({ type, props, children })
    }
  })
  const rpc = mockReply ?? mount()
  plugin.apply({
    slots: {
      inject: (_, fn) => fn(),
      register: (spec, view) => slots.set(spec.name, { spec, view })
    },
    connection: { rpc: { call(channel, method, payload, abort) {
      assert.equal(channel, '/feasi-workbench-v2')
      assert.equal(method, 'preview')
      assert.deepEqual(Object.keys(payload), [])
      return rpc(method, payload, abort, owner)
    } } }
  })
  const { spec, view } = slots.get('main')
  assert.equal(slots.get('sidebar.panellist').spec.id, spec.key)
  assert.equal(spec.key, 'feasi-workbench-v2')
  assert.equal(slots.get('sidebar.panellist').spec.order, 6)
  assert.equal(slots.get('sidebar.panellist').spec.label(), '推演写作 2.0')
  assert.equal(slots.size, 2)
  const props = spec.inject()
  const render = () => { cursor = 0; return view(props) }
  render()
  render.effect = () => effect()
  render.cleanup = render.effect()
  return render
}

test('Real module factory registers both slots and loads only after a click', async () => {
  const render = client()
  await new Promise(setImmediate)
  const welcome = render()
  assert.equal(welcome.type, 'section')
  welcome.children.find(el => el.type === 'button').props.onClick()
  const frame = render()
  assert.equal(frame.type, 'iframe')
  assert.equal(frame.props.src, undefined)
  assert.equal(frame.props.referrerPolicy, 'no-referrer')
  assert.equal(frame.props.sandbox, 'allow-scripts allow-same-origin allow-downloads')
  const element = {}
  frame.props.ref(element)
  assert.equal(element.src, 'http://127.0.0.1:4173/#dsh-embedded')
  assert.equal(element.credentialless, true)
})

test('Do not load the iframe on the same origin, a remote host, or unsupported browsers', async () => {
  for (const render of [client('http://127.0.0.1:4173'), client('http://127.0.0.1:4321'), client('http://other.invalid'),
    client('https://localhost:3333'), client(undefined, false)]) {
    await new Promise(setImmediate)
    assert.equal(render().props.role, 'alert')
  }
})

const server = { ok: true, value: { mode: 'server', path: '/writing-v2/' } }
const tick = () => new Promise(setImmediate)

test('Mock server RPC opens only the fixed same-origin app without removing SSO or PDF support', async () => {
  for (const host of ['https://dsh.invalid/', 'http://dsh.invalid:3080/']) {
    const render = client(host, false, async () => server)
    await tick()
    const view = render()
    assert.equal(view.type, 'iframe')
    assert.equal(view.props.title, '推演写作 2.0')
    assert.equal(view.props.src, '/writing-v2/')
    assert.equal(view.props.credentialless, undefined)
    assert.equal(view.props.sandbox, undefined)
    assert.equal(view.props.ref, undefined)
    assert.equal(view.props.referrerPolicy, 'no-referrer')
  }
})

test('Refuse invalid modes or mixed responses without a fallback to local preview', async () => {
  const origin = 'http://127.0.0.1:4173'
  for (const value of [
    null, {}, { mode: 'other', origin }, { mode: 'preview', origin }, { mode: null, origin },
    { ...server.value, origin }, { mode: 'server' }, { origin, path: '/writing-v2/' },
    ...['//other.invalid', 'https://dsh.invalid/writing-v2/', '/writing-v2', '/writing-v2/?user=someone',
      '/writing-v2/#dsh-embedded', '/writing-v2/../', '/writing-v2/%2e%2e/', '/v2/'].map(path => ({ mode: 'server', path }))
  ]) {
    const render = client(undefined, true, async () => ({ ok: true, value }))
    await tick()
    assert.equal(render().props.role, 'alert')
  }
  const nonWeb = client('file:///tmp/app', true, async () => server)
  await tick()
  assert.equal(nonWeb().props.role, 'alert')
})

test('Retry dropped or denied mock RPC and ignore unmounted responses', async () => {
  let n = 0
  const render = client('https://dsh.invalid', false, async () => {
    if (++n === 1) throw Error('untrusted response details')
    return server
  })
  await tick()
  const error = render()
  assert.equal(error.props.role, 'alert')
  assert.equal(JSON.stringify(error).includes('untrusted response details'), false)
  error.children.find(el => el.type === 'button').props.onClick()
  render()
  render.cleanup()
  render.effect()
  await tick()
  assert.equal(render().props.src, '/writing-v2/')
  const detached = client('https://dsh.invalid', false, async () => server)
  detached.cleanup()
  await tick()
  assert.notEqual(detached().type, 'iframe')
})
