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

function client(host = 'http://localhost:12345', credentialless = true) {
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
  const rpc = mount()
  plugin.apply({
    slots: {
      inject: (_, fn) => fn(),
      register: (spec, view) => slots.set(spec.name, { spec, view })
    },
    connection: { rpc: { call(channel, method, payload, abort) {
      assert.equal(channel, '/feasi-workbench-v2')
      return rpc(method, payload, abort, owner)
    } } }
  })
  const { spec, view } = slots.get('main')
  assert.equal(slots.get('sidebar.panellist').spec.id, spec.key)
  assert.equal(slots.size, 2)
  const props = spec.inject()
  const render = () => { cursor = 0; return view(props) }
  render()
  effect()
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
