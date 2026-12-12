import { useState, useLayoutEffect, useRef } from 'react'
import {
  ArrowUpRight,
  Check,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  FolderOpen,
  Search,
  Undo2,
  X,
} from 'lucide-react'
import { calc, chapterNames, fmt, info, latest, pinned, type Book, type Metric } from './domain'
import './standards.css'

type Clause = {
  id: string
  common?: boolean
  title: string
  discipline: string
  chapters: number[] // Display numbers, starting at 1.
  text: string
  scope: string
  metrics?: Metric[]
  formula?: string
  missing?: string
}
const source = '校园建设核对样册'
const library: Clause[] = [
  {
    id: 'A.1',
    common: true,
    title: '主要教学用房所在层',
    discipline: '建筑',
    chapters: [5, 9],
    text: '分别记录建筑总层数和主要教学用房最高所在层。逐层核对功能分布，注明所采用的平面图版本。',
    scope: '核对教学楼的功能布局。不能从建筑总层数推断主要教学用房所在层，也不能据此判定是否合规。',
    missing: '逐层平面图、主要教学用房最高所在层及适用标准原件。',
  },
  {
    id: 'B.1',
    common: true,
    title: '班额与学位规模',
    discipline: '教育',
    chapters: [1, 3, 6],
    text: '按本方案的班数与每班人数计算满班学位数。比较多个方案时，分别记录其班额假设和采用理由。',
    scope: '用于单一班额下的办学规模测算。不同年级班额不同时应分组计算，学位数不能代替实际在校人数。',
    formula: '满班学位数 = 班数 × 每班人数',
    metrics: ['classes', 'size', 'seats'],
  },
  {
    id: 'C.1',
    common: true,
    title: '生均地上建筑面积',
    discipline: '规划',
    chapters: [3, 4, 5],
    text: '按同一方案的地上建筑面积和满班学位数计算生均地上建筑面积。单列地下空间，不合并计入。',
    scope: '用于学校方案之间的面积比较。地上建筑面积的暂定值不能替代规划许可上限。',
    formula: '生均地上面积 = 地上建筑面积 ÷ 满班学位数',
    metrics: ['area', 'seats', 'per'],
  },
  {
    id: 'D.1',
    common: true,
    title: '地上工程建安费',
    discipline: '造价',
    chapters: [7, 10],
    text: '试算地上建安费时，一并列出计价面积、单价假设和未计费用。注明单价的来源和适用时间。',
    scope: '仅用于方案比较。地下工程、设备及其他费用需另计，不能以试算额替代项目总投资。',
    formula: '地上建安费（万元）= 地上建筑面积 × 假设单价 ÷ 10,000',
    metrics: ['area', 'price', 'cost'],
    missing: '正式单价依据、估算总表及费用明细。',
  },
  {
    id: 'A.2',
    title: '实验桌与开敞空间',
    discipline: '建筑',
    chapters: [5],
    text: '实验室布置图分别标注实验桌尺寸、桌间净距和开敞空间范围，并标明测量起止点。',
    scope: '适用于设置实验室的教学楼。未确定实验桌类型时，不套用其他教室的布置参数。',
    missing: '设备布置图、实验桌型号和尺寸表。',
  },
  {
    id: 'C.2',
    title: '可比容积率的用地边界',
    discipline: '规划',
    chapters: [4, 5],
    text: '计算可比容积率前，列出可比用地的边界、扣减项及来源。另列规划管理采用的计容口径。',
    scope: '用于校园用地方案比较。缺少扣减依据时，不能直接将总用地面积视为可比用地面积。',
    metrics: ['land', 'area'],
    missing: '可比用地边界图和扣减项清单。',
  },
  {
    id: 'E.1',
    title: '防火分区与疏散资料',
    discipline: '消防',
    chapters: [5, 9],
    text: '核对防火分区图、疏散示意图和各层功能表是否为同一设计版本，分别列明人员数量的来源。',
    scope: '用于设计资料交接。缺少专项复核时，保留消防专业意见待补。',
    missing: '防火分区及疏散图、消防专业意见。',
  },
  {
    id: 'F.1',
    title: '通风系统运行时段',
    discipline: '暖通',
    chapters: [5, 6, 8],
    text: '按教室、实验室和公共空间分别列出通风方式、使用人数与运行时段。注明假期运行假设。',
    scope: '用于整理运行能耗测算条件。不同使用时段的房间需分开统计。',
    missing: '通风系统清单、运行时段表。',
  },
  {
    id: 'G.1',
    title: '设备负荷与供电条件',
    discipline: '电气',
    chapters: [4, 5],
    text: '汇总教学设备和公用设施的用电需求，核对供电接入条件与设备清单的版本。',
    scope: '用于设备选型前的供电条件梳理。预留负荷与已确定设备负荷分列。',
    missing: '供电接入意见和分项负荷表。',
  },
]
const disciplines = [...new Set(library.map((item) => item.discipline))]
const reviewKey = 'feasi.standards.excerpts.v1'
function readReviews(): string[] {
  try {
    const ids = JSON.parse(sessionStorage.getItem(reviewKey) ?? '[]')
    if (Array.isArray(ids)) return library.filter((s) => ids.includes(s.id)).map((s) => s.id)
  } catch {}
  return []
}
const chaptersOf = (n: number) => library.filter((item) => item.chapters.includes(n))
const label = (n: number) => '第 ' + n + ' 章'
export const linkedStandards = (i: number) => chaptersOf(i + 1).filter((s) => s.common)
type Props = { entry?: string; book: Book; openChapter: (index: number) => void; openArchive: () => void }

function highlight(text: string, words: string[]) {
  // Use literal matches so user input is never parsed as a regular expression.
  const lower = text.toLowerCase()
  const word = words.find((part) => part && lower.includes(part))
  if (!word) return text
  const pos = lower.indexOf(word)
  return (
    <>
      {text.slice(0, pos)}
      <mark>{text.slice(pos, pos + word.length)}</mark>
      {text.slice(pos + word.length)}
    </>
  )
}

const viewKey = 'feasi.standards.view.v1'
function readView() {
  const fresh = {
    all: false,
    discipline: '',
    status: '',
    chapter: 0,
    query: '',
    selected: '',
    reader: false,
    top: 0,
  }
  try {
    const v = JSON.parse(sessionStorage.getItem(viewKey) ?? 'null')
    if (
      v &&
      typeof v.query === 'string' &&
      ['', ...disciplines].includes(v.discipline) &&
      ['', 'todo', 'done'].includes(v.status) &&
      Number.isInteger(v.chapter) &&
      v.chapter >= 0 &&
      v.chapter <= chapterNames.length &&
      typeof v.selected === 'string'
    )
      return {
        ...fresh,
        query: String(v.query),
        discipline: String(v.discipline),
        status: String(v.status),
        chapter: Number(v.chapter),
        selected: String(v.selected),
        reader: !!v.reader,
        all: !!v.all,
        top: Number(v.top) || 0,
      }
  } catch {}
  return fresh
}

export function Standards({ entry, book, openChapter, openArchive }: Props) {
  const [saved] = useState(readView)
  const [all, expand] = useState(saved.all)
  const [discipline, setDiscipline] = useState(saved.discipline)
  const [status, setStatus] = useState(saved.status)
  const [chapter, setChapter] = useState(saved.chapter)
  const [query, setQuery] = useState(saved.query)
  const [selected, select] = useState(saved.selected)
  const [showReader, read] = useState(saved.reader)
  const [coverage, showCoverage] = useState(false)
  const list = useRef<HTMLDivElement>(null)
  const reader = useRef<HTMLDivElement>(null)
  const [reviewed, setReviewed] = useState(readReviews)
  const [volatile, setVolatile] = useState(false)
  const [notice, notify] = useState('')
  const sections = book.chapters.map((_, i) => i + 1)
  const missing = sections.filter((n) => !chaptersOf(n).length)
  const facts = calc(latest(book).facts)
  const words = query.toLowerCase().trim().split(/\s+/)
  const checked = (item: Clause) => reviewed.includes(item.id)
  const matches = library.filter((item) => {
    if (discipline && item.discipline !== discipline) return false
    if (chapter && !item.chapters.includes(chapter)) return false
    if (status && checked(item) !== (status === 'done')) return false
    const index = [
      item.id,
      item.title,
      item.text,
      item.scope,
      item.discipline,
      item.formula,
      item.missing,
      ...item.chapters.map((n) => chapterNames[n - 1]),
    ]
      .join(' ')
      .toLowerCase()
    return words.every((word) => index.includes(word))
  })
  const frequent = matches.filter((item) => item.common)
  const fallback = !all && !frequent.length && matches.length > 0
  const rows = all || fallback ? matches : frequent
  const current = rows.find((s) => s.id === selected) ?? rows[0]
  const index = rows.indexOf(current)
  const next = [...rows.slice(index + 1), ...rows.slice(0, index)].find((item) => !checked(item))
  function savePosition() {
    try {
      sessionStorage.setItem(
        viewKey,
        JSON.stringify({
          all,
          discipline,
          status,
          chapter,
          query,
          selected: current?.id ?? '',
          reader: showReader,
          top: reader.current?.scrollTop ?? 0,
        }),
      )
    } catch {}
  }
  useLayoutEffect(() => {
    if (reader.current && !entry && current?.id === saved.selected) reader.current.scrollTop = saved.top
  }, [])
  useLayoutEffect(() => {
    if (!entry) return
    const target = library.find((item) => item.id === entry)
    if (!target) return
    reset()
    expand(!target.common)
    select(target.id)
    read(true)
    if (reader.current) reader.current.scrollTop = 0
  }, [entry])
  useLayoutEffect(() => {
    list.current?.querySelector('[aria-current="true"]')?.scrollIntoView({ block: 'nearest' })
  }, [current?.id, showReader, all, chapter, discipline, status, query])
  useLayoutEffect(savePosition, [all, discipline, status, chapter, query, current?.id, showReader])
  function reset(n = 0) {
    setQuery('')
    setDiscipline('')
    setStatus('')
    setChapter(n)
    expand(n !== 0)
    showCoverage(false)
    read(false)
    select('')
    notify('')
  }
  function toggle(item: Clause) {
    const done = checked(item)
    const ids = done ? reviewed.filter((id) => id !== item.id) : [...reviewed, item.id]
    setReviewed(ids)
    notify(status ? item.id + (done ? ' 已撤销核对' : ' 已核摘录') : '')
    try {
      sessionStorage.setItem(reviewKey, JSON.stringify(ids))
      setVolatile(false)
    } catch {
      setVolatile(true)
    }
    if (status) {
      const following = rows[index + 1] ?? rows[0]
      if (following !== item) select(following.id)
      else read(false)
    }
  }
  return (
    <div className="st-root">
      <div className="st-layout" data-reader={showReader && !!current}>
        <div className="st-bar">
          <div className="st-title">
            <strong>技术标准库</strong>
            <span className="st-tag">合成示例 · 不作正式依据</span>
            <button className="st-archive" onClick={openArchive}>
              <FolderOpen />
              查看档案
            </button>
          </div>
          <div className="st-summary">
            <span>
              已核摘录{' '}
              <b>
                {reviewed.length} / {library.length}
              </b>
            </span>
            <span>
              关联章节{' '}
              <b>
                {sections.length - missing.length} / {sections.length}
              </b>
            </span>
            <button onClick={() => showCoverage(!coverage)} aria-expanded={coverage}>
              覆盖与缺口 <ChevronDown />
            </button>
            <span role="status">{volatile ? '核对记录仅当前页面有效' : notice}</span>
          </div>
          {coverage && (
            <div className="st-coverage">
              {sections.map((n) => {
                const linked = chaptersOf(n)
                return (
                  <button key={n} onClick={() => (linked.length ? reset(n) : openChapter(n - 1))}>
                    {label(n)} · {chapterNames[n - 1]}
                    <span>
                      {linked.length
                        ? '已核 ' + linked.filter(checked).length + ' / ' + linked.length
                        : '未关联 · 去共编'}{' '}
                      <ChevronRight />
                    </span>
                  </button>
                )
              })}
            </div>
          )}
          <div className="st-tools">
            <div className="st-search">
              <Search />
              <input
                aria-label="搜索技术条文"
                value={query}
                onChange={(e) => {
                  setQuery(e.target.value)
                  notify('')
                }}
                placeholder="搜索专业、条号或关键词…"
              />
              {query && (
                <button aria-label="清除搜索" onClick={() => setQuery('')}>
                  <X />
                </button>
              )}
            </div>
            <select aria-label="专业筛选" value={discipline} onChange={(e) => setDiscipline(e.target.value)}>
              <option value="">全部专业</option>
              {disciplines.map((d) => (
                <option key={d}>{d}</option>
              ))}
            </select>
            <select
              aria-label="章节筛选"
              value={chapter}
              onChange={(e) => setChapter(Number(e.target.value))}
            >
              <option value={0}>全部章节</option>
              {sections.map((n) => (
                <option key={n} value={n}>
                  {label(n)} · {chapterNames[n - 1]}
                </option>
              ))}
            </select>
            <select
              aria-label="核对状态"
              value={status}
              onChange={(e) => {
                setStatus(e.target.value)
                notify('')
              }}
            >
              <option value="">全部状态</option>
              <option value="todo">待核摘录</option>
              <option value="done">已核摘录</option>
            </select>
          </div>
        </div>
        <div className="st-columns">
          <div className="st-results">
            <div className="st-tiers">
              <button
                aria-pressed={!all && !fallback}
                onClick={() => expand(false)}
                disabled={fallback}
                title="L1 常用条文"
              >
                常用条文 <small>{frequent.length}</small>
              </button>
              <button aria-pressed={all || fallback} onClick={() => expand(true)} title="L2 全库检索">
                全库检索 <small>{matches.length}</small>
              </button>
            </div>
            <div className="st-count" role="status">
              {fallback ? '已扩至全库' : '找到 ' + rows.length + ' 条'}
              {!all && matches.length > rows.length && (
                <button onClick={() => expand(true)}>
                  全库另有 {matches.length - rows.length} 条 <ChevronRight />
                </button>
              )}
              {(chapter || discipline || status || query) && (
                <button onClick={() => reset()}>清空筛选</button>
              )}
            </div>
            <div
              className="st-list"
              ref={list}
              key={JSON.stringify([all, chapter, discipline, status, query])}
            >
              {rows.map((item) => (
                <button
                  className="st-item"
                  key={item.id}
                  aria-current={current.id === item.id}
                  onClick={() => {
                    select(item.id)
                    read(true)
                    notify('')
                  }}
                >
                  <span className="st-line">
                    <b>
                      {item.id}　{item.title}
                    </b>
                    <span className={'st-tag' + (checked(item) ? ' st-ok' : '')}>
                      {checked(item) ? '已核摘录' : '待核摘录'}
                    </span>
                  </span>
                  <span className="st-meta">
                    {item.discipline}　·　{item.chapters.map(label).join('、')}
                  </span>
                  {words[0] && words.some((w) => item.text.toLowerCase().includes(w)) && (
                    <span className="st-abstract">{highlight(item.text, words)}</span>
                  )}
                </button>
              ))}
              {!rows.length && <div className="st-empty">没有匹配的条文</div>}
            </div>
          </div>
          {current && (
            <div className="st-reader" ref={reader} onScroll={savePosition} key={current.id}>
              <button className="st-back" onClick={() => read(false)}>
                <ChevronLeft />
                返回检索
              </button>
              <div className="st-line">
                <small>
                  {source} · {current.id}
                </small>
                <span className={'st-tag' + (checked(current) ? ' st-ok' : '')}>
                  {checked(current) ? '已核摘录' : '待核摘录'}
                </span>
              </div>
              <h3>{current.title}</h3>
              <small className="st-mobile-note">合成示例 · 不作正式依据</small>
              <p className="st-quote">{highlight(current.text, words)}</p>
              <h4>适用范围</h4>
              <p>{highlight(current.scope, words)}</p>
              {current.formula && <p className="st-equation">{highlight(current.formula, words)}</p>}
              {current.metrics && (
                <>
                  <h4>
                    底账对照 <small>v{latest(book).version}</small>
                  </h4>
                  {current.metrics.map((k) => (
                    <div key={k} className="st-data">
                      <span>{info[k][0]}</span>
                      <b>{fmt(facts[k], k)}</b>
                    </div>
                  ))}
                </>
              )}
              {current.missing && <p className="st-gap">待补　{highlight(current.missing, words)}</p>}
              <h4>关联章节</h4>
              {current.chapters.map((n) => (
                <button key={n} className="st-link" onClick={() => openChapter(n - 1)}>
                  {label(n)}　{chapterNames[n - 1]}
                  <small>
                    {book.chapters[n - 1].lockedAt ? '锁定 ' : ''}v{pinned(book, n - 1).version}
                  </small>
                  <ArrowUpRight />
                </button>
              ))}
              <div className="st-action">
                <button
                  className={checked(current) ? 'st-undo' : 'st-confirm'}
                  onClick={() => toggle(current)}
                >
                  {checked(current) ? (
                    <>
                      <Undo2 />
                      撤销核对
                    </>
                  ) : (
                    <>
                      <Check />
                      确认已核对摘录
                    </>
                  )}
                </button>
                {checked(current) && next && (
                  <button
                    className="st-confirm"
                    onClick={() => {
                      select(next.id)
                      read(true)
                      notify('')
                    }}
                  >
                    下一条待核 <ChevronRight />
                  </button>
                )}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
