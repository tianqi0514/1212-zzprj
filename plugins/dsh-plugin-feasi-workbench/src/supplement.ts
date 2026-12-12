import { randomUUID } from './runtime.ts'
import type { JSONContent } from '@tiptap/core'
import { type Book, type Supplement, type Key, latest, update } from './domain.ts'

export type Inputs = {
  detail: string
  source: string
  total: string
  highest: string
  object: string
  stage: string
  anchor: string
  sourceVersion: string
  excerpt: string
}
type Action = 'create' | 'reuse' | 'edit'
type Binding = {
  blockId: string
  object: string
  stage: string
  total_floors: number | null
  highest_teaching_floor: number | null
  detail: string
  sourceVersion: string
  anchor: string
  excerpt: string
  action: Action
  basis: string
}
type Prior = Omit<Supplement, 'record'> & { record?: Binding; priorText: string }
export type SupplementRecord = Binding & { history: Prior[] }
export const emptyInputs: Inputs = {
  detail: '',
  source: '',
  total: '',
  highest: '',
  object: '',
  stage: '',
  anchor: '',
  sourceVersion: '',
  excerpt: '',
}
export function inputsFrom(value?: Supplement): Inputs {
  if (!value) return { ...emptyInputs }
  const r = value.record
  const prose = value.text.split('〔补充依据')[0]
  const floor = /地上共\s*(\d+)\s*层.*最高布置在第\s*(\d+)\s*层/.exec(prose)
  return {
    detail: r?.detail ?? prose,
    source: value.evidence,
    total: String(r?.total_floors ?? floor?.[1] ?? ''),
    highest: String(r?.highest_teaching_floor ?? floor?.[2] ?? ''),
    object: r?.object ?? '',
    stage: r?.stage ?? '',
    anchor: r?.anchor ?? '',
    sourceVersion: r?.sourceVersion ?? '',
    excerpt: r?.excerpt ?? '',
  }
}

function paragraph(node?: JSONContent) {
  if (node?.type !== 'paragraph') return ''
  return (node.content ?? []).map((p) => (p.type === 'text' ? p.text : '\ufffc')).join('')
}
function locate(chapter: Book['chapters'][number], saved: Supplement) {
  const blocks = chapter.body.content ?? []
  const id = saved.record?.blockId
  const matches = blocks.flatMap((node, index) =>
    (id ? node.attrs?.blockId === id : !!saved.text && paragraph(node) === saved.text) ? [index] : [],
  )
  return matches.length === 1 ? matches[0] : -1
}

// A manual source is a citation, never professional approval. Keep the evidence identity
// independent of the project ledger, so an unrelated change cannot unbind a floor record.
function basis(i: number, blockId: string, data: Inputs) {
  return JSON.stringify([
    i,
    blockId,
    data.source,
    data.sourceVersion,
    data.anchor,
    data.excerpt,
    data.object,
    data.stage,
    data.total,
    data.highest,
    data.detail,
  ])
}
function render(i: number, data: Inputs) {
  const prose =
    i === 4
      ? '本次补充材料记载，' +
        data.object +
        '地上共 ' +
        data.total +
        ' 层，主要教学用房最高布置在第 ' +
        data.highest +
        ' 层。' +
        (data.stage ? '学段为' + data.stage + '，适用条款另行核验。' : '学段及适用条款另行核验。')
      : data.detail
  const ref = [data.source, data.sourceVersion, data.anchor]
    .filter((x, j, a) => x && a.indexOf(x) === j)
    .join(' · ')
  return prose + '〔补充依据　' + ref + '，待核〕'
}
export function supplementStatus(book: Book, i: number) {
  const chapter = book.chapters[i]
  const saved = chapter?.supplement
  const index = saved ? locate(chapter, saved) : -1
  const invalid = (reason: string) => ({ bound: false, index, needsReview: true, reason })
  if (!saved) return invalid('待补资料')
  if (index < 0) return invalid('无法唯一定位补录段，请核对正文')
  if (!saved.evidence?.trim()) return invalid('资料出处缺失，请重新补录')
  if (paragraph(chapter.body.content?.[index]) !== saved.text) return invalid('补录段已手改，请核对原文')
  const record = saved.record
  const current = latest(book)
  const original = book.entries.find((entry) => entry.version === saved.ledger)
  if (!original) return invalid('补录对应的底账已丢失')
  if (!record) {
    if (current.version !== saved.ledger || !saved.text.includes(saved.evidence))
      return invalid('请补全原件信息并重新核对')
  } else {
    const data = inputsFrom(saved)
    if (!record.blockId || record.basis !== basis(i, record.blockId, data) || render(i, data) !== saved.text)
      return invalid('原件或定位已变更，请重新核对')
  }
  // Use only facts that affect the relevant evidence. Building storeys are read
  // directly from the cited plan, never inferred from classroom count or area.
  const dependencies: Key[] = i === 2 ? ['classes', 'size'] : i === 6 ? ['area', 'price'] : []
  const changed = dependencies.some((k) => original.facts[k] !== current.facts[k])
  return { bound: true, index, needsReview: changed, reason: changed ? '关联数据已变，请复核补录内容' : '' }
}

export function prepareSupplement(book: Book, i: number, raw: Inputs, action: Action): Supplement {
  const c = book.chapters[i],
    old = c?.supplement
  if (!c || ![2, 4, 6].includes(i) || c.lockedAt || !!old !== (action !== 'create'))
    throw Error('原稿已变化或已锁定，请重新核对')
  const status = supplementStatus(book, i)
  const version = latest(book).version
  if (old && status.index < 0) throw Error(status.reason)
  if (action === 'reuse' && (!old?.record || !status.bound || old.ledger === version))
    throw Error('请先核对补录原文与出处')
  const input = action === 'reuse' ? inputsFrom(old) : raw
  const data = { ...emptyInputs }
  for (const key of Object.keys(data) as (keyof Inputs)[]) data[key] = input[key]?.trim() ?? ''
  if (!data.source) throw Error('请填写资料出处')
  if (i === 4) {
    if (
      !/^\d+$/.test(data.total) ||
      !/^\d+$/.test(data.highest) ||
      Number(data.highest) < 1 ||
      Number(data.total) > 100 ||
      Number(data.highest) > Number(data.total)
    )
      throw Error('请分别核对总层数和主要教学用房最高所在层')
    data.object = data.object || '教学楼'
    data.total = String(+data.total)
    data.highest = String(+data.highest)
    data.detail = ''
  } else {
    if (!data.detail) throw Error('请填写补充内容')
    data.highest = data.total = data.object = data.stage = ''
  }
  const node = c.body.content?.[status.index]
  const blockId = old?.record?.blockId || node?.attrs?.blockId || 'supplement-' + randomUUID()
  const record: SupplementRecord = {
    blockId,
    action,
    sourceVersion: data.sourceVersion,
    anchor: data.anchor,
    excerpt: data.excerpt,
    object: data.object,
    stage: data.stage,
    detail: data.detail,
    total_floors: i === 4 ? Number(data.total) : null,
    highest_teaching_floor: i === 4 ? Number(data.highest) : null,
    basis: basis(i, blockId, data),
    history: [],
  }
  return { record, ledger: version, evidence: data.source, text: render(i, data) }
}

export function supplement(book: Book, i: number, base: number, change: Supplement): Book {
  const c = book.chapters[i]
  const old = c?.supplement,
    record = change.record
  if (!record || !c || c.lockedAt || base !== book.revision || change.ledger !== latest(book).version)
    throw Error('建议已过期或章节已锁定，请重新核对')
  const blocks = [...(c.body.content ?? [])]
  const index = old ? locate(c, old) : blocks.length
  if (old && (index < 0 || (old.record && old.record.blockId !== record.blockId)))
    throw Error('补录段已变化，请重新核对')
  if (!old && blocks.some((node) => node.attrs?.blockId === record.blockId)) throw Error('补录段重复，请重新核对')
  const checked = prepareSupplement(book, i, inputsFrom(change), record.action)
  const expected = basis(i, record.blockId, inputsFrom(checked))
  if (
    !record.blockId ||
    record.basis !== expected ||
    change.text !== checked.text ||
    change.evidence !== checked.evidence
  )
    throw Error('资料已变更，请重新预览')
  const before = blocks[index]
  const history = [...(old?.record?.history ?? [])]
  if (old) {
    if (before.type !== 'paragraph' || before.content?.some((n) => n.type !== 'text'))
      throw Error('补录段包含其他内容，请先核对正文')
    const { history: _, ...previous } = old.record ?? {}
    history.push({
      text: old.text,
      evidence: old.evidence,
      ledger: old.ledger,
      priorText: paragraph(before),
      record: old.record ? (previous as Binding) : undefined,
    })
  }
  if (!old || paragraph(before) !== change.text || before.attrs?.blockId !== record.blockId) {
    blocks[index] = {
      type: 'paragraph',
      attrs: { ...before?.attrs, blockId: record.blockId },
      content: [{ type: 'text', text: change.text }],
    }
  }
  const next = update(book, i, base, 'edit', { ...c.body, content: blocks })
  next.chapters[i] = { ...next.chapters[i], supplement: { ...change, record: { ...record, history } } }
  if (!supplementStatus(next, i).bound) throw Error('补录内容未能绑定，请核对原文与出处')
  return next
}
