import { useEffect, useReducer, useRef, useState } from 'react'
import {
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
  openArchive: () => void
  openComparison: () => void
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
  return book.chapters.flatMap((_, i) => (metricsFor(book, i).some((m) => dependencies[m].includes(k)) ? [i] : []))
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
    ['风险管理', '风险跟踪', '汇集第 3 章生源、第 5 章教学用房所在层和第 7 章资金风险，明确责任方和复核期限。'],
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
  offer,
}: Omit<Props, 'openComparison'> & {
  field: Key
  lock: () => void
  offer: boolean
}) {
  const { facts, version } = latest(book)
  const v = facts[field],
    [name, unit] = info[field]
  const [raw, edit] = useState(offer ? '48' : String(v))
  const [reason, describe] = useState('')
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
      <div className="mx-row">
        <h4>{name}</h4>
        <button className="mx-quiet" onClick={lock}>
          {locked ? <LockKeyhole /> : <LockKeyholeOpen />}
          {locked ? '解除保护' : '单项保护'}
        </button>
      </div>
      <div className="mx-highlight">
        {digits(v)} <small>{unit}</small>
      </div>
      <div className="mx-caption">
        底账 v{version} · {field === 'price' ? '仅作情景假设' : orig.version > 1 ? '已发布决定' : '原始资料'}
      </div>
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
        {(alternative || offer) && (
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
      {locked ? (
        <p className="mx-note">该项已受人工保护。解除保护后可调整数值。</p>
      ) : (
        <form
          onSubmit={(e) => {
            e.preventDefault()
            if (changed && explanation && !isProtected(field)) trial(field, String(n), explanation)
          }}
        >
          <label>
            拟调整值（{unit}）
            <input
              aria-label={'调整' + name}
              type="number"
              min={min}
              max={max}
              step="1"
              value={raw}
              onChange={(e) => edit(e.target.value)}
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
                  placeholder={alternative ? explanation : '请填写资料名称、位置或调整理由'}
                  onChange={(e) => describe(e.target.value)}
                />
              </label>
              {alternative && !reason.trim() && <small>默认采用规模比选意见，可另填依据。</small>}
            </>
          )}
          <button className="primary" disabled={!changed || !explanation}>
            预览变更
            <ArrowRight />
          </button>
        </form>
      )}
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

export function Matrix({ book, trial, openChapter, openArchive, openComparison }: Props) {
  const { facts, version } = latest(book),
    x = calc(facts)
  const [tab, show] = useState('项目事实')
  const [field, select] = useState<Key>('classes')
  const [offer, compare] = useState(false)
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
    compare(false)
  }, [version])
  function inspect(k: Key, suggestion = false) {
    select(k)
    compare(suggestion)
    notify('')
    if (panel.current && panel.current.clientWidth < 970)
      requestAnimationFrame(() => panel.current?.querySelector('.mx-side')?.scrollIntoView({ block: 'start' }))
  }
  function lock(k: Key) {
    const next = !isProtected(k)
    setProtected(k, next)
    notify(info[k][0] + (isProtected(k) ? '已锁定' : '已解除保护'))
    refresh()
  }
  function freeze(kind: 'facts' | 'sections') {
    const current = contractStatus(book)
    if (kind === 'sections' && !current.facts && !current.sections) return
    if (kind === 'facts' && current.sections && current.facts) setContract(book, 'sections', false)
    setContract(book, kind, !current[kind])
    refresh()
    const ok = contractStatus(book)[kind]
    notify((kind === 'facts' ? '项目事实' : '章节契约') + (ok ? '已冻结于底账 v' + version : '已解除冻结'))
  }
  const contract = tab === '章节契约',
    gaps = tab === '待补资料'
  const reasons = missing.map((item) => gapEvidence(book, item.chapter - 1))
  const labels = ['项目事实', '来源对照', '章节契约', '待补资料']
  const editions = book.entries
    .slice(1)
    .filter((e) => inputs.some((k) => fieldOrigin(book, version, k).version === e.version))
  const chapterLink = (i: number) => (
    <button className="mx-link" onClick={() => openChapter(i)}>
      第 {i + 1} 章<ArrowUpRight />
    </button>
  )

  return (
    <div className="mx-wrap" ref={panel}>
      <div className="mx-top">
        <div>
          <h3>项目事实矩阵</h3>
          <p>
            {project} · 底账 v{version}
          </p>
        </div>
        <button className="secondary" onClick={openComparison}>
          <Calculator />
          详细试算
        </button>
        <button
          className={status.facts ? 'secondary' : 'primary'}
          onClick={() => freeze('facts')}
          title={status.sections ? '解除事实冻结将同时解除章节契约冻结' : undefined}
        >
          {status.facts ? <LockKeyholeOpen /> : <LockKeyhole />}
          {status.facts ? '解除事实冻结' : '冻结项目事实'}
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
              compare(false)
            }}
          >
            {label}
            {label === '待补资料' && <span>{missing.length}</span>}
            {((label === '项目事实' && status.facts) || (label === '章节契约' && status.sections)) && <Check />}
          </button>
        ))}
      </div>
      <div className={'mx-layout' + (contract || gaps ? ' mx-wide' : '')} key={tab}>
        <div className="mx-main">
          <div className="mx-strip">
            <span className={status.facts ? 'mx-good' : ''}>{status.facts ? '事实已冻结' : '事实待冻结'}</span>
            <ChevronRight />
            <button onClick={() => show('章节契约')} className={status.sections ? 'mx-good' : ''}>
              {status.sections ? '契约已冻结' : '契约待冻结'}
            </button>
            <small role="status">
              {message || (status.facts ? '发布新版后需重新冻结两项。' : '先确认本版事实，再冻结章节契约。')}
            </small>
          </div>
          {contract ? (
            <div>
              <div className="mx-row">
                <h4>章节契约 · 底账 v{version}</h4>
                <button
                  className="primary"
                  disabled={!status.facts && !status.sections}
                  onClick={() => freeze('sections')}
                >
                  {status.sections ? '解除契约冻结' : '冻结章节契约'}
                </button>
              </div>
              <p>
                各章沿用本版数值与费用范围。待核内容保留留白，冻结不代表专业核准。解除事实冻结将同步解除契约冻结。
              </p>
              <div className="mx-scroll">
                <table className="mx-contract" aria-label="跨章方案契约">
                  <thead>
                    <tr>
                      <th>主责章节</th>
                      <th>责任专业</th>
                      <th>交付内容与引用边界</th>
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
                              '口径已冻结'
                            ) : (
                              '口径待冻结'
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
                <h4>待核资料 · {missing.length} 项</h4>
                <button className="secondary" onClick={openArchive}>
                  查看资料
                  <ArrowUpRight />
                </button>
              </div>
              <p>缺失资料保持留白。可在对应章节补录依据，专业核准前不作为已确认的项目事实。</p>
              <div className="mx-scroll">
                <table className="mx-contract" aria-label="待补资料">
                  <thead>
                    <tr>
                      <th>待核项</th>
                      <th>建议提资方</th>
                      <th>所需材料与已补依据</th>
                      <th>主责章节</th>
                    </tr>
                  </thead>
                  <tbody>
                    {missing.map((m, i) => (
                      <tr key={m.chapter}>
                        <td>
                          <b>{m.title}</b>
                          <small className="mx-warn">{reasons[i] ? '已补录待核' : '资料留白'}</small>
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
                  <table aria-label="项目事实">
                    <thead>
                      <tr>
                        <th>事实项</th>
                        <th>当前值</th>
                        <th>取值依据</th>
                        <th>状态</th>
                        <th>引用章节</th>
                        <th>保护</th>
                      </tr>
                    </thead>
                    <tbody>
                      {inputs.map((k) => {
                        const locked = isProtected(k)
                        const decision = fieldOrigin(book, version, k).version > 1
                        return (
                          <tr key={k} className={field === k ? 'mx-selected' : ''}>
                            <td>
                              <button className="mx-fact" onClick={() => inspect(k)}>
                                {info[k][0]}
                              </button>
                            </td>
                            <td>
                              <button className="mx-amount" onClick={() => inspect(k)}>
                                {fmt(facts[k], k)}
                              </button>
                            </td>
                            <td>
                              <button className="mx-link" onClick={() => inspect(k)}>
                                {valueBasis(book, version, k)}
                                <ChevronRight />
                              </button>
                            </td>
                            <td>
                              <span className={'mx-tag ' + (k === 'price' ? 'mx-amber' : '')}>
                                {k === 'price' ? '假设' : decision ? '已决策' : '已采用'}
                              </span>
                            </td>
                            <td>
                              <button className="mx-quiet" onClick={() => inspect(k)}>
                                {links(book, k).length} 章
                              </button>
                            </td>
                            <td>
                              <button
                                className="mx-lock"
                                aria-label={(locked ? '解锁' : '锁定') + info[k][0]}
                                aria-pressed={locked}
                                onClick={() => lock(k)}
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
                          <td>当前底账</td>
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
                  <p>点击资料值可查看原文。“—”表示该材料未提供本项取值。比选意见需经发布后才能改变底账。</p>
                </>
              )}
              <div className="mx-row">
                <h4>计算结果</h4>
                <small>随底账重算</small>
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
              <p>建安单价为示例假设，仅计算地上建安费。未计地下工程、设备、其他费用和预备费。</p>
              <div className="mx-row">
                <h4>资料留白与复核</h4>
                <button className="mx-link" onClick={() => show('待补资料')}>
                  查看提资要求
                  <ChevronRight />
                </button>
              </div>
              {missing.map((m, i) => (
                <button key={m.chapter} className="mx-missing" onClick={() => openChapter(m.chapter - 1)}>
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
            key={version + field + offer}
            book={book}
            field={field}
            offer={offer}
            trial={trial}
            openArchive={openArchive}
            openChapter={openChapter}
            lock={() => lock(field)}
          />
        )}
      </div>
    </div>
  )
}
