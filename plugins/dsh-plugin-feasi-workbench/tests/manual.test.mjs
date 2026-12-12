import { test } from 'node:test'
import assert from 'node:assert/strict'
import { manualFindings, keepManual } from '../src/manual.ts'
import { seed, update, publish, latest } from '../src/domain.ts'

const row = (...content) => ({ type: 'paragraph', attrs: { blockId: 'note-one', owner: 'human' }, content })
const text = (text) => ({ type: 'text', text })
function sample(...nodes) {
  const b = seed()
  const doc = { type: 'doc', content: [row(...nodes)] }
  return update(b, 4, 1, 'edit', doc)
}
test('手写值按原始节点偏移定位，可跨格式，保护历史与未绑定意见', () => {
  const b = sample(
    text('原方案按36班。'),
    { type: 'metric', attrs: { field: 'size' } },
    text('。建议按 '),
    { ...text('36'), marks: [{ type: 'bold' }] },
    text(' 班复核空间。'),
  )
  const next = publish(b, b.revision, { ...latest(b).facts, classes: 48 }, '演示比选')
  const [old, active] = manualFindings(next, 4)
  assert.equal(old.value, undefined)
  assert.equal(active.value, '48 班')
  assert.equal(active.sentence, '建议按 36 班复核空间。')
  assert.equal(active.start, '原方案按36班。〇。建议按 '.length)
  const after = keepManual(next, 4, old, '参见历史方案')
  assert.equal(manualFindings(after, 4).length, 1)
  assert.throws(() => keepManual(after, 4, active, '基线已变'), /重新核对/)
  assert.throws(() => keepManual(after, 4, manualFindings(after, 4)[0], '   '), /保留依据/)
  assert.equal(
    manualFindings(publish(after, after.revision, { ...latest(after).facts, classes: 50 }, '新比选'), 4)
      .length,
    2,
  )
})
