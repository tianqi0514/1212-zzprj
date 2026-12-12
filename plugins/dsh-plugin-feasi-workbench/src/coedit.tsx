import { useState } from 'react'
import { FilePlus2, Check, ChevronRight, FileSearch } from 'lucide-react'
import { type Book, type Supplement, latest, metricsFor, info, calc, pinned, fmt, update } from './domain.ts'
import './coedit.css'

export const needs = [
  {
    i: 2,
    name: '区域学位缺口',
    owner: '教育主管部门',
    request: '请提供服务片区、预测年份、适龄人口和可用学位统计，注明统计口径。',
    example: '例如，服务范围仅包含街道北区，南区学位另计。',
  },
  {
    i: 4,
    name: '主要教学用房最高所在层',
    owner: '建筑设计单位',
    request: '请补充单体逐层用途表，注明学段、建筑总层数和主要教学用房最高所在层。',
    example: '分别填写总层数、最高所在层和出处',
  },
  {
    i: 6,
    name: '正式估算表与资金来源证明',
    owner: '建设单位、造价专业',
    request: '请提供完整估算表、单价基期、含税范围和资金来源证明。',
    example: '例如，现有估算只覆盖地上工程，其他费用待核。',
  },
]
export function wave(i: number) {
  return i === 0 || i === 9 ? 3 : i < 5 ? 1 : 2
}
export function supplement(b: Book, i: number, base: number, change: Supplement) {
  const chapter = b.chapters[i]
  if (
    !chapter ||
    chapter.lockedAt ||
    chapter.supplement ||
    base !== b.revision ||
    change.ledger !== latest(b).version ||
    !change.evidence.trim() ||
    !change.text.trim()
  )
    throw Error('建议已过期或章节已锁定，请重新核对')
  const body = {
    ...chapter.body,
    content: [
      ...(chapter.body.content ?? []),
      { type: 'paragraph', content: [{ type: 'text', text: change.text }] },
    ],
  }
  const next = update(b, i, base, 'edit', body)
  next.chapters[i] = { ...next.chapters[i], supplement: change }
  return next
}

export function Outline({ book, i, open }: { book: Book; i: number; open: () => void }) {
  const entry = pinned(book, i)
  const values = calc(entry.facts)
  const need = needs.find((row) => row.i === i)
  return (
    <div className="co-outline">
      <h3>章节骨架 · 第 {wave(i)} 波</h3>
      <p>按本章实际引用盘点当前资料。切换视图不会改写正文。</p>
      {metricsFor(book, i).map((k) => (
        <div key={k}>
          <b>{info[k][0]}</b>
          <span>{fmt(values[k], k)}</span>
        </div>
      ))}
      {need && (
        <p>
          {book.chapters[i].supplement ? '已补录待核' : '资料留白'}　{need.name} · {need.owner}
        </p>
      )}
      <button className="primary" onClick={open}>
        进入核心版 <ChevronRight />
      </button>
    </div>
  )
}

type Suggestion = { base: number; value: Supplement }
export function Gap({
  book,
  i,
  expanded,
  open,
  accept,
  standards,
}: {
  book: Book
  i: number
  expanded: boolean
  open: (next: boolean) => void
  accept: (base: number, value: Supplement) => void
  standards: () => void
}) {
  const [detail, fill] = useState(''),
    [source, refer] = useState(''),
    [total, setTotal] = useState(''),
    [highest, setHighest] = useState('')
  const [candidate, propose] = useState<Suggestion | null>(null)
  const need = needs.find((row) => row.i === i)
  const c = book.chapters[i]
  if (!need)
    return expanded ? (
      <div className="co-gap">示例未为本章配置补写资料。请在事实矩阵核对输入，或前往三波次查看关联变更。</div>
    ) : null
  const has = c.supplement
  const floor = i === 4
  const valid = floor
    ? Number.isInteger(+total) &&
      Number.isInteger(+highest) &&
      +highest >= 1 &&
      +highest <= +total &&
      +total <= 100
    : !!detail.trim()
  const stale = candidate && book.revision !== candidate.base
  function preview() {
    const text = floor
      ? '本次补充材料记载，教学楼地上共 ' +
        total +
        ' 层，主要教学用房最高布置在第 ' +
        highest +
        ' 层。学段及适用条款另行核验。'
      : detail.trim()
    propose({
      base: book.revision,
      value: {
        text: text + '〔补充依据　' + source.trim() + '，待核〕',
        evidence: source.trim(),
        ledger: latest(book).version,
      },
    })
  }
  return (
    <section className="co-gap">
      <div className="co-line">
        <FilePlus2 />
        <b>{has ? '已补录 · 待复核' : '资料留白'}</b>
        <span>{need.name}</span>
        {!has && (
          <button onClick={() => open(!expanded)}>
            {expanded ? '收起' : '补充资料'}
            <ChevronRight />
          </button>
        )}
      </div>
      {has ? (
        <p>
          取自 {has.evidence}，编入时为底账 v{has.ledger}。
          {has.ledger !== latest(book).version
            ? '底账已变化，需回看补录内容。'
            : '原始材料和适用条件仍需核查。'}
        </p>
      ) : (
        <p>
          {need.request}　责任方 · {need.owner}
        </p>
      )}
      {expanded &&
        !has &&
        (c.lockedAt ? (
          <p>人工锁定中。需先完成差异核对并解除本章锁定。</p>
        ) : candidate ? (
          <div className="co-proposal">
            <b>补写建议 · 人工材料整理</b>
            <p>保留原文，在本章末尾追加以下一段。</p>
            <ins>＋ {candidate.value.text}</ins>
            {stale && <p role="alert">原稿已变更，请重新生成建议。</p>}
            <div className="co-actions">
              <button onClick={() => propose(null)}>拒绝并返回</button>
              <button
                className="primary"
                disabled={!!stale}
                onClick={() => accept(candidate.base, candidate.value)}
              >
                <Check />
                接受补写
              </button>
            </div>
          </div>
        ) : (
          <div className="co-form">
            {floor ? (
              <div className="co-fields">
                <label>
                  建筑总层数
                  <input
                    type="number"
                    min={1}
                    max={100}
                    value={total}
                    onChange={(e) => setTotal(e.target.value)}
                  />
                </label>
                <label>
                  主要教学用房最高所在层
                  <input
                    type="number"
                    min={1}
                    max={+total || 100}
                    value={highest}
                    onChange={(e) => setHighest(e.target.value)}
                  />
                </label>
              </div>
            ) : (
              <label>
                补充内容
                <textarea
                  value={detail}
                  maxLength={500}
                  onChange={(e) => fill(e.target.value)}
                  placeholder={need.example}
                />
              </label>
            )}
            <label>
              材料名称及原文位置
              <input
                placeholder="例如，合成方案说明第 8 页"
                maxLength={120}
                value={source}
                onChange={(e) => refer(e.target.value)}
              />
            </label>
            {floor && !valid && (
              <p>两个层数都需填写正整数，最高所在层不能超过总层数。演示范围为 1–100 层。</p>
            )}
            <div className="co-actions">
              <button onClick={standards}>
                <FileSearch />
                查看技术标准
              </button>
              <button className="primary" disabled={!valid || !source.trim()} onClick={preview}>
                预览补写建议
              </button>
            </div>
          </div>
        ))}
    </section>
  )
}
