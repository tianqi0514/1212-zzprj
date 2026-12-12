import { useState } from 'react'
import { ArrowRight, ChevronRight, LockKeyhole } from 'lucide-react'
import { contractStatus } from './contract.ts'
import {
  type Book,
  type Metric,
  blockers,
  calc,
  chapterNames,
  clauses,
  differences,
  fmt,
  info,
  latest,
  metricsFor,
  pending,
  pinned,
} from './domain.ts'
import { needs } from './coedit.tsx'
import './waves.css'

type Props = {
  book: Book
  openChapter: (index: number) => void
  fillChapter?: (index: number) => void
  openReview: () => void
  openFacts: () => void
  requestConfirm?: () => void
  resolveLock?: (index: number) => void
}

const sequence = [
  { title: '基础方案', scope: '第 2–5 章', ids: [1, 2, 3, 4] },
  { title: '测算与评估', scope: '第 6–9 章', ids: [5, 6, 7, 8] },
  { title: '概述与结论', scope: '第 1、10 章', ids: [0, 9] },
]

function inspect(book: Book, index: number, warnings: string[]) {
  const current = latest(book)
  const chapter = book.chapters[index]
  const problems = warnings.filter((w) => w.startsWith('第 ' + (index + 1) + ' 章'))
  const refs = metricsFor(book, index)
  const held = pending(book, index)
  const basis = pinned(book, index)
  const stale =
    basis.version !== current.version || (chapter.lockedAt != null && chapter.lockedAt !== basis.version)
  if (stale && !held.length) problems.push('取值版本异常，请核对底账')
  const blocks = chapter.body.content ?? []
  if (
    !blocks.some(
      (b) =>
        b.type === 'paragraph' &&
        b.content?.some((n) => n.type === 'metric' || (n.type === 'text' && n.text?.trim())),
    ) &&
    !problems.some((p) => p.includes('缺正文'))
  )
    problems.push('仅有标题或引文，缺正文')
  const broken = blocks.some((b) =>
    b.content?.some(
      (n) => n.type === 'source' && (!Number.isInteger(n.attrs?.ref) || !clauses[n.attrs?.ref - 1]),
    ),
  )
  if (broken) problems.push('资料编号无对应条目')
  return { index, problems, refs, held, basis, broken, stale, chapter }
}

// Only a local rehearsal. A blocked wave prevents admission to all later waves.
function rehearse(rows: ReturnType<typeof inspect>[], frozen: boolean) {
  const results: ('blocked' | 'waiting' | 'checked')[] = []
  let allowed = frozen
  for (const wave of sequence) {
    if (!allowed) {
      results.push('waiting')
      continue
    }
    const failed = wave.ids.some((i) => rows[i].problems.length > 0)
    results.push(failed ? 'blocked' : 'checked')
    allowed = !failed
  }
  return results
}

export function Waves({
  book,
  openChapter,
  fillChapter = openChapter,
  openReview,
  openFacts,
  requestConfirm,
  resolveLock,
}: Props) {
  const [version, setVersion] = useState<number>()
  const [changedOnly, setChangedOnly] = useState(false)
  const status = contractStatus(book)
  const frozen = status.facts && status.sections
  const current = latest(book)
  const history = book.entries.slice(0, -1).reverse()
  const base = history.find((e) => e.version === version) ?? history[0] ?? current
  const before = calc(base.facts)
  const after = calc(current.facts)
  const changed = differences(base.facts, current.facts)
  const warnings = blockers(book)
  const rows = book.chapters.map((_, i) => inspect(book, i, warnings))
  const affected = rows.filter((row) => row.refs.some((k) => changed.includes(k)) || row.held.length)
  const results = rehearse(rows, frozen)
  const stopped = results.indexOf('blocked')
  const firstIssue = stopped < 0 ? undefined : sequence[stopped].ids.find((i) => rows[i].problems.length)
  const fix = (index: number) =>
    rows[index].held.length && resolveLock ? resolveLock(index) : openChapter(index)
  const blockedByLock = firstIssue !== undefined && !!rows[firstIssue].held.length
  const firstLock = rows.find((r) => r.held.length)
  const old = rows.filter((r) => r.stale || r.held.length)
  const literal = warnings.filter((w) => w.includes('手写数值'))
  const supplemented = needs.filter(({ i }) => book.chapters[i].supplement?.evidence).length
  const rules = [
    ['引文原文', rows.some((r) => r.broken) ? '资料编号缺失' : '原文与版次待核'],
    ['数字来源', literal.length ? literal.length + ' 章含手写值' : '未发现手写量，来源待核'],
    ['资料缺口', supplemented + '/3 已补录，待专业复核'],
    ['证据分级', '材料等级与范本残留未核'],
    ['跨章一致', old.length ? old.length + ' 章版本待核' : '底账同版，结论未核'],
    ['强条覆盖', '适用清单与覆盖率未核'],
    ['人工保护', old.length ? old.length + ' 章保留旧值' : '无待合并差异'],
  ]
  const delta = (k: Metric, from = before) => info[k][0] + ' ' + fmt(from[k], k) + ' → ' + fmt(after[k], k)

  return (
    <div className="wv-root" role="region" aria-label="章节检查">
      <div className="wv-head">
        <div>
          <h2>章节检查</h2>
          <small>
            示例 · 底账 v{current.version} · 修订 {book.revision}
          </small>
        </div>
        <div className="wv-actions">
          <button onClick={openFacts}>查看底账</button>
          {!frozen ? (
            <button className="wv-primary" onClick={requestConfirm ?? openFacts}>
              确认本版并检查
            </button>
          ) : firstIssue !== undefined ? (
            <button className="wv-primary" onClick={() => fix(firstIssue)}>
              {blockedByLock ? '核对差异' : '处理第 ' + (firstIssue + 1) + ' 章'}
            </button>
          ) : (
            <button className="wv-primary" onClick={openReview}>
              前往审校交付
              <ArrowRight />
            </button>
          )}
        </div>
      </div>
      <div className="wv-body">
        <div className="wv-path">
          {sequence.map((wave, i) => {
            const state = results[i]
            const reason = !frozen
              ? '待确认'
              : state === 'waiting'
                ? '等待前序'
                : state === 'blocked'
                  ? '待处理'
                  : '已检查'
            return (
              <div key={wave.title} className="wv-wave">
                <b>{i + 1}</b>
                <div>
                  <strong>{wave.title}</strong>
                  <small>{wave.scope}</small>
                </div>
                <span className={'wv-badge wv-' + state}>{reason}</span>
                {i < 2 && <ArrowRight />}
              </div>
            )
          })}
        </div>
        <div role="status" className={'wv-summary' + (stopped >= 0 || firstLock ? ' wv-warning' : '')}>
          {!frozen ? (
            firstLock ? (
              <>
                第 {firstLock.index + 1} 章保留了旧值，人工锁定内容未改动。
                <button onClick={() => fix(firstLock.index)}>
                  核对差异
                  <ChevronRight />
                </button>
              </>
            ) : status.facts ? (
              '确认各章采用的方案后，自动检查全书。'
            ) : (
              '请确认项目数据和各章共用的方案，确认后自动检查。'
            )
          ) : firstIssue !== undefined ? (
            <span>
              检查暂停 · 第 {firstIssue + 1} 章
              {blockedByLock ? '仍保留旧值' : rows[firstIssue].problems[0].replace(/^第 [0-9]+ 章/, '')}。
            </span>
          ) : (
            '本地检查完成，专业意见仍待复核。'
          )}
        </div>
        <div className="wv-grid">
          <div>
            {history.length > 0 && (
              <>
                <div className="wv-sub">
                  <h3>底账变化</h3>
                  <label>
                    <select
                      aria-label="对比底账版本"
                      value={base.version}
                      onChange={(e) => setVersion(Number(e.target.value))}
                    >
                      {history.map((e) => (
                        <option key={e.version} value={e.version}>
                          底账 v{e.version}
                        </option>
                      ))}
                    </select>
                    <ArrowRight /> v{current.version}
                  </label>
                </div>
                <div className="wv-diff">
                  {changed.length ? changed.map((k) => <span key={k}>{delta(k)}</span>) : '两版取值一致'}
                  {!!changed.length && !changed.includes('cost') && (
                    <small>地上建安费试算仍为 {fmt(after.cost, 'cost')}</small>
                  )}
                </div>
              </>
            )}
            <div className="wv-sub">
              <h3>全书目录</h3>
              {!!affected.length && (
                <label>
                  <input
                    type="checkbox"
                    checked={changedOnly}
                    onChange={(e) => setChangedOnly(e.target.checked)}
                  />
                  只看有变化的 {affected.length} 章
                </label>
              )}
            </div>
            <div className="wv-list">
              {sequence.map((wave, w) =>
                wave.ids.map((i) => {
                  const r = rows[i]
                  if (changedOnly && affected.length && !affected.includes(r)) return null
                  const diffs = changed.filter((k) => r.refs.includes(k))
                  const mismatch = r.held.map((k) => delta(k, calc(r.basis.facts)))
                  return (
                    <button key={i} className="wv-row" onClick={() => fix(i)}>
                      <span className="wv-index">{String(i + 1).padStart(2, '0')}</span>
                      <div>
                        <strong>{chapterNames[i]}</strong>
                        {(diffs.length > 0 || mismatch.length > 0) && (
                          <small>
                            {mismatch.length
                              ? mismatch.join('，')
                              : diffs.map((k) => info[k][0]).join('、') + '已更新'}
                          </small>
                        )}
                        {r.problems
                          .filter((p) => !p.includes('锁定数据'))
                          .map((p) => (
                            <small className="wv-err" key={p}>
                              {p.replace(/^第 [0-9]+ 章有?/, '')}
                            </small>
                          ))}
                      </div>
                      <span className="wv-pin">
                        {r.chapter.lockedAt && <LockKeyhole />}v{r.basis.version}
                      </span>
                      <span className={'wv-badge ' + (r.problems.length ? 'wv-blocked' : '')}>
                        {r.held.length
                          ? '核对差异'
                          : r.problems.length
                            ? '待处理'
                            : results[w] === 'waiting'
                              ? '待检查'
                              : '已检查'}
                      </span>
                      <ChevronRight />
                    </button>
                  )
                }),
              )}
            </div>
          </div>
          <div>
            <div className="wv-sub">
              <h3>资料复核</h3>
              <small>
                已补录 {supplemented}/{needs.length}
              </small>
            </div>
            <div className="wv-list">
              {needs.map(({ i, name }) => (
                <button key={i} className="wv-risk" onClick={() => fillChapter(i)}>
                  <span className="wv-index">{String(i + 1).padStart(2, '0')}</span>
                  <span>{name}</span>
                  <small>{book.chapters[i].supplement?.evidence ? '待核实' : '补资料'}</small>
                  <ChevronRight />
                </button>
              ))}
            </div>
            <details className="wv-details">
              <summary>查看检查范围</summary>
              <div className="wv-list">
                {rules.map(([name, note], i) => (
                  <div key={name} className="wv-rule">
                    <span>V{i + 1}</span>
                    <strong>{name}</strong>
                    <small>{note}</small>
                  </div>
                ))}
              </div>
              <small className="wv-note">
                本地预检只读当前正文，按历史底账对比数值。未调用模型或核验标准原文。
              </small>
            </details>
          </div>
        </div>
      </div>
    </div>
  )
}
