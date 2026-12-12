import { test } from 'node:test'
import assert from 'node:assert/strict'
import { seed, latest, publish, update } from '../src/domain.ts'
import { prepareSupplement, supplement, supplementStatus } from '../src/supplement.ts'

const input = {
  total: '6',
  highest: '4',
  source: '合成逐层用途表',
  object: '教学楼 A',
  stage: '初中',
  anchor: '第 7 页，第 4 行',
  sourceVersion: 'A 版',
  excerpt: '示例原文。教学楼共六层，主要教学用房最高设在第四层。',
  detail: '',
}
function save(book = seed(), values = input, mode = 'create') {
  const next = prepareSupplement(book, 4, values, mode)
  return supplement(book, 4, book.revision, next)
}
function change(b) {
  return publish(b, b.revision, { ...latest(b).facts, classes: 48 }, '合成比选，仅调整班数')
}

test('先补层数再发布班数，保留同一处证据，沿用与专业核准分离', () => {
  const b = save()
  const c = change(b)
  const old = c.chapters[4].supplement
  assert.equal(old.record.highest_teaching_floor, 4)
  assert.equal(old.record.total_floors, 6)
  assert.equal(old.record.object, '教学楼 A')
  assert.equal(old.record.stage, '初中')
  assert.equal(old.record.anchor, input.anchor)
  assert.equal(old.record.sourceVersion, 'A 版')
  assert.equal(supplementStatus(c, 4).bound, true)
  assert.equal(supplementStatus(c, 4).needsReview, false)
  const next = save(c, input, 'reuse')
  assert.equal(old.ledger, 1)
  assert.equal(next.chapters[4].supplement.ledger, 2)
  assert.equal(next.chapters[4].supplement.record.history[0].ledger, 1)
  assert.equal(next.chapters[4].supplement.record.blockId, old.record.blockId)
  assert.match(next.chapters[4].supplement.text, /待核/)
  assert.deepEqual(next.chapters[4].body, c.chapters[4].body)
  assert.throws(() => save(next, input, 'reuse'))
})

test('原件修订同一段，保留旧版、定位和周围手写内容，重复确认不能重复追加', () => {
  const b = save()
  const chapter = b.chapters[4]
  const after = {
    type: 'paragraph',
    attrs: { blockId: 'manual' },
    content: [{ type: 'text', text: '总工的意见' }],
  }
  chapter.body.content.push(after)
  const replacement = { ...input, sourceVersion: 'B 版', anchor: '第 8 页', highest: '5', excerpt: '修订版原文' }
  const change = prepareSupplement(b, 4, replacement, 'edit')
  const next = supplement(b, 4, b.revision, change)
  const updated = next.chapters[4]
  assert.equal(updated.body.content.length, chapter.body.content.length)
  assert.deepEqual(updated.body.content.at(-1), after)
  assert.match(updated.body.content.at(-2).content[0].text, /第 5 层/)
  assert.equal(updated.supplement.record.history[0].record.sourceVersion, 'A 版')
  assert.equal(updated.supplement.record.history[0].record.excerpt, input.excerpt)
  assert.equal(updated.supplement.record.sourceVersion, 'B 版')
  assert.equal(supplementStatus(next, 4).bound, true)
  assert.throws(() => supplement(next, 4, b.revision, change))
  assert.throws(() => save(next))
})

test('手改层数、删除证据、篡改版本或换锚点后不能直接沿用', () => {
  for (const alter of [
    (c) => (c.body.content.at(-1).content[0].text = c.supplement.text.replace('6 层', '8 层')),
    (c) => (c.supplement.evidence = ''),
    (c) => (c.supplement.record.anchor = '第 9 页'),
    (c) => (c.supplement.record.sourceVersion = 'B 版'),
    (c) => (c.supplement.record.excerpt = '新原件'),
    (c) => (c.supplement.record.stage = '小学'),
    (c) => (c.supplement.record.highest_teaching_floor = 7),
    (c) => c.body.content.pop(),
  ]) {
    const book = change(save())
    alter(book.chapters[4])
    assert.equal(supplementStatus(book, 4).bound, false)
    assert.throws(() => save(book, input, 'reuse'))
  }
})
test('粘贴副本不能冒领补录证据，重复块 ID 要求重新定位', () => {
  const b = save(),
    c = b.chapters[4]
  const source = c.body.content.at(-1)
  const other = structuredClone(source)
  other.attrs.blockId = 'paste'
  c.body.content.unshift(other)
  assert.equal(supplementStatus(b, 4).index, c.body.content.length - 1)
  const next = save(b, { ...input, highest: '3' }, 'edit')
  assert.deepEqual(next.chapters[4].body.content[0], other)
  other.attrs.blockId = source.attrs.blockId
  assert.equal(supplementStatus(b, 4).bound, false)
  assert.throws(() => save(b, input, 'edit'))
})
test('仅总层数、越界、无依据、锁定章节与过期预览都不允许写入', () => {
  for (const extra of [
    { highest: '' },
    { highest: '7' },
    { highest: '1.5' },
    { total: '0' },
    { total: '101' },
    { source: ' ' },
  ]) {
    assert.throws(() => save(seed(), { ...input, ...extra }))
  }
  const b = seed()
  const candidate = prepareSupplement(b, 4, input, 'create')
  const newer = change(b)
  assert.throws(() => supplement(newer, 4, newer.revision, candidate))
  const locked = update(b, 4, b.revision, 'lock')
  assert.throws(() => supplement(locked, 4, locked.revision, candidate))
})
