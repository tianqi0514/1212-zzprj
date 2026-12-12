import { useState, useEffect, useRef } from 'react'
import { createRoot } from 'react-dom/client'
import {
  PanelLeft,
  PanelRight,
  FileDown,
  FileText,
  BookOpenText,
  LibraryBig,
  ArrowRight,
  ArrowUpRight,
  Check,
  ChevronRight,
  ChevronLeft,
  ChevronDown,
  CircleDashed,
  LockKeyhole,
  ListChecks,
  X,
  SlidersHorizontal,
  FileCheck2,
  Plus,
  Minus,
  CircleAlert,
  GitCompareArrows,
  PencilLine,
  FolderOpen,
  ListTree,
  CheckCheck,
} from 'lucide-react'
import {
  affected,
  fieldOrigin,
  blockers,
  calc,
  chapterNames,
  clauses,
  dependencies,
  differences,
  digits,
  fmt,
  info,
  inputs,
  latest,
  limits,
  pending,
  pinned,
  project,
  publish,
  seed,
  valueBasis,
  storageKey,
  tables,
  update,
  type Book,
  type Key,
  type Metric,
} from './domain.ts'
import { Manuscript } from './editor.tsx'
import { reviewDoc, requestDoc } from './word.ts'
import './style.css'
import { Shell, type Area } from './shell'
import { Deduct } from './deduct'
import { Archive } from './archive'
import { Delivery } from './delivery'
import { Matrix } from './matrix'
import { Standards, linkedStandards } from './standards'
import { Waves } from './waves'
import { clearContracts, contractStatus, isProtected } from './contract'
import { Gap, Outline, needs, supplement, wave } from './coedit'
import { answer } from './assistant'

const cn = '一二三四五六七八九十'
const no = (n: number) => String(n).padStart(2, '0')
const index = (n: number) => '第' + cn[n] + '章'
const chapter = (n: number) => index(n) + '　' + chapterNames[n]
const demo = () => {
  try {
    const raw = localStorage.getItem(storageKey)
    if (raw) {
      const b = JSON.parse(raw)
      calc(latest(b).facts)
      if (b.chapters?.length === 10) return b as Book
    }
  } catch {}
  return seed()
}
type Modal = 'publish' | 'history' | 'merge' | 'export' | 'reset' | null
function Workbench() {
  const [area, setArea] = useState<Area>('write')
  const [stage, setStage] = useState<'骨架' | '核心版' | '完整扩写'>('核心版')
  const [question, setQuestion] = useState(''),
    [reply, setReply] = useState('')
  const [reference, setReference] = useState('')
  const [inbound, sendToSource] = useState(0)
  function switchArea(next: Area) {
    openLeft(false)
    openRight(false)
    setReference('')
    sendToSource(0)
    setArea(next)
  }
  function goWrite(n = 4) {
    switchArea('write')
    navigate(n)
    sidebar('contents')
    aside(pending(b, n).length ? 'review' : 'test')
  }
  function source(r: number) {
    switchArea('deduct')
    sendToSource(r)
  }
  const [b, setB] = useState<Book>(demo),
    [i, select] = useState(() => {
      try {
        const saved = Number(sessionStorage.getItem('feasi.c.chapter') ?? 4)
        if (Number.isInteger(saved) && saved >= 0 && saved < 10) return saved
      } catch {}
      return 4
    })
  const [mode, sidebar] = useState<'contents' | 'sources'>('contents'),
    [tab, aside] = useState<'test' | 'trace' | 'review'>('test')
  const [subject, pick] = useState<Metric | number>('seats')
  const [field, setField] = useState<Key>('classes'),
    [amount, setAmount] = useState('48')
  const [modal, setModal] = useState<Modal>(null),
    [reason, note] = useState('')
  const [base, setBase] = useState(0),
    [toast, msg] = useState(''),
    [saving, save] = useState(false),
    [persisted, storage] = useState(true)
  const [left, openLeft] = useState(false),
    [right, openRight] = useState(false)
  const [foreign, concurrent] = useState(false),
    [generation, resetEditor] = useState(0)
  const page = useRef<HTMLDivElement>(null),
    pane = useRef<HTMLDivElement>(null),
    dlg = useRef<HTMLDialogElement>(null)
  const c = b.chapters[i],
    current = latest(b),
    snap = pinned(b, i),
    facts = current.facts,
    num = Number(amount)
  const valid = Number.isSafeInteger(num) && num >= limits[field][0] && num <= limits[field][1]
  const draft = { ...facts, [field]: valid ? num : facts[field] },
    impacted = affected(b, draft)
  const changed = differences(facts, draft),
    original = calc(facts),
    future = calc(draft)
  const waiting = b.chapters.flatMap((_, j) => (pending(b, j).length ? [j] : [])),
    review = blockers(b)
  const merge = pending(b, i)
  const contracts = contractStatus(b)
  const protectedField = isProtected(field)
  const need = needs.find((row) => row.i === i)
  useEffect(() => {
    try {
      if (!foreign) localStorage.setItem(storageKey, JSON.stringify(b))
    } catch {
      storage(false)
    }
  }, [b, foreign])
  useEffect(() => {
    const outside = (e: StorageEvent) => {
      if (e.key === storageKey) concurrent(true)
    }
    window.addEventListener('storage', outside)
    return () => window.removeEventListener('storage', outside)
  }, [])
  useEffect(() => {
    if (!toast) return
    const id = setTimeout(() => msg(''), 3000)
    return () => clearTimeout(id)
  }, [toast])
  useEffect(() => {
    if (modal) {
      dlg.current?.showModal()
    } else dlg.current?.close()
  }, [modal])
  function show(v: Modal) {
    setBase(b.revision)
    setModal(v)
  }
  function navigate(n: number) {
    select(n)
    try {
      sessionStorage.setItem('feasi.c.chapter', String(n))
    } catch {}
    setStage('核心版')
    setReply('')
    setQuestion('')
    openLeft(false)
    openRight(false)
    page.current?.scrollTo(0, 0)
  }
  function view(t: typeof tab) {
    aside(t)
    openRight(true)
    openLeft(false)
    pane.current?.scrollTo(0, 0)
  }
  function trace(s: typeof subject) {
    pick(s)
    view('trace')
  }
  function trial(k: Key, n = String(facts[k])) {
    setField(k)
    setAmount(n)
    note('')
    if (area === 'write') view('test')
  }
  function edit(action: 'lock' | 'unlock' | 'accept') {
    try {
      setB(update(b, i, action === 'accept' ? base : b.revision, action))
      show(null)
      msg(
        action === 'lock'
          ? '本章已锁定，后续变更将保留原值'
          : action === 'accept'
            ? '新取值已合入，人工文字保留'
            : '已解除锁定',
      )
    } catch (e) {
      msg(String(e))
    }
  }
  function commit() {
    try {
      if (isProtected(field)) throw Error('请在事实矩阵先解除保护')
      const next = publish(b, base, draft, reason)
      setB(next)
      setReply('')
      note('')
      show(null)
      openRight(false)
      msg('已发布底账 v' + latest(next).version + ' · 可在版本记录中复核')
      if (impacted.some((j) => b.chapters[j].lockedAt)) aside('review')
    } catch (e) {
      msg(String(e))
    }
  }
  async function download(kind: 'review' | 'request' = 'review') {
    save(true)
    try {
      const file = kind === 'review' ? await reviewDoc(b) : await requestDoc(b, needs),
        url = URL.createObjectURL(file)
      const a = document.createElement('a')
      a.href = url
      a.download =
        project + '-v' + current.version + (kind === 'review' ? '-审阅稿.docx' : '-客户提资单.docx')
      document.body.append(a)
      a.click()
      a.remove()
      setTimeout(() => URL.revokeObjectURL(url), 30000)
      show(null)
      msg(kind === 'review' ? '已生成 Word 审阅稿' : '已生成客户提资单')
    } catch {
      msg('导出失败，请重试')
    } finally {
      save(false)
    }
  }
  const diff = (from: ReturnType<typeof calc>, to: ReturnType<typeof calc>, ks: Metric[]) =>
    ks.map((k) => (
      <div className="diff" key={k}>
        <span>{info[k][0]}</span>
        <span>{digits(from[k])}</span>
        <ArrowRight />
        <strong>
          {digits(to[k])}
          <small>{info[k][1]}</small>
        </strong>
      </div>
    ))
  const displayRef = (n: number) => (
    <div className="evidence">
      <p className="caption">示例资料 {no(n)}</p>
      <h3>{clauses[n - 1][0]}</h3>
      <p className="muted">{clauses[n - 1][1]}</p>
      <blockquote>{clauses[n - 1][2]}</blockquote>
      {(n === 1 || n === 4) && (
        <div className="candidate">
          <h4>办学规模 · 两个来源</h4>
          {[36, 48].map((v, m) => (
            <button
              className="line"
              key={v}
              onClick={() => {
                trial('classes', String(v))
                note(m ? '规模比选意见 · 方案 B' : '项目任务书 · 第 2 节')
              }}
            >
              {m ? '比选意见' : '任务书'}
              <b>{v} 班</b>
              {facts.classes === v ? '本版' : '试算'} <ArrowUpRight />
            </button>
          ))}
        </div>
      )}
      <h4>当前底账</h4>
      {(n === 1 || n === 4 ? ['classes', 'size'] : n === 2 ? ['land', 'area'] : ['price']).map((k) => (
        <button className="line" key={k} onClick={() => trace(k as Key)}>
          {info[k as Key][0]}
          <b>{fmt(facts[k as Key], k as Key)}</b>
          <ChevronRight />
        </button>
      ))}
    </div>
  )
  const metricInfo = (k: Metric) => (
    <div className="evidence">
      <p className="caption">
        本章底账 v{snap.version} ·{' '}
        {inputs.includes(k as Key) ? (k === 'price' ? '情景假设' : '项目输入') : '计算推导'}
      </p>
      <h3>{info[k][0]}</h3>
      <div className="big">{fmt(calc(snap.facts)[k], k)}</div>
      <blockquote>{valueBasis(b, snap.version, k)}</blockquote>
      {snap.version !== current.version && (
        <p className="alert">
          本章锁在 v{snap.version}。当前底账 v{current.version} 的取值为 {fmt(original[k], k)}
          ，试算从当前底账开始。
        </p>
      )}
      <h4>取值依据</h4>
      {dependencies[k].map((f) => {
        const origin = fieldOrigin(b, snap.version, f)
        return (
          <div key={f} className="eRow">
            <div className="line">
              {info[f][0]}
              <b>{fmt(snap.facts[f], f)}</b>
            </div>
            <p className="muted">
              v{origin.version} · {origin.version === 1 ? info[f][2] : origin.note}
            </p>
            <button
              className="link"
              onClick={() => trace(f === 'price' ? 3 : ['area', 'land'].includes(f) ? 2 : 1)}
            >
              查看原始资料 <ChevronRight />
            </button>
            <button className="link" onClick={() => trial(f)}>
              试算{info[f][0]} <ArrowUpRight />
            </button>
          </div>
        )
      })}
    </div>
  )
  return (
    <Shell
      area={area}
      book={b}
      switchArea={switchArea}
      history={() => show('history')}
      reset={() => show('reset')}
    >
      {area === 'matrix' ? (
        <Matrix
          book={b}
          openChapter={goWrite}
          openArchive={() => switchArea('archive')}
          openComparison={() => switchArea('deduct')}
          trial={(k, n, r) => {
            trial(k, n)
            note(r)
            show('publish')
          }}
        />
      ) : area === 'standards' ? (
        <Standards
          entry={reference}
          book={b}
          openChapter={goWrite}
          openArchive={() => switchArea('archive')}
        />
      ) : area === 'waves' ? (
        <Waves
          book={b}
          openChapter={goWrite}
          openReview={() => switchArea('delivery')}
          openFacts={() => switchArea('matrix')}
        />
      ) : area === 'archive' ? (
        <Archive onUse={source} />
      ) : area === 'delivery' ? (
        <Delivery book={b} openChapter={goWrite} openSource={source} exportReview={() => show('export')} />
      ) : area === 'deduct' ? (
        <Deduct
          book={b}
          inbound={inbound}
          field={field}
          amount={amount}
          valid={valid}
          changeAmount={(n) => trial(field, n)}
          trial={trial}
          publish={() => show('publish')}
          history={() => show('history')}
          archive={() => switchArea('archive')}
          delivery={() => switchArea('delivery')}
          write={goWrite}
        />
      ) : (
        <div className="app">
          <header>
            <div className="title">
              <span>{project}</span>
              <small>edu-school · 底账 v{current.version}</small>
            </div>
            <div className="ops">
              <button className="version" disabled={saving} onClick={() => download('request')}>
                <FileText />
                客户提资单
              </button>
              <button className="primary" onClick={() => show('export')}>
                <FileDown />
                导出审阅稿
              </button>
            </div>
          </header>
          <div className="mobilebar">
            <button onClick={() => openLeft(true)}>
              <PanelLeft /> 目录与资料
            </button>
            <button onClick={() => openRight(true)}>
              推演与审校 <PanelRight />
            </button>
          </div>
          <div className="layout">
            {(left || right) && (
              <button
                className="scrim"
                onClick={() => {
                  openLeft(false)
                  openRight(false)
                }}
                aria-label="关闭侧栏"
              />
            )}
            <nav className={left ? 'show' : ''}>
              <div className="navTabs">
                <button className={mode === 'contents' ? 'selected' : ''} onClick={() => sidebar('contents')}>
                  <ListTree />
                  目录
                </button>
                <button className={mode === 'sources' ? 'selected' : ''} onClick={() => sidebar('sources')}>
                  <FolderOpen />
                  资料
                </button>
              </div>
              {mode === 'contents' ? (
                <>
                  <div className="navCap">
                    304 大纲章节 <span>10</span>
                  </div>
                  <div className="contents">
                    {chapterNames.map((s, j) => (
                      <button
                        key={s}
                        className={'item ' + (i === j ? 'selected' : '')}
                        onClick={() => navigate(j)}
                      >
                        <em>{no(j + 1)}</em>
                        <span>{s}</span>
                        {waiting.includes(j) ? (
                          <CircleAlert className="gold" />
                        ) : b.chapters[j].lockedAt ? (
                          <LockKeyhole />
                        ) : i === j ? (
                          <PencilLine />
                        ) : needs.some((x) => x.i === j && !b.chapters[j].supplement) ? (
                          <span className="co-dot" title="资料留白">
                            ●
                          </span>
                        ) : null}
                      </button>
                    ))}
                  </div>
                </>
              ) : (
                <>
                  <div className="navCap">
                    示例资料 <span>04</span>
                  </div>
                  {clauses.map(([t, s], n) => (
                    <button key={t} className="sourceRow" onClick={() => trace(n + 1)}>
                      <FileText />
                      <div>
                        {t}
                        <small>{s}</small>
                      </div>
                    </button>
                  ))}
                  <p className="hint">选择资料查看引用片段。全部内容为合成示例，未上传文件。</p>
                </>
              )}
              <footer>
                <div className="co-contract">
                  <span>项目事实 · {contracts.facts ? '已冻结' : '未冻结'}</span>
                  <span>章节契约 · {contracts.sections ? '已冻结' : '未冻结'}</span>
                  <button onClick={() => switchArea('matrix')}>
                    核对双契约 <ArrowRight />
                  </button>
                  <button onClick={() => switchArea('archive')}>
                    资料归档 <ChevronRight />
                  </button>
                </div>
                <button onClick={() => switchArea('delivery')}>
                  <ListChecks />
                  审校清单 · {review.length} 项
                </button>
              </footer>
            </nav>
            <main ref={page}>
              <div className="trail">
                <BookOpenText />
                可行性研究报告
                <ChevronRight />
                {index(i)}
                <span>
                  <CheckCheck />
                  {persisted ? '本地保存' : '仅本次会话'}
                </span>
              </div>
              <article>
                <div className="eyebrow">
                  第{cn[i]}章　·　第 {wave(i)} 波
                  <span className="label">
                    {merge.length ? '待合并' : c.lockedAt ? '已锁定' : '审阅中'} · v{snap.version}
                  </span>
                </div>
                <h1>{chapterNames[i]}</h1>
                <div className="co-context">
                  <div className="co-steps">
                    {(['骨架', '核心版', '完整扩写'] as const).map((label) => (
                      <button aria-pressed={stage === label} key={label} onClick={() => setStage(label)}>
                        {label}
                      </button>
                    ))}
                  </div>
                  <span>{need ? (c.supplement ? '补录待核' : '1 处留白') : '章节草稿'}</span>
                </div>
                {merge.length > 0 && (
                  <button className="notification" onClick={() => show('merge')}>
                    <CircleAlert />
                    本章保留 v{snap.version} 的取值，{merge.length} 项发生变化 <b>核对差异</b>
                  </button>
                )}
                {stage === '骨架' ? (
                  <Outline book={b} i={i} open={() => setStage('核心版')} />
                ) : (
                  <>
                    <Manuscript
                      key={i + '-' + String(c.lockedAt) + '-' + generation}
                      body={c.body}
                      facts={snap.facts}
                      inspect={trace}
                      cite={trace}
                      locked={!!c.lockedAt}
                      onLock={() => (merge.length ? show('merge') : edit(c.lockedAt ? 'unlock' : 'lock'))}
                      onEdit={(body) => setB((book) => update(book, i, book.revision, 'edit', body))}
                    />
                    {linkedStandards(i).length > 0 && (
                      <div className="co-refs">
                        核对样册
                        {linkedStandards(i).map((row) => (
                          <button
                            title={row.scope}
                            key={row.id}
                            onClick={() => {
                              switchArea('standards')
                              setReference(row.id)
                            }}
                          >
                            {row.id}　{row.title} <ArrowUpRight />
                          </button>
                        ))}
                      </div>
                    )}
                    <Gap
                      key={i + '-' + generation}
                      book={b}
                      i={i}
                      expanded={stage === '完整扩写'}
                      open={(value) => setStage(value ? '完整扩写' : '核心版')}
                      standards={() => switchArea('standards')}
                      accept={(rev, value) => {
                        try {
                          setB(supplement(b, i, rev, value))
                          resetEditor((g) => g + 1)
                          setStage('核心版')
                          msg('已追加补录段落，仍需核对来源')
                        } catch (e) {
                          msg(String(e))
                        }
                      }}
                    />
                    {tables[i + 1] && (
                      <div className="tableWrap">
                        <div className="fig">
                          <span>表 {i + 1}-1</span>
                          {i === 2 ? '办学规模与主要指标' : i === 6 ? '地上建安费情景测算' : '主要设计指标'}
                        </div>
                        <table>
                          <thead>
                            <tr>
                              <th>指标</th>
                              <th>单位</th>
                              <th>取值</th>
                              <th>来源或计算依据</th>
                            </tr>
                          </thead>
                          <tbody>
                            {tables[i + 1].map((k) => (
                              <tr key={k}>
                                <td>{info[k][0]}</td>
                                <td>{info[k][1]}</td>
                                <td>
                                  <button onClick={() => trace(k)}>{digits(calc(snap.facts)[k])}</button>
                                </td>
                                <td>{valueBasis(b, snap.version, k)}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </>
                )}
                <div className="bottom">
                  <button disabled={!i} onClick={() => navigate(i - 1)}>
                    <ChevronLeft />
                    上一章
                  </button>
                  <button disabled={i === 9} onClick={() => navigate(i + 1)}>
                    下一章
                    <ChevronRight />
                  </button>
                </div>
              </article>
            </main>
            <aside ref={pane} className={right ? 'show' : ''}>
              <div className="asideTabs">
                {(
                  [
                    ['test', '助手', SlidersHorizontal],
                    ['trace', '溯源与原文', LibraryBig],
                    ['review', 'Diff-Audit', ListChecks],
                  ] as const
                ).map(([k, t, I]) => (
                  <button className={tab === k ? 'selected' : ''} key={k} onClick={() => view(k)}>
                    <I />
                    {t}
                    {k === 'review' && waiting.length > 0 && <sup>{waiting.length}</sup>}
                  </button>
                ))}
                <button className="hideSide" onClick={() => openRight(false)}>
                  <X />
                </button>
              </div>
              {tab === 'test' ? (
                <div className="inside">
                  <div className="rowTitle">
                    <h3>变更推演</h3>
                    <span className="badge">本地计算</span>
                  </div>
                  <form
                    className="co-ask"
                    onSubmit={(e) => {
                      e.preventDefault()
                      if (!question.trim()) return
                      setReply(answer(question, b).a)
                      const m = question.match(/(\d+)\s*班/)
                      if (m && +m[1] >= 1 && +m[1] <= 150) trial('classes', String(+m[1]))
                      setQuestion('')
                    }}
                  >
                    <input
                      aria-label="共编助手提问"
                      value={question}
                      onChange={(e) => setQuestion(e.target.value)}
                      placeholder="试问“调整至 48 班”"
                    />
                    <button disabled={!question.trim()} aria-label="提交问题">
                      <ArrowRight />
                    </button>
                  </form>
                  {reply && <div className="co-output">{reply}</div>}
                  <label className="choose">
                    调整条件
                    <select
                      aria-label="调整条件"
                      value={field}
                      onChange={(e) => trial(e.target.value as Key)}
                    >
                      {inputs.map((k) => (
                        <option key={k} value={k}>
                          {info[k][0]}
                        </option>
                      ))}
                    </select>
                    <ChevronDown />
                  </label>
                  <div className="inputGrid">
                    <div>
                      当前 v{current.version}
                      <div className="old">
                        {digits(facts[field])} <small>{info[field][1]}</small>
                      </div>
                    </div>
                    <ArrowRight />
                    <div>
                      试算值
                      <div className="step">
                        <button title="减少" onClick={() => trial(field, String(num - 1))}>
                          <Minus />
                        </button>
                        <input
                          aria-label="试算值"
                          type="number"
                          inputMode="numeric"
                          value={amount}
                          onChange={(e) => trial(field, e.target.value)}
                        />
                        <button title="增加" onClick={() => trial(field, String(num + 1))}>
                          <Plus />
                        </button>
                      </div>
                    </div>
                  </div>
                  {!valid ? (
                    <div className="alert">请输入 {limits[field].join(' 至 ')} 的整数。</div>
                  ) : changed.length ? (
                    <>
                      <div className="headline">
                        <h4>指标变化</h4>
                        <small>{changed.length} 项</small>
                      </div>
                      {diff(original, future, changed)}
                      <p className="insight">
                        {['classes', 'size'].includes(field)
                          ? '地上面积和单价未变，地上建安费试算维持 ' +
                            digits(original.cost) +
                            ' 万元。需复核空间能否满足新的学位规模。'
                          : field === 'area'
                            ? '按单价假设同步试算地上建安费，总投资仍待正式估算。'
                            : field === 'land'
                              ? '用地变更需重新核对规划条件。建筑面积不自动调整。'
                              : '单价为示例假设，需用审定估算表替换。'}
                      </p>
                      <div className="headline">
                        <h4>涉及章节</h4>
                        <small>{impacted.length} 章</small>
                      </div>
                      {impacted.map((j) => (
                        <button className="affected" key={j} onClick={() => navigate(j)}>
                          <em>{no(j + 1)}</em>
                          {chapterNames[j]}
                          {b.chapters[j].lockedAt ? <LockKeyhole className="gold" /> : <ChevronRight />}
                        </button>
                      ))}
                      <button
                        className="primary wide"
                        onClick={() => {
                          show('publish')
                        }}
                      >
                        核对并发布 <ArrowRight />
                      </button>
                      <p className="footnote">试算不会修改正文或已发布底账</p>
                    </>
                  ) : (
                    <div className="nochange">
                      <Check /> 与当前底账相同
                    </div>
                  )}
                </div>
              ) : tab === 'trace' ? (
                <div className="inside">
                  {typeof subject === 'number' ? displayRef(subject) : metricInfo(subject)}
                  <button className="secondary wide" onClick={() => view('test')}>
                    <GitCompareArrows />
                    返回试算
                  </button>
                </div>
              ) : (
                <div className="inside">
                  <h3>变更差异与审校</h3>
                  {current.version > 1 ? (
                    <>
                      <p className="muted">
                        底账 v{current.version - 1} → v{current.version}
                      </p>
                      {diff(
                        calc(b.entries[current.version - 2].facts),
                        original,
                        differences(b.entries[current.version - 2].facts, current.facts),
                      )}
                    </>
                  ) : (
                    <p className="muted">初始底账，暂未发布变更。</p>
                  )}
                  <button className="secondary wide" onClick={() => switchArea('waves')}>
                    查看三波次与核对结果 <ArrowRight />
                  </button>
                  <p className="muted">底账 v{current.version} · 正式报批未开放</p>
                  {waiting.map((j) => (
                    <button
                      key={j}
                      className="notification"
                      onClick={() => {
                        navigate(j)
                        show('merge')
                      }}
                    >
                      <LockKeyhole />
                      {index(j)} · 核对锁定数据
                      <ChevronRight />
                    </button>
                  ))}
                  {review
                    .filter((w) => !w.includes('锁定数据'))
                    .map((w, n) => (
                      <div key={n} className="audit">
                        <CircleDashed />
                        {w}
                      </div>
                    ))}
                  <button className="secondary wide" onClick={() => show('export')}>
                    <FileCheck2 />
                    审阅稿预检
                  </button>
                </div>
              )}
            </aside>
          </div>
        </div>
      )}
      {toast && (
        <div role="status" className="toast">
          {toast}
        </div>
      )}
      <dialog ref={dlg} onCancel={() => setModal(null)} aria-label="项目操作">
        <div className="dialoghead">
          <h2>
            {modal === 'publish'
              ? '发布底账 v' + (current.version + 1)
              : modal === 'merge'
                ? '核对锁定数据'
                : modal === 'history'
                  ? '版本与决策'
                  : modal === 'reset'
                    ? '重置本地示例'
                    : '导出审阅稿'}
          </h2>
          <button aria-label="关闭" onClick={() => show(null)}>
            <X />
          </button>
        </div>
        {modal === 'publish' && (
          <>
            <p>将更新 {impacted.length} 章的关联取值，锁定章节保留原文并生成待核差异。发布后仍需专业复核。</p>
            {diff(original, future, changed)}
            {protectedField && <div className="alert">该字段已锁定。请在项目事实矩阵解除保护后再发布。</div>}
            <label className="textLabel">
              决策依据
              <textarea
                autoFocus
                maxLength={240}
                placeholder="填写本次调整的理由或资料出处"
                value={reason}
                onChange={(e) => note(e.target.value)}
              />
            </label>
            <button
              className="primary wide"
              disabled={protectedField || !reason.trim() || !valid || !changed.length || foreign}
              onClick={commit}
            >
              确认发布 v{current.version + 1}
            </button>
          </>
        )}
        {modal === 'merge' && (
          <>
            <p>
              {chapter(i)} · v{snap.version} → v{current.version}
            </p>
            {diff(calc(snap.facts), original, merge)}
            <p>合入仅更新关联数据，保留人工文字和本章锁定状态。论证内容需人工核查。</p>
            <button className="primary wide" onClick={() => edit('accept')}>
              确认合入当前值
            </button>
            <button className="secondary wide" onClick={() => show(null)}>
              暂时保留旧值
            </button>
          </>
        )}
        {modal === 'history' && (
          <>
            <p>项目底账的事实快照与发布依据。正文修订不在此记录内。</p>
            {b.entries
              .slice()
              .reverse()
              .map((v) => (
                <div className="timeline" key={v.version}>
                  <b>
                    v{v.version}　{v.note}
                  </b>
                  <div>
                    {inputs.map((k) => (
                      <span key={k}>
                        {info[k][0]} {fmt(v.facts[k], k)}
                      </span>
                    ))}
                  </div>
                </div>
              ))}
          </>
        )}
        {modal === 'export' && (
          <>
            <div className="sum">
              <FileText />
              <div>
                {project}
                <small>底账 v{current.version}　/　10 章　/　.docx</small>
              </div>
            </div>
            <p>Word 含各章取值版本、来源、决策记录与以下待核事项。示例数据不可用于正式报批。</p>
            {waiting.length > 0 && (
              <button
                className="notification"
                onClick={() => {
                  goWrite(waiting[0])
                  show('merge')
                }}
              >
                请先核对锁定章节的旧值
                <ChevronRight />
              </button>
            )}
            {review.map((w) => (
              <div className="audit" key={w}>
                <CircleAlert />
                {w}
              </div>
            ))}
            <button
              className="primary wide"
              disabled={saving || foreign || waiting.length > 0}
              onClick={() => download()}
            >
              <FileDown />
              {saving ? '正在生成…' : '下载 Word 审阅稿'}
            </button>
          </>
        )}
        {modal === 'reset' && (
          <>
            <p>将清空示例正文、底账、保护锁、双契约及摘录核对记录。请先下载需要保留的审阅稿。</p>
            <button
              className="danger wide"
              onClick={() => {
                clearContracts()
                switchArea('write')
                setB(seed())
                resetEditor((g) => g + 1)
                show(null)
                navigate(4)
                trial('classes', '48')
                openRight(false)
                sidebar('contents')
                msg('已恢复本地示例')
              }}
            >
              确认重置
            </button>
          </>
        )}
      </dialog>
      {foreign && (
        <div className="blocking">
          其他页面已更新该项目，请重新载入。
          <button className="primary" onClick={() => location.reload()}>
            重新载入
          </button>
        </div>
      )}
    </Shell>
  )
}
createRoot(document.getElementById('root')!).render(<Workbench />)
