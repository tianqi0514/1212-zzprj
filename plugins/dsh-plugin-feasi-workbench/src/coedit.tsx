import { useState, useEffect, useRef } from 'react'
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
      <h3>本章指标</h3>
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
        返回正文 <ChevronRight />
      </button>
    </div>
  )
}

type Inputs = { detail: string; source: string; total: string; highest: string }
const empty: Inputs = { detail: '', source: '', total: '', highest: '' }
function readDraft(i: number) {
  try {
    const draft: Inputs = JSON.parse(sessionStorage.getItem('feasi.gap.' + i) ?? 'null')
    if (draft && Object.keys(empty).every((k) => typeof draft[k as keyof Inputs] === 'string')) return draft
  } catch {}
  return empty
}
type Suggestion = { base: number; value: Supplement }
export function Gap({
  book,
  i,
  expanded,
  open,
  accept,
  standards,
  unlock,
  needsMerge,
}: {
  book: Book
  i: number
  expanded: boolean
  open: (next: boolean) => void
  accept: (base: number, value: Supplement) => void
  standards: () => void
  unlock: () => void
  needsMerge: boolean
}) {
  const [data, setInputs] = useState(() => readDraft(i))
  const { detail, source, total, highest } = data
  const section = useRef<HTMLElement>(null)
  useEffect(() => {
    try {
      if (book.chapters[i].supplement) sessionStorage.removeItem('feasi.gap.' + i)
      else if (detail || source || total || highest)
        sessionStorage.setItem('feasi.gap.' + i, JSON.stringify({ detail, source, total, highest }))
      else sessionStorage.removeItem('feasi.gap.' + i)
    } catch {}
  }, [detail, source, total, highest, !!book.chapters[i].supplement, i])
  const [candidate, propose] = useState<Suggestion | null>(null)
  const need = needs.find((row) => row.i === i)
  const c = book.chapters[i]
  useEffect(() => {
    if (!expanded || !section.current) return
    const el = section.current
    const id = requestAnimationFrame(() => {
      el.querySelector<HTMLElement>('input,textarea,.co-proposal .primary')?.focus({ preventScroll: true })
      el.scrollIntoView({ block: 'nearest' })
    })
    return () => cancelAnimationFrame(id)
  }, [expanded, !!candidate, !!c.lockedAt])
  if (!need) return null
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
    <section className="co-gap" ref={section}>
      {has ? (
        <div className="co-line" title={has.evidence}>
          <Check />
          <b>已补录 · 待复核</b>
          <span>{has.ledger !== latest(book).version ? '底账已更新，请复核补录内容' : need.name}</span>
        </div>
      ) : (
        <button className="co-line" aria-expanded={expanded} onClick={() => open(!expanded)}>
          <FilePlus2 />
          <span>{need.name}</span>
          <b>{expanded ? '收起' : detail || source || total || highest ? '继续补充' : '补充资料'}</b>
          <ChevronRight />
        </button>
      )}
      {expanded &&
        !has &&
        (c.lockedAt ? (
          <div className="co-actions">
            本章已锁定
            <button className="secondary" onClick={unlock}>
              {needsMerge ? '核对差异' : '解锁本章'}
            </button>
          </div>
        ) : candidate ? (
          <div className="co-proposal">
            <b>追加到本章末尾</b>
            <ins>＋ {candidate.value.text}</ins>
            {stale && <p role="alert">原稿已更新。</p>}
            <div className="co-actions">
              <button onClick={() => propose(null)}>返回修改</button>
              <button
                className="primary"
                onClick={stale ? preview : () => accept(candidate.base, candidate.value)}
              >
                <Check />
                {stale ? '重新预览' : '接受补写'}
              </button>
            </div>
          </div>
        ) : (
          <div className="co-form">
            <p>
              {need.owner} · {floor ? '单体逐层用途表' : need.request}
            </p>
            {floor ? (
              <div className="co-fields">
                <label>
                  建筑总层数
                  <input
                    type="number"
                    min={1}
                    max={100}
                    value={total}
                    onChange={(e) => setInputs({ ...data, total: e.target.value })}
                  />
                </label>
                <label>
                  主要教学用房最高所在层
                  <input
                    type="number"
                    min={1}
                    max={+total || 100}
                    value={highest}
                    onChange={(e) => setInputs({ ...data, highest: e.target.value })}
                  />
                </label>
              </div>
            ) : (
              <label>
                补充内容
                <textarea
                  value={detail}
                  maxLength={500}
                  onChange={(e) => setInputs({ ...data, detail: e.target.value })}
                  placeholder={need.example}
                />
              </label>
            )}
            <label>
              资料出处
              <input
                placeholder="材料名称、页码或段落"
                maxLength={120}
                value={source}
                onChange={(e) => setInputs({ ...data, source: e.target.value })}
              />
            </label>
            {floor &&
              !valid &&
              ((total && (!Number.isInteger(+total) || +total < 1 || +total > 100)) ||
              (highest && (!Number.isInteger(+highest) || +highest < 1 || +highest > 100)) ? (
                <p role="alert">请输入 1 到 100 之间的整数。</p>
              ) : total && highest && +highest > +total ? (
                <p role="alert">最高所在层不能超过总层数。</p>
              ) : null)}
            <div className="co-actions">
              <button onClick={standards}>
                <FileSearch />
                查看技术标准
              </button>
              <button className="primary" disabled={!valid || !source.trim()} onClick={preview}>
                预览补写
              </button>
            </div>
          </div>
        ))}
    </section>
  )
}
