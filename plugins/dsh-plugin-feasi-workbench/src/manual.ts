import { calc, fmt, info, latest, type Book, type Metric } from './domain.ts'
import { supplementStatus } from './supplement.ts'
import type { JSONContent } from '@tiptap/core'

export type ManualFinding = {
  id: string
  blockIndex: number
  blockId: string
  start: number
  end: number
  text: string
  sentence: string
  sentenceStart: number
  metric?: Metric
  value?: string
  version: number
  revision: number
  blockBase: string
}
export type ManualDecision = Pick<ManualFinding, 'id' | 'blockId' | 'blockBase' | 'version' | 'sentence'> & {
  reason: string
}
const quantity =
  /([0-9０-９一二三四五六七八九十百千万零两〇]+(?:[,.，．][0-9０-９]+)*)\s*(㎡\/生|元\/㎡|万元|班|人|个|名|学位|㎡|m²|m2|平方米|元|层|亩|%|％)/giu

// Inline atoms count as one ProseMirror unit. Never search or rewrite rendered HTML.
function inlineText(block: JSONContent) {
  return (block.content ?? [])
    .map((n) => (n.type === 'text' ? n.text : n.type === 'hardBreak' ? '\n' : '\ufffc'))
    .join('')
}
function identify(unit: string, prefix: string, after: string): Metric | undefined {
  if (unit === '班' && !/班级编号|第\s*$/.test(prefix)) return 'classes'
  if (unit === '人' && /班额|每班/.test(prefix)) return 'size'
  if (unit === '个' && /^\s*学位/.test(after)) return 'seats'
  if (unit === '万元' && /地上建安/.test(prefix)) return 'cost'
  if (unit === '元/㎡' && /单价/.test(prefix)) return 'price'
  if (unit === '㎡/生' && /生均/.test(prefix)) return 'per'
  if (['㎡', 'm²', 'm2', '平方米'].includes(unit)) {
    if (/用地面积/.test(prefix)) return 'land'
    if (/地上建筑面积/.test(prefix)) return 'area'
  }
}
export function manualFindings(book: Book, i: number): ManualFinding[] {
  const c = book.chapters[i],
    entry = latest(book),
    values = calc(entry.facts)
  const supplement = i === 4 && c.supplement ? supplementStatus(book, i) : null
  const result: ManualFinding[] = []
  for (const [blockIndex, block] of (c.body.content ?? []).entries()) {
    if (!['paragraph', 'heading'].includes(block.type ?? '')) continue
    if (supplement?.bound && supplement.index === blockIndex) continue
    const blockId = block.attrs?.blockId || 'ch' + i + '-' + blockIndex
    const raw = inlineText(block),
      blockBase = JSON.stringify(block.content)
    for (const m of raw.matchAll(quantity)) {
      const start = m.index,
        end = start + m[0].length
      const from =
        raw
          .slice(0, start)
          .split(/[。！？；\n]/)
          .at(-1) ?? ''
      const suffix = raw.slice(end).match(/^[^。！？；\n]*[。！？；]?/)?.[0] ?? ''
      const sentence = from + m[0] + suffix
      const clause = from.split(/[，,]/).at(-1) ?? ''
      const metric = identify(m[2], clause, suffix)
      const id = blockId + '@' + start + '-' + end
      if (c.decisions?.some((d) => d.id === id && d.version === entry.version && d.blockBase === blockBase))
        continue
      // Show a comparison instead of suggesting that historical figures are wrong.
      const comparison = /原方案|原任务书|历史|曾按|比选|备选|原为|原定/.test(clause)
      const value = metric && !comparison ? fmt(values[metric], metric) : undefined
      result.push({
        id,
        blockId,
        blockIndex,
        blockBase,
        version: entry.version,
        revision: book.revision,
        start,
        end,
        text: m[0],
        sentence,
        sentenceStart: from.length,
        metric,
        value,
      })
    }
  }
  return result
}
export function keepManual(book: Book, i: number, item: ManualFinding, reason: string): Book {
  const c = book.chapters[i]
  const fresh = manualFindings(book, i).find((f) => f.id === item.id && f.blockBase === item.blockBase)
  if (!fresh || fresh.version !== item.version || book.revision !== item.revision || c.lockedAt)
    throw Error('原稿已变化或已锁定，请重新核对')
  if (!reason.trim() || reason.length > 240) throw Error('请填写保留依据，最多 240 字')
  const { id, blockId, blockBase, version, sentence } = fresh
  const decision = { id, blockId, blockBase, version, sentence, reason: reason.trim() }
  return {
    ...book,
    revision: book.revision + 1,
    chapters: book.chapters.map((ch, n) =>
      n !== i
        ? ch
        : {
            ...ch,
            revision: ch.revision + 1,
            decisions: [...(ch.decisions ?? []), decision],
          },
    ),
  }
}
export function recommendation(item: ManualFinding) {
  return item.value && item.metric ? info[item.metric][0] + ' · 底账 v' + item.version : '需要核实用途和出处'
}
