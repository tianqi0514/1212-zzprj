import { useState } from 'react'
import { ArrowRight, ChevronRight, LockKeyhole, Play } from 'lucide-react'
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
import './waves.css'

type Props = {
  book: Book
  openChapter: (index: number) => void
  openReview: () => void
  openFacts: () => void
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

export function Waves({ book, openChapter, openReview, openFacts }: Props) {
  const [version, setVersion] = useState<number>()
  const [changedOnly, setChangedOnly] = useState(false)
  const [run, setRun] = useState<{ key: string; results: ReturnType<typeof rehearse> }>()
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
  const key = JSON.stringify([book.revision, current.version, base.version, status.facts, status.sections])
  const results = run?.key === key ? run.results : undefined
  const stopped = results?.indexOf('blocked') ?? -1
  const errors = rows.filter((r) => r.problems.length)
  const firstIssue = stopped < 0 ? undefined : sequence[stopped].ids.find((i) => rows[i].problems.length)
  const old = rows.filter((r) => r.stale || r.held.length)
  const literal = warnings.filter((w) => w.includes('手写数值'))
  const unresolved = warnings.filter((w) => !w.startsWith('第 '))
  const supplemented = [2, 4, 6].filter((i) => book.chapters[i].supplement?.evidence).length
  const rules = [
    ['引文原文', rows.some((r) => r.broken) ? '资料编号缺失' : '原文与版次待核'],
    ['数字来源', literal.length ? literal.length + ' 章含手写值' : '已扫手写量，来源待核'],
    ['资料缺口', supplemented + '/3 已补录，待专业复核'],
    ['证据分级', '材料等级与范本残留未核'],
    ['跨章一致', old.length ? old.length + ' 章版本待核' : '底账同版，结论未核'],
    ['强条覆盖', '适用清单与覆盖率未核'],
    ['人工保护', old.length ? old.length + ' 章保留旧值' : '未发现待合并版本差异'],
  ]
  const delta = (k: Metric, from = before) => info[k][0] + ' ' + fmt(from[k], k) + ' → ' + fmt(after[k], k)

  return (
    <div className="wv-root" role="region" aria-label="三波次与 Diff-Audit">
      <div className="wv-head">
        <div>
          <h2>三波次与 Diff-Audit</h2>
          <small>
            底账 v{current.version}　编辑修订 {book.revision}　仅本地预检，不调用模型
          </small>
        </div>
        <button className="wv-primary" onClick={() => setRun({ key, results: rehearse(rows, frozen) })}>
          <Play />
          {results ? '重新预检' : '运行本地预检'}
        </button>
      </div>
      <div className="wv-body">
        <div className="wv-state">
          <span>
            项目事实 <b>{status.facts ? '已冻结' : '待冻结'}</b>
          </span>
          <span>
            跨节契约 <b>{status.sections ? '已冻结' : '待冻结'}</b>
          </span>
          <button onClick={openFacts}>
            查看契约
            <ChevronRight />
          </button>
        </div>
        <div className="wv-path">
          {sequence.map((wave, i) => {
            const state = results?.[i]
            const reason = !frozen
              ? '等待双契约'
              : state === 'waiting'
                ? '等待前序波次'
                : state === 'blocked'
                  ? '本波阻断'
                  : state === 'checked'
                    ? '本地检查完成'
                    : '待运行'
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
        <div role="status" className={'wv-summary' + (!frozen || stopped >= 0 ? ' wv-warning' : '')}>
          {!frozen ? (
            <>
              {results ? '预检阻断。' : ''}请先冻结
              {[!status.facts && '项目事实', !status.sections && '跨节契约'].filter(Boolean).join('和')}
              ，再按顺序核对各章。
            </>
          ) : firstIssue !== undefined ? (
            <>
              第 {stopped + 1} 波阻断，{rows[firstIssue].problems[0]}。
              <button onClick={() => openChapter(firstIssue)}>
                定位第 {firstIssue + 1} 章<ChevronRight />
              </button>
            </>
          ) : results ? (
            '三波次本地预检完成。只检查正文、资料编号、手写量和取值版本，专业审核与合规判断仍待完成。'
          ) : (
            '按章节依赖做只读核对。前序波次出现正文缺失、失效引用、未绑定数值或旧版锁定数据时暂停。'
          )}
        </div>
        <div className="wv-grid">
          <div>
            <div className="wv-sub">
              <h3>底账差异</h3>
              {history.length > 0 && (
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
              )}
              <button onClick={openFacts}>
                查看底账
                <ChevronRight />
              </button>
            </div>
            <div className="wv-diff">
              {changed.length
                ? changed.map((k) => <span key={k}>{delta(k)}</span>)
                : history.length
                  ? '所选版本与当前底账取值一致。'
                  : '当前只有初始底账，发布新版本后可对比变更。'}
              {!changed.includes('cost') && (
                <small>
                  地上建安费试算 {fmt(after.cost, 'cost')}
                  {history.length ? '，与对比版本一致' : ''}。
                </small>
              )}
            </div>
            <div className="wv-sub">
              <h3>章节核对</h3>
              <small>{affected.length} 章涉及差异</small>
              <label>
                <input
                  type="checkbox"
                  checked={changedOnly}
                  onChange={(e) => setChangedOnly(e.target.checked)}
                />
                只看差异
              </label>
            </div>
            <div className="wv-list">
              {sequence.map((wave, w) =>
                wave.ids.map((i) => {
                  const r = rows[i]
                  if (changedOnly && !affected.includes(r)) return null
                  const diffs = changed.filter((k) => r.refs.includes(k))
                  const mismatch = r.held.map((k) => delta(k, calc(r.basis.facts)))
                  return (
                    <button key={i} className="wv-row" onClick={() => openChapter(i)}>
                      <span className="wv-index">{String(i + 1).padStart(2, '0')}</span>
                      <div>
                        <strong>{chapterNames[i]}</strong>
                        {(diffs.length > 0 || mismatch.length > 0) && (
                          <small>
                            {mismatch.length
                              ? '锁定值待合并 · ' + mismatch.join('，')
                              : diffs.map((k) => delta(k)).join('，')}
                          </small>
                        )}
                        {r.problems.map((p) => (
                          <small className="wv-err" key={p}>
                            {p}
                          </small>
                        ))}
                      </div>
                      <span className="wv-pin">
                        {r.chapter.lockedAt && <LockKeyhole />}v{r.basis.version}
                      </span>
                      <span className={'wv-badge ' + (r.problems.length ? 'wv-blocked' : '')}>
                        {results?.[w] === 'waiting'
                          ? '未执行'
                          : r.problems.length
                            ? '待处理'
                            : results
                              ? '已预检'
                              : '第 ' + (w + 1) + ' 波'}
                      </span>
                      <ChevronRight />
                    </button>
                  )
                }),
              )}
              {changedOnly && !affected.length && <p>没有章节引用变动的指标。</p>}
            </div>
            <small className="wv-note">按当前正文和表格的指标绑定回算。历史底账不包含旧稿全文。</small>
          </div>
          <div>
            <div className="wv-sub">
              <h3>风险简报</h3>
              <button onClick={openReview}>
                审校交付
                <ChevronRight />
              </button>
            </div>
            <div className="wv-list">
              {errors.map((r) => (
                <button key={r.index} className="wv-risk" onClick={() => openChapter(r.index)}>
                  {r.problems[0]}
                  <ChevronRight />
                </button>
              ))}
              {unresolved.map((w) => (
                <p key={w}>{w}</p>
              ))}
            </div>
            <div className="wv-sub">
              <h3>V1–V7 核对范围</h3>
              <small>专业未核</small>
            </div>
            <div className="wv-list">
              {rules.map(([name, note], i) => (
                <div className="wv-rule" key={name}>
                  <span>V{i + 1}</span>
                  <strong>{name}</strong>
                  <small>{note}</small>
                </div>
              ))}
            </div>
            <small className="wv-note">未运行强条盲审或模型修复。预检不会改写正文或解除人工锁。</small>
          </div>
        </div>
      </div>
    </div>
  )
}
