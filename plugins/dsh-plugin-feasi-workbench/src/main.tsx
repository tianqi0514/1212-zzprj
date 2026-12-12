import { useState, useEffect, useRef } from 'react'
import { createRoot } from 'react-dom/client'
import {
  PanelLeft,
  PanelRight,
  FileDown,
  FileText,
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
import { keepManual } from './manual'
import { reviewStamp } from './review'
import { ensureIds } from './identity'
import { Manuscript } from './editor.tsx'
import { reviewDoc, requestDoc } from './word.ts'
import './style.css'
import { LiveWorkspace } from './LiveWorkspace'
import { Shell, allAreas, type Area } from './shell'
import { Deduct } from './deduct'
import { Archive } from './archive'
import { Delivery } from './delivery'
import { Matrix } from './matrix'
import { Standards, linkedStandards } from './standards'
import { Waves } from './waves'
import { clearContracts, contractStatus, isProtected } from './contract'
import { Gap, Outline, needs, supplement } from './coedit'
import { answer } from './assistant'

const cn = '一二三四五六七八九十'
const no = (n: number) => String(n).padStart(2, '0')
const index = (n: number) => '第' + cn[n] + '章'
const chapter = (n: number) => index(n) + '　' + chapterNames[n]
const prepare = (b: Book): Book => ({
  ...b,
  chapters: b.chapters.map((c) => ({ ...c, body: ensureIds(c.body) })),
})
const demo = () => {
  try {
    const raw = localStorage.getItem(storageKey)
    if (raw) {
      const b = JSON.parse(raw)
      calc(latest(b).facts)
      if (b.chapters?.length === 10) return prepare(b as Book)
    }
  } catch {}
  return prepare(seed())
}
type Modal = 'publish' | 'history' | 'merge' | 'export' | 'reset' | null
function Workbench() {
  const [area, setArea] = useState<Area>('write')
  const [stage, setStage] = useState<'骨架' | '核心版' | '完整扩写'>('核心版')
  const [question, setQuestion] = useState(''),
    [reply, setReply] = useState('')
  const [reference, setReference] = useState('')
  const [inbound, sendToSource] = useState(0)
  const [from, setFrom] = useState<Area[]>([])
  const [confirmFlow, confirm] = useState(false)
  const [mergeTarget, target] = useState<number | null>(null)
  const [resumeExport, resume] = useState(false)
  function switchArea(next: Area, route: Area[] = []) {
    setFrom(route)
    confirm(false)
    openLeft(false)
    openRight(false)
    setReference('')
    sendToSource(0)
    setArea(next)
  }
  function drill(next: Area) {
    const existing = from.indexOf(next)
    switchArea(next, existing >= 0 ? from.slice(0, existing) : [...from, area])
  }
  function goWrite(n = i) {
    drill('write')
    if (n !== i) navigate(n)
    sidebar('contents')
    aside(pending(b, n).length ? 'review' : 'test')
  }
  function fillChapter(n: number) {
    goWrite(n)
    if (!b.chapters[n].supplement && needs.some((row) => row.i === n)) {
      setStage('完整扩写')
      requestAnimationFrame(() => {
        page.current?.querySelector('.co-gap')?.scrollIntoView({ block: 'nearest' })
      })
    }
  }
  function source(r: number) {
    drill('deduct')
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
    [amount, setAmount] = useState(() => String(latest(b).version === 1 ? 48 : latest(b).facts.classes))
  const trialCache = useRef<Partial<Record<Key, { amount: string; reason: string }>>>({})
  const [started, startTrial] = useState(false)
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
  const activeBook = useRef(b)
  activeBook.current = b
  const page = useRef<HTMLDivElement>(null),
    pane = useRef<HTMLDivElement>(null),
    dlg = useRef<HTMLDialogElement>(null)
  const c = b.chapters[i],
    current = latest(b),
    snap = pinned(b, i),
    facts = current.facts,
    num = Number(amount)
  const valid =
    /^\d+$/.test(amount) && Number.isSafeInteger(num) && num >= limits[field][0] && num <= limits[field][1]
  const draft = { ...facts, [field]: valid ? num : facts[field] },
    impacted = affected(b, draft)
  const changed = differences(facts, draft),
    original = calc(facts),
    future = calc(draft)
  const waiting = b.chapters.flatMap((_, j) => (pending(b, j).length ? [j] : [])),
    review = blockers(b)
  const merge = pending(b, i)
  const mergeIndex = mergeTarget ?? i
  const lockedSnapshot = pinned(b, mergeIndex)
  const back = from[from.length - 1]
  const trialSource = (k: Key, n: string) =>
    k === 'classes' && n === '48'
      ? '规模比选意见 · 方案 B'
      : k === 'classes' && n === '36'
        ? '项目任务书 · 第 2 节'
        : ''
  useEffect(() => {
    function escape(e: KeyboardEvent) {
      if (e.key === 'Escape' && !document.querySelector('dialog[open]')) {
        openLeft(false)
        openRight(false)
      }
    }
    window.addEventListener('keydown', escape)
    return () => window.removeEventListener('keydown', escape)
  }, [])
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
    if (v !== 'merge') {
      target(null)
      resume(false)
    }
    setBase(b.revision)
    setModal(v)
  }
  function resolveLock(n: number) {
    target(n)
    resume(modal === 'export')
    show('merge')
  }
  function preview() {
    if (!reason.trim()) note(trialSource(field, amount))
    show('publish')
  }
  function navigate(n: number) {
    openLeft(false)
    openRight(false)
    if (n === i) return
    select(n)
    try {
      sessionStorage.setItem('feasi.c.chapter', String(n))
    } catch {}
    setStage('核心版')
    setReply('')
    setQuestion('')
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
  function trial(k: Key, n?: string, why?: string) {
    if (k !== field) trialCache.current[field] = { amount, reason }
    const previous = k === field ? { amount, reason } : trialCache.current[k]
    const value = n ?? previous?.amount ?? String(facts[k])
    setField(k)
    setReply('')
    startTrial(true)
    setAmount(value)
    note(why ?? (previous?.amount === value ? previous.reason : ''))
    if (area === 'write' && tab !== 'test') view('test')
  }
  function chatTrial(q: string) {
    const match = q.match(/(\d+)\s*班/)
    if (match && +match[1] >= 1 && +match[1] <= 150) trial('classes', String(+match[1]))
  }
  function edit(action: 'lock' | 'unlock' | 'accept') {
    try {
      setB(update(b, action === 'accept' ? mergeIndex : i, action === 'accept' ? base : b.revision, action))
      show(action === 'accept' && resumeExport ? 'export' : null)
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
      startTrial(false)
      trialCache.current = {}
      setAmount(String(latest(next).facts[field]))
      setReply('')
      note('')
      show(null)
      openRight(false)
      msg('已发布底账 v' + latest(next).version)
      if (impacted.some((j) => b.chapters[j].lockedAt)) aside('review')
    } catch (e) {
      msg(String(e))
    }
  }
  async function download(kind: 'review' | 'request' = 'review') {
    save(true)
    try {
      const snapshot = reviewStamp(b)
      const file = kind === 'review' ? await reviewDoc(b) : await requestDoc(b, needs)
      if (reviewStamp(activeBook.current) !== snapshot || foreign) {
        show(null)
        msg('稿件已变更，请重新导出')
        return
      }
      const url = URL.createObjectURL(file)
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
      <h3>{clauses[n - 1][0]}</h3>
      <p className="muted">{clauses[n - 1][1]}</p>
      <blockquote>{clauses[n - 1][2]}</blockquote>
      {(n === 1 || n === 4) && (
        <div className="candidate">
          <h4>办学规模</h4>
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
      switchArea={(a) => switchArea(a)}
      openTrial={chatTrial}
      back={
        back
          ? {
              label: back === 'write' ? index(i) : allAreas[back],
              action: () => switchArea(back, from.slice(0, -1)),
            }
          : undefined
      }
      history={() => show('history')}
      reset={() => show('reset')}
    >
      {area === 'matrix' ? (
        <Matrix
          book={b}
          openChapter={goWrite}
          fillChapter={fillChapter}
          cancelConfirm={confirmFlow ? () => switchArea('waves') : undefined}
          openArchive={() => drill('archive')}
          openComparison={() => drill('deduct')}
          requestConfirm={confirmFlow}
          onConfirmed={confirmFlow ? () => switchArea('waves') : undefined}
          proposed={started ? { field, amount, reason } : undefined}
          onPropose={trial}
          trial={(k, n, r) => {
            trial(k, n)
            note(r)
            show('publish')
          }}
        />
      ) : area === 'standards' ? (
        <Standards entry={reference} book={b} openChapter={goWrite} openArchive={() => drill('archive')} />
      ) : area === 'waves' ? (
        <Waves
          book={b}
          openChapter={goWrite}
          fillChapter={fillChapter}
          openReview={() => drill('delivery')}
          openFacts={() => drill('matrix')}
          requestConfirm={() => {
            drill('matrix')
            confirm(true)
          }}
          resolveLock={resolveLock}
        />
      ) : area === 'archive' ? (
        <Archive onUse={source} />
      ) : area === 'delivery' ? (
        <Delivery
          resolveLock={resolveLock}
          book={b}
          openChapter={goWrite}
          fillChapter={fillChapter}
          openSource={source}
          exportReview={() => show('export')}
        />
      ) : area === 'deduct' ? (
        <Deduct
          book={b}
          inbound={inbound}
          field={field}
          amount={amount}
          valid={valid}
          changeAmount={(n) => trial(field, n)}
          trial={trial}
          publish={preview}
          history={() => show('history')}
          archive={() => drill('archive')}
          delivery={() => drill('delivery')}
          write={goWrite}
        />
      ) : null}
      <div className="app" style={area === 'write' ? undefined : { display: 'none' }}>
        <header>
          <div className="title">
            <span>{project}</span>
            <small>示例</small>
          </div>
          <div className="ops">
            <span className="co-saved" role="status">
              <CheckCheck />
              {persisted ? '已存本机' : '仅本次会话'}
            </span>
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
                        <span className="co-dot" title="待补资料">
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
              </>
            )}
            <footer>
              <div className="co-contract">
                <button onClick={() => drill('matrix')}>
                  {contracts.sections ? '本版已确认' : '核对项目事实'} <ChevronRight />
                </button>
                <button onClick={() => drill('archive')}>
                  资料归档 <ChevronRight />
                </button>
              </div>
              <button onClick={() => drill('delivery')}>
                <ListChecks />
                审校清单 · {review.length} 项
              </button>
            </footer>
          </nav>
          <main ref={page}>
            <article>
              <h1>{chapter(i)}</h1>
              <div className="co-context">
                <div className="co-steps">
                  {(['骨架', '核心版', '完整扩写'] as const).map((label, n) =>
                    n === 2 && (!need || c.supplement) ? null : (
                      <button
                        title={label}
                        aria-pressed={stage === label}
                        key={label}
                        onClick={() => setStage(label)}
                      >
                        {['大纲', '正文', '补写'][n]}
                      </button>
                    ),
                  )}
                </div>
                {c.lockedAt && <span>已锁定 · v{snap.version}</span>}
              </div>
              {merge.length > 0 && (
                <button className="notification" onClick={() => show('merge')}>
                  <CircleAlert />
                  本章保留 v{snap.version} 的取值，{merge.length} 项发生变化 <b>核对差异</b>
                </button>
              )}
              {stage === '骨架' ? <Outline book={b} i={i} open={() => setStage('核心版')} /> : null}
              <div hidden={stage === '骨架'}>
                <Manuscript
                  key={i + '-' + String(c.lockedAt) + '-' + generation}
                  book={b}
                  chapterIndex={i}
                  keep={(item, why) => {
                    try {
                      setB(keepManual(b, i, item, why))
                      msg('已记录保留依据')
                    } catch (e) {
                      msg(String(e))
                    }
                  }}
                  body={c.body}
                  facts={snap.facts}
                  inspect={trace}
                  cite={trace}
                  locked={!!c.lockedAt}
                  needsMerge={merge.length > 0}
                  onLock={() => (merge.length ? show('merge') : edit(c.lockedAt ? 'unlock' : 'lock'))}
                  onEdit={(body) => setB((book) => update(book, i, book.revision, 'edit', body))}
                />
                {linkedStandards(i).length > 0 && (
                  <div className="co-refs">
                    相关标准
                    {linkedStandards(i).map((row) => (
                      <button
                        title={row.scope}
                        key={row.id}
                        onClick={() => {
                          drill('standards')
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
                  standards={() => {
                    drill('standards')
                    setReference(linkedStandards(i)[0]?.id ?? '')
                  }}
                  needsMerge={merge.length > 0}
                  unlock={() => (merge.length ? show('merge') : edit('unlock'))}
                  accept={(rev, value) => {
                    try {
                      setB(supplement(b, i, rev, value))
                      resetEditor((g) => g + 1)
                      setStage('核心版')
                      msg('已更新补录，出处待核')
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
              </div>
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
                  ['test', '试算', SlidersHorizontal],
                  ['trace', '依据', LibraryBig],
                  ['review', '审校', ListChecks],
                ] as const
              ).map(([k, t, I]) => (
                <button className={tab === k ? 'selected' : ''} key={k} onClick={() => view(k)}>
                  <I />
                  {t}
                  {k === 'review' && waiting.length > 0 && <sup>{waiting.length}</sup>}
                </button>
              ))}
              <button className="hideSide" aria-label="关闭侧栏面板" onClick={() => openRight(false)}>
                <X />
              </button>
            </div>
            {tab === 'test' ? (
              <div className="inside">
                <form
                  className="co-ask"
                  onSubmit={(e) => {
                    e.preventDefault()
                    if (!question.trim()) return
                    chatTrial(question)
                    setReply(answer(question, b).a)
                    setQuestion('')
                  }}
                >
                  <input
                    aria-label="共编助手提问"
                    value={question}
                    onChange={(e) => setQuestion(e.target.value)}
                    placeholder="试算或提问，如 45 班有多少学位"
                  />
                  <button disabled={!question.trim()} aria-label="提交问题">
                    <ArrowRight />
                  </button>
                </form>
                {reply && <div className="co-output">{reply}</div>}
                <label className="choose">
                  试算条件
                  <select aria-label="调整条件" value={field} onChange={(e) => trial(e.target.value as Key)}>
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
                    当前值
                    <div className="old">
                      {digits(facts[field])} <small>{info[field][1]}</small>
                    </div>
                  </div>
                  <ArrowRight />
                  <div>
                    试算值
                    <div className="step">
                      <button
                        title="减少"
                        disabled={valid && num <= limits[field][0]}
                        onClick={() => trial(field, String((valid ? num : facts[field]) - 1))}
                      >
                        <Minus />
                      </button>
                      <input
                        aria-label="试算值"
                        type="number"
                        inputMode="numeric"
                        min={limits[field][0]}
                        max={limits[field][1]}
                        onFocus={(e) => e.target.select()}
                        value={amount}
                        onChange={(e) => trial(field, e.target.value)}
                      />
                      <button
                        title="增加"
                        disabled={valid && num >= limits[field][1]}
                        onClick={() => trial(field, String((valid ? num : facts[field]) + 1))}
                      >
                        <Plus />
                      </button>
                    </div>
                  </div>
                </div>
                {(!valid || !!changed.length) && (
                  <div className="co-restore">
                    <span>{trialSource(field, amount) || '未发布'}</span>
                    <button onClick={() => trial(field, String(facts[field]), '')}>还原</button>
                  </div>
                )}
                {!valid ? (
                  <div className="alert">请输入 {limits[field].join(' 至 ')} 的整数。</div>
                ) : changed.length ? (
                  <>
                    <div className="headline">
                      <h4>试算结果</h4>
                    </div>
                    {diff(
                      original,
                      future,
                      changed.filter((k) => k !== field),
                    )}
                    {changed.length === 1 && diff(original, future, changed)}
                    <p className="co-sub">
                      {['classes', 'size'].includes(field)
                        ? '地上建安费不变，仍为 ' + digits(original.cost) + ' 万元'
                        : field === 'land'
                          ? '建筑面积不变，需复核规划条件'
                          : '仅测算地上建安费'}
                    </p>
                    {protectedField ? (
                      <button
                        className="secondary wide"
                        onClick={() => {
                          startTrial(true)
                          drill('matrix')
                        }}
                      >
                        <LockKeyhole />
                        前往项目事实解锁
                      </button>
                    ) : (
                      <button className="primary wide" onClick={preview}>
                        预览变更 <ArrowRight />
                      </button>
                    )}
                    <details className="co-impact">
                      <summary>
                        涉及 {impacted.length} 章 <ChevronDown />
                      </summary>
                      {impacted.map((j) => (
                        <button className="affected" key={j} onClick={() => navigate(j)}>
                          <em>{no(j + 1)}</em>
                          {chapterNames[j]}
                          {b.chapters[j].lockedAt ? <LockKeyhole className="gold" /> : <ChevronRight />}
                        </button>
                      ))}
                    </details>
                  </>
                ) : (
                  <div className="nochange">
                    <Check /> 与当前底账相同
                    {field === 'classes' && facts.classes !== 48 && (
                      <button className="link" onClick={() => trial('classes', '48')}>
                        试算 48 班
                      </button>
                    )}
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
                ) : null}
                <button className="secondary wide" onClick={() => drill('waves')}>
                  查看全书检查 <ArrowRight />
                </button>
                <div className="headline">
                  <h4>待核事项</h4>
                </div>
                {waiting.map((j) => (
                  <button key={j} className="notification" onClick={() => resolveLock(j)}>
                    <LockKeyhole />
                    {index(j)} · 核对锁定数据
                    <ChevronRight />
                  </button>
                ))}
                {review
                  .filter((w) => !w.includes('锁定数据') && !w.includes('未接入专业审核'))
                  .map((w) => {
                    const gap = needs.find(({ name }) => w.includes(name.split('与')[0]))
                    const dest = gap?.i ?? Number(w.match(/^第 (\d+) 章/)?.[1]) - 1
                    return (
                      <button
                        key={w}
                        className="audit co-jump"
                        onClick={() => {
                          if (!Number.isInteger(dest)) return drill('delivery')
                          navigate(dest)
                          if (w.includes('手写数值')) {
                            setStage('核心版')
                            requestAnimationFrame(() =>
                              page.current?.querySelector<HTMLButtonElement>('.manual-hint')?.click(),
                            )
                          }
                          if (gap && !b.chapters[dest].supplement) setStage('完整扩写')
                        }}
                      >
                        <CircleDashed />
                        {w}
                        <ChevronRight />
                      </button>
                    )
                  })}
                <button className="secondary wide" onClick={() => show('export')}>
                  <FileCheck2 />
                  审阅稿预检
                </button>
              </div>
            )}
          </aside>
        </div>
      </div>
      {toast && (
        <div role="status" className="toast">
          {toast}
        </div>
      )}
      <dialog ref={dlg} onCancel={() => show(null)} aria-label="项目操作">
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
            <p>
              涉及 {impacted.length} 章。
              {impacted.some((j) => b.chapters[j].lockedAt)
                ? '锁定章节保留原值，需单独核对。'
                : '仅更新关联数值，保留手写内容。'}
            </p>
            {diff(original, future, changed)}
            {protectedField && (
              <button
                className="notification"
                onClick={() => {
                  show(null)
                  startTrial(true)
                  drill('matrix')
                }}
              >
                该字段已锁定，前往项目事实解锁 <ChevronRight />
              </button>
            )}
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
              {chapter(mergeIndex)} · v{lockedSnapshot.version} → v{current.version}
            </p>
            {diff(calc(lockedSnapshot.facts), original, pending(b, mergeIndex))}
            <p>只更新关联数值，保留手写内容和章节锁。</p>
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
            <p>以下事项将随审阅稿一并导出。</p>
            {waiting.length > 0 && (
              <button className="notification" onClick={() => resolveLock(waiting[0])}>
                核对{index(waiting[0])}差异
                <ChevronRight />
              </button>
            )}
            {review
              .filter((w) => !w.includes('锁定数据'))
              .map((w) => (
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
            <p>这会清除本机示例的修改、试算和核对记录，无法撤销。</p>
            <button
              className="danger wide"
              onClick={() => {
                clearContracts()
                switchArea('write')
                setB(prepare(seed()))
                resetEditor((g) => g + 1)
                show(null)
                navigate(4)
                setStage('核心版')
                aside('test')
                setReply('')
                setQuestion('')
                setField('classes')
                setAmount('48')
                note('')
                trialCache.current = {}
                startTrial(false)
                page.current?.scrollTo(0, 0)
                pane.current?.scrollTo(0, 0)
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
createRoot(document.getElementById('root')!).render(
  document.querySelector('meta[name="feasi-service"]') ? <LiveWorkspace /> : <Workbench />,
)
