import { useState, useEffect, useRef } from 'react'
import { FilePlus2, Check, ChevronRight, FileSearch } from 'lucide-react'
import { type Book, type Supplement, latest, metricsFor, info, calc, pinned, fmt } from './domain.ts'
import { emptyInputs, inputsFrom, prepareSupplement, supplementStatus, type Inputs } from './supplement.ts'
export { supplement } from './supplement.ts'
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

function readDraft(i: number, scope: string, fallback: Inputs) {
  try {
    const draft = JSON.parse(sessionStorage.getItem('feasi.gap.' + i) ?? 'null')
    if (draft && (draft.scope ?? '') === scope) {
      const values = { ...emptyInputs }
      for (const key of Object.keys(values) as (keyof Inputs)[])
        if (typeof draft[key] === 'string') values[key] = draft[key]
      return values
    }
  } catch {}
  return fallback
}
function Evidence({ value }: { value: Supplement }) {
  const record = value.record
  return (
    <div className="co-evidence">
      <strong>{value.evidence || '资料出处缺失'}</strong>
      <p>
        {[record?.sourceVersion || '版次待核', record?.anchor || '定位见资料出处', '底账 v' + value.ledger].join(
          ' · ',
        )}
      </p>
      {record?.total_floors != null && (
        <p>
          {record.object} · {record.stage || '学段待核'} · 共 {record.total_floors} 层，主要教学用房最高第{' '}
          {record.highest_teaching_floor} 层
        </p>
      )}
      {record?.excerpt ? <blockquote>{record.excerpt}</blockquote> : <p>仅登记了资料出处，未附原件。</p>}
      {!!record?.history.length && (
        <details>
          <summary>修改记录 · {record.history.length}</summary>
          {record.history
            .slice()
            .reverse()
            .map((past, index) => (
              <div key={index}>
                <small>
                  底账 v{past.ledger} · {past.evidence} {past.record?.sourceVersion} {past.record?.anchor}
                </small>
                <p>{past.priorText}</p>
                {past.record?.excerpt && <blockquote>{past.record.excerpt}</blockquote>}
              </div>
            ))}
        </details>
      )}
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
  const c = book.chapters[i]
  const has = c.supplement
  const record = has?.record
  const scope = record ? record.blockId + '@' + record.history.length : has ? 'old:' + has.ledger : ''
  const [data, setInputs] = useState(() => readDraft(i, scope, inputsFrom(has)))
  const { detail, source, total, highest } = data
  const [viewing, view] = useState(false)
  const [editing, edit] = useState(false)
  const [error, report] = useState('')
  const active = has ? editing : expanded
  const section = useRef<HTMLElement>(null)
  const draftChanged = JSON.stringify(data) !== JSON.stringify(inputsFrom(has))
  useEffect(() => {
    try {
      if (draftChanged) sessionStorage.setItem('feasi.gap.' + i, JSON.stringify({ ...data, scope }))
      else sessionStorage.removeItem('feasi.gap.' + i)
    } catch {}
  }, [data, draftChanged, i, scope])
  const [candidate, propose] = useState<Suggestion | null>(null)
  const need = needs.find((row) => row.i === i)
  useEffect(() => {
    if (!active || !section.current) return
    const el = section.current
    const id = requestAnimationFrame(() => {
      el.querySelector<HTMLElement>(
        '.co-form input:not([type=file]),.co-form textarea,.co-proposal .primary',
      )?.focus({ preventScroll: true })
      el.scrollIntoView({ block: 'nearest' })
    })
    return () => cancelAnimationFrame(id)
  }, [active, !!candidate, !!c.lockedAt])
  if (!need) return null
  const status = supplementStatus(book, i)
  const oldParagraph = c.body.content?.[status.index]?.content?.map((n) => n.text ?? '〔引用〕').join('')
  const canReuse = !!record && status.bound && has?.ledger !== latest(book).version
  const reuse = candidate?.value.record?.action === 'reuse'
  const floor = i === 4
  const valid = floor
    ? /^\d+$/.test(total) &&
      /^\d+$/.test(highest) &&
      Number.isInteger(+total) &&
      Number.isInteger(+highest) &&
      +highest >= 1 &&
      +highest <= +total &&
      +total <= 100
    : !!detail.trim()
  const stale = candidate && book.revision !== candidate.base
  function preview(reuseSaved = false) {
    try {
      const value = prepareSupplement(book, i, data, reuseSaved ? 'reuse' : has ? 'edit' : 'create')
      propose({ base: book.revision, value })
      report('')
      edit(true)
    } catch (e) {
      report((e as Error).message)
    }
  }
  function change(k: keyof Inputs, value: string) {
    report('')
    setInputs((prev) => {
      const result = { ...prev, [k]: value }
      if (record && ['source', 'sourceVersion', 'anchor'].includes(k) && result.excerpt === record.excerpt)
        result.excerpt = ''
      if (k === 'source' && record && result.anchor === record.anchor) result.anchor = ''
      return result
    })
  }
  function close() {
    propose(null)
    edit(false)
    report('')
    if (!has) open(false)
  }
  return (
    <section className="co-gap" ref={section}>
      {has ? (
        <>
          <div className="co-line">
            <Check />
            <span>{need.name}</span>
            <b>{status.bound ? '已补录 · 待复核' : '需重新核对'}</b>
          </div>
          <p>{status.reason || '底账 v' + has.ledger + ' · ' + has.evidence}</p>
          <div className="co-links">
            <button aria-expanded={viewing} onClick={() => view(!viewing)}>
              {viewing ? '收起原件' : '查看原件'}
            </button>
            {!active &&
              (c.lockedAt ? (
                <button onClick={unlock}>{needsMerge ? '核对差异' : '解锁本章'}</button>
              ) : (
                <>
                  {canReuse && <button onClick={() => preview(true)}>沿用资料</button>}
                  <button
                    onClick={() => {
                      view(false)
                      edit(true)
                    }}
                  >
                    修改资料
                  </button>
                </>
              ))}
            {active && <button onClick={close}>取消</button>}
          </div>
          {viewing && <Evidence value={has} />}
        </>
      ) : (
        <button className="co-line" aria-expanded={expanded} onClick={() => open(!expanded)}>
          <FilePlus2 />
          <span>{need.name}</span>
          <b>{expanded ? '收起' : detail || source || total || highest ? '继续补充' : '补充资料'}</b>
          <ChevronRight />
        </button>
      )}
      {error && <p role="alert">{error}</p>}
      {active &&
        (c.lockedAt ? (
          <div className="co-actions">
            本章已锁定
            <button className="secondary" onClick={unlock}>
              {needsMerge ? '核对差异' : '解锁本章'}
            </button>
          </div>
        ) : candidate ? (
          <div className="co-proposal">
            <b>{reuse ? '沿用至底账 v' + latest(book).version : has ? '替换原补录段' : '追加到本章末尾'}</b>
            {has && !reuse && <del>{oldParagraph}</del>}
            <ins>{candidate.value.text}</ins>
            {reuse && <p>保留原文与出处，专业结论仍待复核。</p>}
            {stale && <p role="alert">原稿已更新。</p>}
            <div className="co-actions">
              <button onClick={() => propose(null)}>{reuse ? '修改资料' : '返回修改'}</button>
              <button
                className="primary"
                onClick={stale ? () => preview(reuse) : () => accept(candidate.base, candidate.value)}
              >
                <Check />
                {stale ? '重新预览' : reuse ? '确认沿用' : has ? '确认修改' : '接受补写'}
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
                onChange={(e) => change('source', e.target.value)}
              />
            </label>
            <details className="co-metadata" open={!!has || undefined}>
              <summary>{floor ? '单体、学段与原件信息' : '原件信息'}</summary>
              {floor && (
                <div className="co-fields">
                  <label>
                    建筑单体
                    <input
                      maxLength={80}
                      value={data.object}
                      placeholder="教学楼"
                      onChange={(e) => change('object', e.target.value)}
                    />
                  </label>
                  <label>
                    适用学段
                    <input
                      maxLength={40}
                      value={data.stage}
                      placeholder="待核"
                      onChange={(e) => change('stage', e.target.value)}
                    />
                  </label>
                </div>
              )}
              <div className="co-fields">
                <label>
                  原件版本
                  <input
                    maxLength={60}
                    value={data.sourceVersion}
                    placeholder="版次或日期"
                    onChange={(e) => change('sourceVersion', e.target.value)}
                  />
                </label>
                <label>
                  原件定位
                  <input
                    maxLength={120}
                    value={data.anchor}
                    placeholder="页码、表格或行号"
                    onChange={(e) => change('anchor', e.target.value)}
                  />
                </label>
              </div>
              <label>
                原件摘录
                <textarea
                  maxLength={3000}
                  value={data.excerpt}
                  placeholder="粘贴对应原文，供后续核对"
                  onChange={(e) => change('excerpt', e.target.value)}
                />
              </label>
            </details>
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
              <button className="primary" disabled={!valid || !source.trim()} onClick={() => preview()}>
                {has ? '预览修改' : '预览补写'}
              </button>
            </div>
          </div>
        ))}
    </section>
  )
}
