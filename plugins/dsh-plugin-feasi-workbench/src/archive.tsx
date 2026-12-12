import { useEffect, useRef, useState } from 'react'
import { ArrowUpRight, Check, ChevronLeft, FileSearch, Flag, Search, X } from 'lucide-react'
import { clauses } from './domain.ts'
import './archive.css'

const groups = ['项目资料', '标准规范', '历史报告']
type Row = [field: string, result: string, fragment: string]
type Asset = {
  id: string
  group: number
  ref: number
  source: string[]
  scope: string
  limit: string
  rows: Row[]
}
const assets: Asset[] = [
  {
    id: 'XM-01',
    group: 0,
    ref: 1,
    source: clauses[0],
    scope: '任务书原值',
    limit: '36 班为原任务书口径，48 班来自比选意见。这里核对原文，实际采用的规模及理由请查底账决策。',
    rows: [
      ['办学规模', '36 班', '采用 36 班'],
      ['班额', '50 人 / 班', '每班按 50 人测算'],
      ['备选规模', '48 班，需决策', '48 班比选意见'],
    ],
  },
  {
    id: 'XM-02',
    group: 0,
    ref: 2,
    source: clauses[1],
    scope: '方案值',
    limit: '地上建筑面积是方案暂定值。未取得规划上限原件前，不得据此判断是否符合规划条件。',
    rows: [
      ['总用地面积', '32,000 ㎡', '总用地面积为 32,000 ㎡'],
      ['地上建筑面积', '暂按 28,000 ㎡', '暂按 28,000 ㎡'],
    ],
  },
  {
    id: 'XM-03',
    group: 0,
    ref: 3,
    source: clauses[2],
    scope: '情景假设',
    limit: '仅供地上工程情景比较。地上建安费不能代替完整投资估算。',
    rows: [
      ['单价假设', '5,500 元/㎡', '5,500 元/㎡'],
      ['未计费用', '地下工程、设备、其他费用及预备费', '地下工程、设备、其他费用和预备费未计入'],
    ],
  },
  {
    id: 'XM-04',
    group: 0,
    ref: 4,
    source: clauses[3],
    scope: '备选方案',
    limit: '本条记录提议时的取值。核对摘录不会变更底账，采用方案前需测算并记录决策。',
    rows: [
      ['建议规模', '48 班', '调整至 48 班'],
      ['班额', '50 人 / 班', '每班 50 人试算'],
    ],
  },
  {
    id: 'GZ-01',
    group: 1,
    ref: 1,
    scope: '合成规则',
    source: [
      '学位规模一致性核对',
      '示例规则 · 第 1 条',
      '按班数与每班人数的乘积计算满班学位数。正文与指标表应使用同一版班数和班额。',
    ],
    limit: '仅演示核对方法，未经专家核准，无规范效力，禁止作为正式引用。',
    rows: [
      ['学位规模', '班数 × 每班人数', '班数与每班人数的乘积'],
      ['版本检查', '正文与指标表口径一致', '使用同一版班数和班额'],
    ],
  },
  {
    id: 'GZ-02',
    group: 1,
    ref: 2,
    scope: '合成规则',
    source: [
      '建筑面积口径核对',
      '示例规则 · 第 2 条',
      '生均地上面积按地上建筑面积除以满班学位数计算。未提供地下工程资料时，不推断总建筑面积。',
    ],
    limit: '仅演示计算口径，未经专家核准，无规范效力，禁止作为正式引用。',
    rows: [
      ['生均地上面积', '地上建筑面积 ÷ 满班学位数', '地上建筑面积除以满班学位数'],
      ['资料缺口', '地下工程资料缺失时保留总量待核', '不推断总建筑面积'],
    ],
  },
  {
    id: 'GZ-03',
    group: 1,
    ref: 3,
    scope: '合成规则',
    source: [
      '工程费估算范围核对',
      '示例规则 · 第 3 条',
      '地上建安费按地上建筑面积乘以单价假设试算。标注单价来源，单列未计费用。',
    ],
    limit: '仅演示费用核对方法，未经专家核准，无规范效力，禁止作为计价依据。',
    rows: [
      ['地上建安费', '地上建筑面积 × 单价假设', '地上建筑面积乘以单价假设'],
      ['说明要求', '列明来源与费用边界', '标注单价来源，单列未计费用'],
    ],
  },
  {
    id: 'LS-01',
    group: 2,
    ref: 4,
    scope: '写法参考',
    source: [
      '学校建设案例 A · 产出方案',
      '第 3 章 · 规模比选',
      '先列备选规模，再逐项比较学位供给和空间条件，最后记录推荐方案及其前提。',
    ],
    limit: '合成历史片段，仅供章节组织参考。不得将案例内容转作本项目事实或正式引文。',
    rows: [
      ['比较维度', '学位与空间', '学位供给和空间条件'],
      ['结论写法', '同时列出前提', '推荐方案及其前提'],
    ],
  },
  {
    id: 'LS-02',
    group: 2,
    ref: 3,
    scope: '写法参考',
    source: [
      '学校建设案例 B · 费用说明',
      '第 7 章 · 估算范围',
      '先说明测算范围，再列出单价的假设条件，最后说明哪些费用需在下阶段补充。',
    ],
    limit: '合成历史片段，仅供章节组织参考。不得套用案例单价或引用为估算依据。',
    rows: [
      ['段落顺序', '范围、假设、待补费用', '先说明测算范围，再列出单价的假设条件'],
      ['待补事项', '列明后续补充项', '哪些费用需在下阶段补充'],
    ],
  },
]
const statuses = ['全部', '待核对', '已核对', '有疑问']
type Review = Record<string, 2 | 3>
const reviewKey = 'feasi.archive.excerpts.v1'
function readReview(): Review {
  try {
    const data = JSON.parse(sessionStorage.getItem(reviewKey) || '{}')
    return Object.fromEntries(Object.entries(data).filter(([, v]) => v === 2 || v === 3)) as Review
  } catch {
    return {}
  }
}
const normalize = (s: string) => s.toLowerCase().replace(/[\s,，]/g, '')

export function Archive({ onUse }: { onUse: (ref: number) => void }) {
  const [group, setGroup] = useState(0)
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState(0)
  const [selected, select] = useState('')
  const [detail, showDetail] = useState(false)
  const [review, setReview] = useState(readReview)
  const [volatile, setVolatile] = useState(false)
  const [message, setMessage] = useState('')
  const entries = assets.filter((a) => a.group === group)
  const visible = entries.filter(
    (a) =>
      (!filter || (review[a.id] ?? 1) === filter) &&
      normalize([a.id, ...a.source, a.scope, ...a.rows.flat()].join(' ')).includes(normalize(query)),
  )
  const current = visible.find((a) => a.id === selected) ?? visible[0]
  function reset(index: number) {
    setGroup(index)
    setFilter(0)
    setQuery('')
    select('')
    setMessage('')
    showDetail(false)
  }
  function check(item: Asset, v: 1 | 2 | 3) {
    const next = { ...review }
    if (v === 1) delete next[item.id]
    else next[item.id] = v
    setReview(next)
    try {
      sessionStorage.setItem(reviewKey, JSON.stringify(next))
      setVolatile(false)
    } catch {
      setVolatile(true)
    }
    setMessage(item.source[0] + ' · ' + statuses[v])
    if (filter && filter !== v) showDetail(false)
  }
  return (
    <div className="ar-root">
      <div className="ar-layout" data-detail={detail && !!current}>
        <div className="ar-side">
          <div className="ar-tools">
            <div className="ar-tabs">
              {groups.map((label, i) => (
                <button key={label} aria-pressed={group === i} onClick={() => reset(i)}>
                  {label}
                  <small>{assets.filter((a) => a.group === i).length}</small>
                </button>
              ))}
            </div>
            <label className="ar-search">
              <Search />
              <input
                aria-label="搜索本类资料"
                placeholder="搜索名称、编号、原文…"
                value={query}
                onChange={(e) => {
                  setQuery(e.target.value)
                  setMessage('')
                }}
              />
              {query && (
                <button aria-label="清除搜索" onClick={() => setQuery('')}>
                  <X />
                </button>
              )}
            </label>
            <div className="ar-filters">
              {statuses.map((text, i) => (
                <button
                  key={text}
                  aria-pressed={filter === i}
                  onClick={() => {
                    setFilter(i)
                    setMessage('')
                  }}
                >
                  {text}
                </button>
              ))}
            </div>
          </div>
          <div className="ar-list" key={group + '-' + filter + '-' + query}>
            {visible.map((a) => {
              const state = review[a.id] ?? 1
              return (
                <button
                  key={a.id}
                  className="ar-item"
                  aria-current={current.id === a.id}
                  onClick={() => {
                    select(a.id)
                    showDetail(true)
                    setMessage('')
                  }}
                >
                  <strong>{a.source[0]}</strong>
                  <span>
                    {a.id} · {a.scope}
                    <em className={'ar-tag ar-s' + state}>{statuses[state]}</em>
                  </span>
                </button>
              )
            })}
            {!visible.length && (
              <div className="ar-empty">
                没有符合条件的资料<button onClick={() => reset(group)}>清空筛选</button>
              </div>
            )}
          </div>
          <div className="ar-foot" role="status">
            {message || '合成示例 · ' + visible.length + ' 份资料'}
            <br />
            {volatile ? '核对记录仅在当前页面有效' : '核对记录仅在本标签页内保留'}
          </div>
        </div>
        {current && (
          <Detail
            key={current.id}
            item={current}
            state={review[current.id] ?? 1}
            onBack={() => showDetail(false)}
            onUse={onUse}
            check={(v) => check(current, v)}
          />
        )}
      </div>
    </div>
  )
}

function Detail({
  item,
  state,
  onUse,
  onBack,
  check,
}: {
  item: Asset
  state: number
  onUse: (ref: number) => void
  onBack: () => void
  check: (v: 1 | 2 | 3) => void
}) {
  const [focus, setFocus] = useState<number | null>(null)
  const excerpt = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (focus !== null) excerpt.current?.scrollIntoView({ block: 'nearest' })
  }, [focus])
  const [title, location, quote] = item.source
  const fragment = focus === null ? '' : item.rows[focus][2]
  const start = quote.indexOf(fragment)
  return (
    <div className="ar-page">
      <div className="ar-head">
        <button className="ar-back" onClick={onBack}>
          <ChevronLeft />
          资料列表
        </button>
        <div className="ar-caption">
          <strong>{title}</strong>
          <div>
            {item.id}
            <span className="ar-tag">{item.scope}</span>
            <span className={'ar-tag ar-s' + state}>{statuses[state]}</span>
          </div>
        </div>
        <button
          className="ar-btn"
          aria-expanded={focus !== null}
          onClick={() => setFocus(focus === null ? 0 : null)}
        >
          <FileSearch />
          {focus === null ? '原文预览' : '收起原文'}
        </button>
        <button className="ar-primary" title={clauses[item.ref - 1][0]} onClick={() => onUse(item.ref)}>
          查看项目依据 <ArrowUpRight />
        </button>
      </div>
      <div className="ar-main">
        <div className="ar-limit">
          <b>使用限制</b>
          {item.limit}
        </div>
        <div className="ar-meta">
          <div>
            <small>资料分类</small>
            {groups[item.group]} · 合成示例
          </div>
          <div>
            <small>原文位置</small>
            {location}
          </div>
          <div>
            <small>关联项目依据</small>
            {clauses[item.ref - 1][0]}
          </div>
        </div>
        <div className="ar-section">
          提炼结果 <small>点击原文位置核对摘录</small>
        </div>
        <div className="ar-table">
          <div className="ar-row ar-th">
            <span>核对项</span>
            <span>提炼内容</span>
            <span>原文位置</span>
          </div>
          {item.rows.map(([field, result], i) => (
            <button key={field} className="ar-row" onClick={() => setFocus(i)} aria-pressed={focus === i}>
              <strong>{field}</strong>
              <span>{result}</span>
              <span>
                {location.split(' · ')[0]} <FileSearch />
              </span>
            </button>
          ))}
        </div>
        {focus !== null && (
          <div className="ar-quote" ref={excerpt}>
            <div className="ar-section">
              原文摘录 <small>{location}</small>
              <button aria-label="收起原文摘录" onClick={() => setFocus(null)}>
                <X />
              </button>
            </div>
            <p>
              {start < 0 ? (
                quote
              ) : (
                <>
                  {quote.slice(0, start)}
                  <mark>{fragment}</mark>
                  {quote.slice(start + fragment.length)}
                </>
              )}
            </p>
            <div className="ar-check">
              <span role="status">{statuses[state]} · 仅核对摘录，不更改底账或引用权限</span>
              {state !== 1 && <button onClick={() => check(1)}>撤销核对</button>}
              {state !== 3 && (
                <button className="ar-btn" onClick={() => check(3)}>
                  <Flag />
                  有疑问
                </button>
              )}
              {state !== 2 && (
                <button className="ar-primary" onClick={() => check(2)}>
                  <Check />
                  确认摘录一致
                </button>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
