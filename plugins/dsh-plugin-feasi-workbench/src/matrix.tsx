import { useEffect, useReducer, useRef, useState } from 'react'
import {
  ArrowLeft,
  ArrowRight,
  ArrowUpRight,
  Check,
  ChevronRight,
  FileText,
  LockKeyhole,
  LockKeyholeOpen,
  Calculator,
} from 'lucide-react'
import {
  type Book,
  type Key,
  type Metric,
  inputs,
  info,
  digits,
  limits,
  latest,
  calc,
  fmt,
  project,
  clauses,
  chapterNames,
  dependencies,
  fieldOrigin,
  metricsFor,
  valueBasis,
  affected,
  pending,
} from './domain'
import { contractStatus, setContract, isProtected, setProtected } from './contract'
import './matrix.css'

type Props = {
  book: Book
  trial: (k: Key, n: string, reason: string) => void
  openChapter: (index: number) => void
  fillChapter?: (index: number) => void
  openArchive: () => void
  openComparison: () => void
  cancelConfirm?: () => void
  requestConfirm?: boolean
  onConfirmed?: () => void
  proposed?: { field: Key; amount: string; reason: string }
  onPropose?: (field: Key, amount: string, reason: string) => void
}

const derived: Metric[] = ['seats', 'per', 'cost']
const source: Record<Key, number> = { classes: 0, size: 0, area: 1, land: 1, price: 2 }
const missing = [
  { chapter: 3, title: '区域学位缺口', need: '服务片区适龄人口、现有学位及招生预测', holder: '教育主管部门' },
  {
    chapter: 5,
    title: '主要教学用房最高所在层',
    need: '分层平面图及房间用途表，另列建筑总层数',
    holder: '设计单位',
  },
  {
    chapter: 7,
    title: '完整投资与资金来源',
    need: '正式估算表、单价依据及资金来源证明',
    holder: '建设单位及造价专业',
  },
]
function formula(m: Metric, x: ReturnType<typeof calc>) {
  if (m === 'seats') return digits(x.classes) + ' × ' + digits(x.size)
  if (m === 'per') return digits(x.area) + ' ÷ ' + digits(x.seats)
  return digits(x.area) + ' × ' + digits(x.price) + ' ÷ 10,000'
}
function links(book: Book, k: Key) {
  return book.chapters.flatMap((_, i) =>
    metricsFor(book, i).some((m) => dependencies[m].includes(k)) ? [i] : [],
  )
}
function gapEvidence(book: Book, i: number) {
  return book.chapters[i].supplement?.evidence?.trim()
}
function obligations(book: Book) {
  const x = calc(latest(book).facts)
  return [
    ['项目统筹', '项目概述', '汇总第 3、5、7 章的规模、工程量和费用边界，注明估算缺口。'],
    ['需求分析', '建设必要性', '向第 3 章提供服务范围及人口依据。缺少统计资料时保留需求结论。'],
    [
      '需求分析',
      '规模与学位',
      fmt(x.classes, 'classes') +
        ' × ' +
        fmt(x.size, 'size') +
        '，提供 ' +
        fmt(x.seats, 'seats') +
        '学位。第 5、6 章据此核算空间和运营容量。',
    ],
    ['规划专业', '用地边界', '总用地 ' + fmt(x.land, 'land') + '。第 5 章另核对规划限高及计容范围。'],
    [
      '建筑专业',
      '主要工程量',
      '地上建筑面积 ' +
        fmt(x.area, 'area') +
        '，生均 ' +
        fmt(x.per, 'per') +
        '。向第 7 章提供工程量，向第 9 章移交教学用房楼层风险。',
    ],
    ['运营专业', '运营规模', '按 ' + fmt(x.seats, 'seats') + '学位安排容量。另核定分期启用、编制及经费。'],
    [
      '造价专业',
      '费用边界',
      '按 ' +
        fmt(x.price, 'price') +
        ' 假设单价试算地上建安费 ' +
        fmt(x.cost, 'cost') +
        '，未计地下工程、设备、其他费用和预备费。总投资待核。',
    ],
    ['环境专业', '资源与环境', '复核第 5 章建筑面积和第 6 章使用时段。取得专项计算后再确定能耗。'],
    [
      '风险管理',
      '风险跟踪',
      '汇集第 3 章生源、第 5 章教学用房所在层和第 7 章资金风险，明确责任方和复核期限。',
    ],
    ['项目统筹', '方案结论', '汇总第 2 至 9 章已核实内容，单列未决条件与后续建议。'],
  ]
}

function Inspector({
  book,
  field,
  trial,
  openArchive,
  openChapter,
  lock,
  proposed,
  onPropose,
  back,
}: Omit<Props, 'openComparison'> & {
  field: Key
  lock: () => void
  back: () => void
}) {
  const { facts, version } = latest(book)
  const v = facts[field],
    [name, unit] = info[field]
  const raw = proposed?.amount ?? String(v)
  const reason = proposed?.reason ?? ''
  const [min, max] = limits[field],
    n = Number(raw)
  const valid = /^\d+$/.test(raw) && Number.isSafeInteger(n) && n >= min && n <= max
  const changed = valid && v !== n
  const proposal = { ...facts, [field]: valid ? n : v }
  const x = calc(facts),
    y = calc(proposal)
  const chapters = changed ? affected(book, proposal) : links(book, field)
  const locked = isProtected(field)
  const orig = fieldOrigin(book, version, field)
  const ref = clauses[source[field]]
  const alternative = field === 'classes' && changed && n === 48
  const explanation = reason.trim() || (alternative ? '规模比选意见 · 方案 B，按 48 班核对项目规模。' : '')
  return (
    <section className="mx-side" aria-label="事实详情">
      <button className="mx-back" onClick={back}>
        <ArrowLeft />
        返回列表
      </button>
      <div className="mx-row">
        <h4>{name}</h4>
        <button className="mx-quiet" onClick={lock}>
          {locked ? <LockKeyhole /> : <LockKeyholeOpen />}
          {locked ? '解锁' : '锁定'}
        </button>
      </div>
      <div className="mx-highlight">
        {digits(v)} <small>{unit}</small>
      </div>
      {locked ? (
        <p className="mx-note">已锁定，解锁后可编辑。</p>
      ) : (
        <form
          onSubmit={(e) => {
            e.preventDefault()
            if (changed && explanation && !isProtected(field)) trial(field, String(n), explanation)
          }}
        >
          <label>
            试算值（{unit}）
            <input
              aria-label={'调整' + name}
              type="number"
              min={min}
              max={max}
              step="1"
              value={raw}
              inputMode="numeric"
              onFocus={(e) => e.target.select()}
              onChange={(e) => onPropose?.(field, e.target.value, '')}
            />
          </label>
          {!valid && (
            <p className="mx-warn" role="alert">
              请填写 {min} 至 {max} 的整数。
            </p>
          )}
          {changed && (
            <>
              <div aria-live="polite" className="mx-diff">
                <b>
                  {fmt(v, field)} → {fmt(n, field)}
                </b>
                {derived
                  .filter((k) => x[k] !== y[k])
                  .map((k) => (
                    <div key={k}>
                      {info[k][0]}　{digits(x[k])} → {fmt(y[k], k)}
                    </div>
                  ))}
              </div>
              <label>
                变更依据
                <textarea
                  rows={2}
                  aria-label="变更依据"
                  value={reason}
                  placeholder={alternative ? '默认采用规模比选意见 · 方案 B' : '填写资料出处或调整理由'}
                  onChange={(e) => onPropose?.(field, raw, e.target.value)}
                />
              </label>
            </>
          )}
          <button className="primary" disabled={!changed || !explanation}>
            预览变更
            <ArrowRight />
          </button>
        </form>
      )}
      <div className="mx-source">
        {orig.version > 1 && (
          <>
            <b>底账 v{orig.version} · 决策记录</b>
            <p>{orig.note}</p>
          </>
        )}
        <b>
          <FileText />
          {ref[0]} · {ref[1]}
        </b>
        <p>{ref[2]}</p>
        {alternative && (
          <>
            <b>{clauses[3][0]} · 方案 B</b>
            <p>{clauses[3][2]}</p>
          </>
        )}
        <button className="mx-link" onClick={openArchive}>
          查看归档资料
          <ArrowUpRight />
        </button>
      </div>
      <div className="mx-row">
        <h4>{changed ? '预计影响' : '引用章节'}</h4>
        <small>{chapters.length} 章</small>
      </div>
      {chapters.map((i) => (
        <button key={i} className="mx-ch" onClick={() => openChapter(i)}>
          <small>{String(i + 1).padStart(2, '0')}</small>
          {chapterNames[i]}
          {book.chapters[i].lockedAt && <LockKeyhole aria-label="人工锁定" />}
          <ChevronRight />
        </button>
      ))}
      {!chapters.length && <p>暂无直接引用或关联计算。</p>}
    </section>
  )
}

function Confirmation({
  book,
  close,
  confirm,
  revoke,
}: {
  book: Book
  close: () => void
  confirm: () => void
  revoke: (kind: 'facts' | 'sections') => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const element = dialog.current!
    element.showModal()
    return () => element.close()
  }, [])
  const { version, facts } = latest(book)
  const x = calc(facts)
  const status = contractStatus(book)
  const both = status.facts && status.sections
  return (
    <dialog ref={dialog} className="mx-confirm" aria-labelledby="mx-title" onCancel={close}>
      <h3 id="mx-title">
        {both ? '本版已确认' : '确认本版'} · v{version}
      </h3>
      <p>{project}</p>
      <div className="mx-summary">
        <div>
          办学规模{' '}
          <b>
            {fmt(x.classes, 'classes')} × {fmt(x.size, 'size')} · {fmt(x.seats, 'seats')}学位
          </b>
        </div>
        <div>
          地上建筑面积 <b>{fmt(x.area, 'area')}</b>
        </div>
        <div>
          地上建安费试算 <b>{fmt(x.cost, 'cost')}</b>
        </div>
      </div>
      <div>
        {both ? '已确认' : '将确认'}本版项目数据和 {book.chapters.length} 章分工。试算中的调整不计入本版。
      </div>
      <p className="mx-warn">建安单价为假设，{missing.length} 项资料仍需专业复核。</p>
      <details>
        <summary>查看确认明细</summary>
        {inputs.map((k) => (
          <div className="mx-detail" key={k}>
            <span>{info[k][0]}</span>
            <b>{fmt(facts[k], k)}</b>
            <small>{valueBasis(book, version, k)}</small>
          </div>
        ))}
        {obligations(book).map(([owner, title, desc], i) => (
          <div className="mx-detail" key={i}>
            <b>
              第 {i + 1} 章 · {title}
            </b>
            <span>{owner}</span>
            <small>{desc}</small>
          </div>
        ))}
      </details>
      {status.facts && (
        <div className="mx-revoke">
          {status.sections && <button onClick={() => revoke('sections')}>解除章节确认</button>}
          <button onClick={() => revoke('facts')}>{status.sections ? '解除全部确认' : '解除数据确认'}</button>
        </div>
      )}
      <div className="mx-actions">
        <button className="secondary" onClick={close}>
          {both ? '关闭' : '取消'}
        </button>
        {!both && (
          <button className="primary" onClick={confirm}>
            确认使用本版
          </button>
        )}
      </div>
    </dialog>
  )
}

export function Matrix({
  book,
  trial,
  openChapter,
  openArchive,
  openComparison,
  fillChapter = openChapter,
  cancelConfirm,
  requestConfirm,
  onConfirmed,
  proposed,
  onPropose,
}: Props) {
  const { facts, version } = latest(book),
    x = calc(facts)
  const [tab, show] = useState('项目事实')
  const [field, select] = useState<Key>(proposed?.field ?? 'classes')
  const [draft, setDraft] = useState(proposed)
  const [focused, focus] = useState(false)
  const [review, setReview] = useState(requestConfirm ? book.revision : null)
  useEffect(() => {
    if (requestConfirm) setReview(book.revision)
  }, [requestConfirm])
  const [, refresh] = useReducer((n) => n + 1, 0)
  const [message, notify] = useState('')
  const panel = useRef<HTMLDivElement>(null)
  const status = contractStatus(book)
  useEffect(() => {
    const sync = () => {
      refresh()
      notify('')
    }
    window.addEventListener('storage', sync)
    window.addEventListener('focus', sync)
    return () => {
      window.removeEventListener('storage', sync)
      window.removeEventListener('focus', sync)
    }
  }, [])
  useEffect(() => {
    notify('')
    setDraft(proposed)
  }, [version])
  useEffect(() => {
    if (proposed?.field === field) setDraft(proposed)
  }, [proposed?.amount, proposed?.reason, proposed?.field])
  function propose(k: Key, amount: string, reason: string) {
    if (isProtected(k)) return
    if (draft?.field === k && draft.amount === amount && draft.reason === reason) return
    setDraft({ field: k, amount, reason })
    onPropose?.(k, amount, reason)
  }
  function inspect(k: Key, suggestion = false) {
    select(k)
    focus(true)
    if (suggestion && facts[k] !== 48 && !(draft?.field === k && draft.amount === '48')) propose(k, '48', '')
    notify('')
    requestAnimationFrame(() => {
      const side = panel.current?.querySelector('.mx-side')
      if (side) side.scrollTop = 0
      const input = side?.querySelector('input')
      if (input && panel.current && panel.current.clientWidth >= 970) {
        input.focus()
        input.select()
      }
    })
  }
  function lock(k: Key) {
    const next = !isProtected(k)
    setProtected(k, next)
    notify(info[k][0] + (isProtected(k) ? '已锁定' : '已解除保护'))
    refresh()
  }
  function confirm() {
    if (review !== book.revision) return
    setContract(book, 'facts', true)
    setContract(book, 'sections', true)
    const fresh = contractStatus(book)
    if (fresh.facts && fresh.sections) {
      setReview(null)
      refresh()
      onConfirmed?.()
    }
  }
  function revoke(kind: 'facts' | 'sections') {
    if (review !== book.revision) return
    setContract(book, kind, false)
    notify(kind === 'facts' ? '已解除本版确认' : '已解除章节确认，项目数据仍已确认')
    setReview(null)
    refresh()
  }
  const contract = tab === '章节分工',
    gaps = tab === '待补资料'
  const reasons = missing.map((item) => gapEvidence(book, item.chapter - 1))
  const labels = ['项目事实', '来源对照', '章节分工', '待补资料']
  const editions = book.entries
    .slice(1)
    .filter((e) => inputs.some((k) => fieldOrigin(book, version, k).version === e.version))
  const chapterLink = (i: number) => (
    <button className="mx-link" onClick={() => (gaps ? fillChapter(i) : openChapter(i))}>
      第 {i + 1} 章<ArrowUpRight />
    </button>
  )

  return (
    <div className="mx-wrap" ref={panel}>
      <div className="mx-top">
        <div>
          <h3>{project}</h3>
        </div>
        <button className="secondary" onClick={openComparison}>
          <Calculator />
          详细试算
        </button>
        <button
          className={status.sections ? 'secondary mx-done' : 'primary'}
          onClick={() => setReview(book.revision)}
        >
          <Check />
          {status.sections ? '本版已确认' : '确认本版'}
        </button>
      </div>
      <div className="mx-nav" role="navigation" aria-label="矩阵视图">
        {labels.map((label) => (
          <button
            key={label}
            aria-current={tab === label ? 'page' : undefined}
            onClick={() => {
              show(label)
              notify('')
              focus(false)
            }}
          >
            {label}
            {label === '待补资料' && <span>{missing.length}</span>}
            {((label === '项目事实' && status.facts) || (label === '章节分工' && status.sections)) && (
              <Check />
            )}
          </button>
        ))}
      </div>
      <div className={'mx-layout' + (contract || gaps ? ' mx-wide' : focused ? ' mx-focused' : '')} key={tab}>
        <div className="mx-main">
          {message && (
            <div className="mx-strip" role="status">
              {message}
            </div>
          )}
          {contract ? (
            <div>
              <div className="mx-scroll">
                <table className="mx-contract" aria-label="章节分工">
                  <thead>
                    <tr>
                      <th>主责章节</th>
                      <th>责任专业</th>
                      <th>编写要求</th>
                      <th>复核状态</th>
                    </tr>
                  </thead>
                  <tbody>
                    {obligations(book).map(([owner, title, desc], i) => {
                      const gap = missing.findIndex((m) => m.chapter === i + 1)
                      return (
                        <tr key={owner + i}>
                          <td>
                            {chapterLink(i)}
                            <small>{chapterNames[i]}</small>
                          </td>
                          <td>{owner}</td>
                          <td>
                            <b>{title}</b>
                            <p>{desc}</p>
                          </td>
                          <td>
                            {pending(book, i).length ? (
                              <span className="mx-warn">锁定稿待合并</span>
                            ) : gap >= 0 ? (
                              <span className="mx-warn">{reasons[gap] ? '已补录待核' : '待补资料'}</span>
                            ) : status.sections ? (
                              '已确认'
                            ) : (
                              '待确认'
                            )}
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          ) : gaps ? (
            <div>
              <div className="mx-row">
                <h4>待核资料</h4>
                <button className="secondary" onClick={openArchive}>
                  查看资料
                  <ArrowUpRight />
                </button>
              </div>
              <p>在对应章节补录依据，提交专业复核。</p>
              <div className="mx-scroll">
                <table className="mx-contract" aria-label="待补资料">
                  <thead>
                    <tr>
                      <th>待核项</th>
                      <th>资料提供方</th>
                      <th>所需材料与已补依据</th>
                      <th>主责章节</th>
                    </tr>
                  </thead>
                  <tbody>
                    {missing.map((m, i) => (
                      <tr key={m.chapter}>
                        <td>
                          <b>{m.title}</b>
                          <small className="mx-warn">{reasons[i] ? '已补录待核' : '待补'}</small>
                        </td>
                        <td>{m.holder}</td>
                        <td>
                          {m.need}
                          {reasons[i] && <p>补录依据　{reasons[i]}</p>}
                        </td>
                        <td>{chapterLink(m.chapter - 1)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ) : (
            <>
              {tab === '项目事实' ? (
                <div className="mx-scroll">
                  <table className="mx-facts" aria-label="项目事实">
                    <thead>
                      <tr>
                        <th>项目</th>
                        <th>当前值</th>
                        <th>取值依据</th>
                        <th>状态</th>
                        <th>引用</th>
                        <th>锁定</th>
                      </tr>
                    </thead>
                    <tbody>
                      {inputs.map((k) => {
                        const locked = isProtected(k)
                        const decision = fieldOrigin(book, version, k).version > 1
                        return (
                          <tr key={k} onClick={() => inspect(k)} className={field === k ? 'mx-selected' : ''}>
                            <td>
                              <button className="mx-fact" aria-pressed={field === k}>
                                {info[k][0]}
                              </button>
                            </td>
                            <td>
                              <b className="mx-amount">{fmt(facts[k], k)}</b>
                            </td>
                            <td>
                              <span className="mx-link">
                                {valueBasis(book, version, k)} <ChevronRight />
                              </span>
                            </td>
                            <td>
                              <span className={'mx-tag ' + (k === 'price' ? 'mx-amber' : '')}>
                                {k === 'price' ? '假设' : decision ? '已决策' : '已采用'}
                              </span>
                            </td>
                            <td>{links(book, k).length} 章</td>
                            <td>
                              <button
                                className="mx-lock"
                                aria-label={(locked ? '解锁' : '锁定') + info[k][0]}
                                aria-pressed={locked}
                                onClick={(e) => {
                                  e.stopPropagation()
                                  lock(k)
                                }}
                              >
                                {locked ? <LockKeyhole /> : <LockKeyholeOpen />}
                              </button>
                            </td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </div>
              ) : (
                <>
                  <div className="mx-scroll">
                    <table className="mx-cross" aria-label="来源对照">
                      <thead>
                        <tr>
                          <th>来源材料</th>
                          {inputs.map((k) => (
                            <th key={k}>{info[k][0]}</th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {clauses.map(([name], i) => (
                          <tr key={name}>
                            <td>{name}</td>
                            {inputs.map((k) => {
                              const alt = i === 3 && k === 'classes'
                              const ref = alt ? 48 : book.entries[0].facts[k]
                              return (
                                <td key={k}>
                                  {source[k] === i || alt ? (
                                    <button className="mx-link" onClick={() => inspect(k, alt)}>
                                      {fmt(ref, k)}
                                      <ChevronRight />
                                    </button>
                                  ) : (
                                    '—'
                                  )}
                                </td>
                              )
                            })}
                          </tr>
                        ))}
                        {editions.map((entry) => (
                          <tr key={entry.version}>
                            <td>决策 v{entry.version}</td>
                            {inputs.map((k) => (
                              <td key={k}>
                                {fieldOrigin(book, version, k).version === entry.version ? (
                                  <button className="mx-link" onClick={() => inspect(k)}>
                                    {fmt(entry.facts[k], k)}
                                  </button>
                                ) : (
                                  '—'
                                )}
                              </td>
                            ))}
                          </tr>
                        ))}
                        <tr className="mx-selected">
                          <td>当前值</td>
                          {inputs.map((k) => (
                            <td key={k}>
                              <button className="mx-amount" onClick={() => inspect(k)}>
                                {fmt(facts[k], k)}
                              </button>
                            </td>
                          ))}
                        </tr>
                      </tbody>
                    </table>
                  </div>
                </>
              )}
              <div className="mx-row">
                <h4>计算结果</h4>
              </div>
              <div className="mx-scroll">
                <table aria-label="计算结果">
                  <thead>
                    <tr>
                      <th>计算项</th>
                      <th>当前值</th>
                      <th>计算依据</th>
                      <th>代入值</th>
                    </tr>
                  </thead>
                  <tbody>
                    {derived.map((m) => (
                      <tr key={m}>
                        <td>{info[m][0]}</td>
                        <td>
                          <b>{fmt(x[m], m)}</b>
                        </td>
                        <td>{info[m][2]}</td>
                        <td>{formula(m, x)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p>建安费仅含地上工程，不含设备、其他费用及预备费。</p>
              <div className="mx-row">
                <h4>待核资料</h4>
                <button className="mx-link" onClick={() => show('待补资料')}>
                  查看所需材料
                  <ChevronRight />
                </button>
              </div>
              {missing.map((m, i) => (
                <button key={m.chapter} className="mx-missing" onClick={() => fillChapter(m.chapter - 1)}>
                  <small>第 {m.chapter} 章</small>
                  {m.title}
                  <span>{reasons[i] ? '已补录待核' : '待补'}</span>
                  <ChevronRight />
                </button>
              ))}
            </>
          )}
        </div>
        {!contract && !gaps && (
          <Inspector
            key={version + field}
            book={book}
            field={field}
            proposed={draft?.field === field ? draft : undefined}
            onPropose={propose}
            back={() => focus(false)}
            trial={trial}
            openArchive={openArchive}
            openChapter={openChapter}
            lock={() => lock(field)}
          />
        )}
      </div>
      {review === book.revision && (
        <Confirmation
          book={book}
          close={() => {
            setReview(null)
            cancelConfirm?.()
          }}
          confirm={confirm}
          revoke={revoke}
        />
      )}
    </div>
  )
}
