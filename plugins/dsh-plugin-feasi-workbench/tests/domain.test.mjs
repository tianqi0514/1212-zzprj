import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  seed,
  latest,
  pinned,
  pending,
  calc,
  publish,
  update,
  blockers,
  affected,
  plain,
  differences,
  initial,
} from '../src/domain.ts'
const changed = { ...initial, classes: 48 }
test('试算只读，班数影响规模和生均面积，不能单独推高建安费', () => {
  const a = seed(),
    copy = JSON.stringify(a)
  assert.deepEqual(differences(initial, changed), ['classes', 'seats', 'per'])
  assert.deepEqual(affected(a, changed), [0, 2, 4, 5, 9])
  assert.equal(calc(changed).seats, 2400)
  assert.equal(calc(changed).per, 11.67)
  assert.equal(calc(changed).cost, 15400)
  assert.equal(JSON.stringify(a), copy)
})
test('面积与单价分别驱动地上建安费', () => {
  assert.equal(calc({ ...initial, area: 30000 }).cost, 16500)
  assert.equal(calc({ ...initial, price: 4900 }).cost, 13720)
  assert.throws(() => calc({ ...initial, size: 0 }))
  assert.throws(() => calc({ ...initial, classes: 4.1 }))
})
test('版本与决策原因强校验，发布不改历史快照', () => {
  const a = seed()
  assert.throws(() => publish(a, 0, changed, '旧版'))
  assert.throws(() => publish(a, 1, changed, '  '))
  const b = publish(a, 1, changed, '调整')
  assert.equal(latest(a).version, 1)
  assert.equal(latest(b).version, 2)
  assert.equal(b.entries[0].facts.classes, 36)
  assert.match(plain(b.chapters[2].body, pinned(b, 2).facts), /2,400/)
})
test('锁定稿、持久化、过期建议及重复接受', () => {
  let a = update(seed(), 2, 1, 'lock')
  const b = JSON.parse(JSON.stringify(publish(a, a.revision, changed, 'test')))
  assert.equal(pending(b, 2).length, 3)
  assert.equal(pinned(b, 2).facts.classes, 36)
  assert.throws(() => update(b, 2, b.revision, 'unlock'))
  assert.throws(() => update(b, 2, b.revision, 'edit', b.chapters[2].body))
  const c = update(b, 2, b.revision, 'accept')
  assert.equal(pinned(c, 2).facts.classes, 48)
  assert.throws(() => update(c, 2, b.revision, 'accept'))
  assert.throws(() => update(c, 2, c.revision, 'accept'))
  assert.deepEqual(c.chapters[2].body, a.chapters[2].body)
})
test('空正文不能视为通过，锁定稿允许保留差异', () => {
  const b = update(seed(), 2, 1, 'edit', { type: 'doc', content: [] })
  assert.ok(blockers(b).some((x) => x.includes('缺正文')))
  assert.ok(blockers(b).some((x) => x.includes('演示')))
})

test('小数临界点按正数四舍五入，避免金额尾差', () => {
  assert.equal(calc({ ...initial, area: 28005, price: 5550 }).cost, 15542.78)
  assert.equal(calc({ ...initial, area: 28017 }).per, 15.57)
})
test('手写数量进入复核，不自动改值', () => {
  const a = seed()
  assert.equal(blockers(a).filter((s) => s.includes('手写数值')).length, 0)
  for (const text of ['采用 36 班', '三十六班', '1,800 个学位']) {
    const b = update(a, 2, a.revision, 'edit', {
      type: 'doc',
      content: [{ type: 'paragraph', content: [{ type: 'text', text }] }],
    })
    const next = publish(b, b.revision, changed, '合成')
    assert.ok(blockers(next).some((s) => s.includes('第 3 章有未绑定')))
    assert.equal(plain(next.chapters[2].body, changed), text)
  }
})

test('修改或删除已补段落后，补录凭据重新待核', () => {
  const book = seed()
  const c = book.chapters[4]
  c.supplement = { text: '待复核的人工补录', evidence: '合成材料第 7 页', ledger: 1 }
  const after = update(book, 4, book.revision, 'edit', c.body)
  assert.equal(after.chapters[4].supplement, undefined)
  assert.ok(book.chapters[4].supplement)
})

test('楼层补录只免重复提醒，手改、复制或换底账时仍提示核对', () => {
  const b = seed()
  const c = b.chapters[4]
  const text = '教学楼地上共 6 层，主要教学用房最高布置在第 4 层。〔补充依据　平面图，待核〕'
  c.supplement = { text, evidence: '平面图', ledger: 1 }
  const paragraph = { type: 'paragraph', content: [{ type: 'text', text }] }
  c.body.content.push(paragraph)
  const manual = (book) => blockers(book).some((w) => w.includes('手写数值'))
  assert.equal(manual(b), false)
  assert.ok(blockers(b).some((w) => w.includes('待核层位与依据')))
  assert.equal(manual(publish(b, b.revision, changed, '另一版')), true)
  c.body.content.push(paragraph)
  assert.equal(manual(b), true)
  c.body.content.pop()
  paragraph.content[0].text = text.replace('6 层', '7 层')
  assert.equal(manual(b), true)
})
