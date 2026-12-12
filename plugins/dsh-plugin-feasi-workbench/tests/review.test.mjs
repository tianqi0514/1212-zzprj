import { test } from 'node:test'
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { blockers, seed, update } from '../src/domain.ts'
import { reviewDoc } from '../src/word.ts'

const source = (ref) => ({ type: 'source', attrs: { ref } })
const text = (value) => ({ type: 'text', text: value })
const paragraph = (...content) => ({ type: 'paragraph', content })
const editThird = (...content) => {
  const book = seed()
  return update(book, 2, book.revision, 'edit', { type: 'doc', content })
}

for (const [name, blocks] of [
  ['空生成结果', []],
  ['仅有标题', [{ type: 'heading', content: [text('需求分析')] }]],
  ['空格、换行及不可见字符', [paragraph(text('　 \u00a0\u200b'), { type: 'hardBreak' })]],
  ['仅有有效引文', [paragraph(source(1))]],
  ['只有引文与标点', [paragraph(source(1), text('，'), source(2), text('。'))]],
  ['仅有失效引文', [paragraph(source(99))]],
]) {
  test(name + '应且仅应报一次第三章缺正文', () => {
    const warnings = blockers(editThird(...blocks))
    assert.deepEqual(
      warnings.filter((title) => title.includes('缺正文')),
      ['第 3 章缺正文'],
    )
  })
}

test('已有正文的失效引文单独披露，合法引用不误报', () => {
  const valid = paragraph(text('需求依据见任务书。'), source(1))
  assert.deepEqual(blockers(editThird(valid)), blockers(seed()))
  for (const ref of [0, -1, 1.5, 99, '1', null]) {
    const warnings = blockers(editThird(valid, paragraph(source(ref))))
    assert.equal(
      warnings.some((w) => w.includes('缺正文')),
      false,
    )
    assert.ok(
      warnings.some((w) => w.includes('第 3 章') && w.includes('资料编号')),
      String(ref),
    )
  }
})

test('审阅稿逐项披露待核清单，保留缺正文和失效引文两项', async () => {
  const book = editThird(paragraph(source(1), source(99)))
  const file = await reviewDoc(book)
  const list = execFileSync(
    'python3',
    [
      '-B',
      '-c',
      `
import io, sys, zipfile, xml.etree.ElementTree as et
with zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read())) as doc:
    xml = et.fromstring(doc.read("word/document.xml"))
for p in xml.findall(".//{*}p"):
    line = "".join(p.itertext())
    if line.startswith("• "):
        print(line[2:])
`,
    ],
    { input: new Uint8Array(await file.arrayBuffer()), encoding: 'utf8' },
  )
    .trim()
    .split('\n')
  assert.deepEqual(list, blockers(book))
  assert.ok(list.includes('第 3 章缺正文'))
  assert.ok(list.some((s) => s.includes('第 3 章') && s.includes('资料编号')))
})

test('审校问题保留同版定位，内容变化即使修订号相同也不复用旧结果', async () => {
  const { reviewIssues, reviewStamp } = await import('../src/review.ts')
  const book = editThird(paragraph(source(1)), paragraph(source(97), source(98)))
  book.chapters[2].body.content[1].attrs = { blockId: 'gap-source' }
  const snapshot = structuredClone(book)
  const issues = reviewIssues(book)
  assert.deepEqual(book, snapshot)
  assert.equal(new Set(issues.map((item) => item.id)).size, issues.length)
  assert.deepEqual(
    issues.map((item) => item.title),
    blockers(book),
  )
  assert.ok(issues.every((item) => item.draftStamp === reviewStamp(book) && item.ledgerVersion === 1))
  const broken = issues.find((item) => item.rule === 'invalid-source')
  assert.equal(broken.chapterIndex, 2)
  assert.equal(broken.action, 'open-chapter')
  assert.equal(broken.locations[0].blockId, 'gap-source')
  assert.deepEqual(broken.evidence, ['97', '98'])
  assert.ok(broken.stages.includes('wave'))
  assert.equal(issues.filter((item) => item.stages.includes('wave')).length, 2)
  assert.deepEqual(issues, reviewIssues(snapshot))
  snapshot.chapters[2].body.content[1] = paragraph(text('根据任务书说明需求。'), source(1))
  assert.notEqual(reviewStamp(book), reviewStamp(snapshot))
  assert.equal(
    reviewIssues(snapshot).some((issue) => issue.stages.includes('wave')),
    false,
  )
})
