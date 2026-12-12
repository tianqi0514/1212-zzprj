import { useState } from 'react'
import {
  ArrowRight,
  ChevronRight,
  Search,
  FileText,
  Plus,
  Check,
  X,
  History,
  PanelLeft,
  LockKeyhole,
} from 'lucide-react'
import {
  type Book,
  type Key,
  type Metric,
  inputs,
  info,
  limits,
  calc,
  fmt,
  digits,
  latest,
  affected,
  differences,
  clauses,
  project,
  chapterNames,
  valueBasis,
  fieldOrigin,
  blockers,
} from './domain'
import './deduct.css'

type Props = {
  inbound: number
  book: Book
  field: Key
  amount: string
  trial: (k: Key, n?: string) => void
  changeAmount: (n: string) => void
  valid: boolean
  publish: () => void
  history: () => void
  write: (n?: number) => void
  delivery: () => void
  archive: () => void
}
const groups = ['第 3 章　需求与规模', '第 5 章　方案参数', '第 7 章　投资测算', '关联章节']
const subjects: { section: string; rows: Metric[] }[][] = [
  [
    { section: '3.1　办学规模', rows: ['classes', 'size', 'seats'] },
    { section: '3.2　用地与建筑指标', rows: ['land', 'area', 'per'] },
  ],
  [
    { section: '5.2.2　总平面', rows: ['land', 'area'] },
    { section: '5.2.3　建筑设计', rows: ['classes', 'seats', 'per'] },
  ],
  [{ section: '7.1　地上工程费用', rows: ['area', 'price', 'cost'] }],
]
const related: Record<Key, number> = { classes: 1, size: 1, area: 2, land: 2, price: 3 }
const notes = [
  '生均地上面积按地上建筑面积与学位数计算。用地面积单独核对。',
  '核对平面布置与教学用房所在层。仅凭总层数无法判断是否符合要求。',
  '仅计算地上建安费。地下工程和其他费用另行核实。',
]
export function Deduct({
  inbound,
  book,
  field,
  amount,
  trial,
  changeAmount,
  valid,
  publish,
  history,
  write,
  delivery,
  archive,
}: Props) {
  const [step, show] = useState(inbound ? 1 : 2),
    [group, choose] = useState(0),
    [search, query] = useState(''),
    [ref, read] = useState(inbound || 1),
    [side, expand] = useState(false)
  const { facts, version } = latest(book),
    draft = { ...facts, [field]: valid ? Number(amount) : facts[field] }
  const old = calc(facts),
    next = calc(draft),
    diff = differences(facts, draft),
    impacted = affected(book, draft)
  const q = search.trim().toLowerCase()
  const matches = (s: string) => s.toLowerCase().includes(q)
  const visible = clauses.map(([a, b, c], n) => (matches(a + b + c) ? n : -1)).filter((n) => n >= 0)
  function view(r: number) {
    read(r)
    show(1)
    expand(false)
  }
  function change(k: Key, n?: string) {
    trial(k, n)
    choose(k === 'price' ? 2 : k === 'area' || k === 'land' ? 1 : 0)
    show(2)
    expand(false)
  }
  function detail(k: Metric) {
    if (k === 'seats') return next.classes + ' × ' + next.size
    if (k === 'per') return digits(next.area) + ' ÷ ' + digits(next.seats)
    if (k === 'cost') return digits(next.area) + ' × ' + digits(next.price) + ' ÷ 10,000'
    return field === k && diff.length ? '本次试算输入' : valueBasis(book, version, k)
  }
  const active = clauses[ref - 1]
  return (
    <div className="de-shell">
      {side && <button className="de-scrim" aria-label="关闭项目栏" onClick={() => expand(false)} />}
      <div className={'de-side' + (side ? ' de-visible' : '')}>
        <div className="de-search">
          <Search />
          <input
            value={search}
            placeholder="搜索项目、材料"
            aria-label="搜索项目、材料"
            onChange={(e) => query(e.target.value)}
          />
          {q && (
            <button onClick={() => query('')}>
              <X />
            </button>
          )}
        </div>
        <div className="de-cap">
          我的项目<span>1</span>
        </div>
        {matches(project + '北京教育设施') && (
          <button
            className="de-project"
            onClick={() => {
              show(2)
              expand(false)
            }}
          >
            <b>{project}</b>
            <div>
              北京市 · 中学 <i>{blockers(book).length} 项待核</i>
            </div>
          </button>
        )}
        <div className="de-cap">
          项目材料<span>{visible.length}</span>
        </div>
        {visible.map((n) => (
          <button
            key={n}
            onClick={() => view(n + 1)}
            className={'de-doc' + (step === 1 && ref === n + 1 ? ' active' : '')}
          >
            <FileText />
            {clauses[n][0]}
            <ChevronRight />
          </button>
        ))}
        {!visible.length && <p>没有匹配的材料</p>}
        <div className="de-cap">
          方案记录<span>{book.entries.length}</span>
        </div>
        {book.entries
          .slice()
          .reverse()
          .map((v) => (
            <button className="de-log" key={v.version} onClick={history}>
              <History />v{v.version}　{v.facts.classes} 班 · {digits(calc(v.facts).seats)} 学位
            </button>
          ))}
        <div className="ds-space" />
        <button className="de-jump" onClick={archive}>
          查看资产归档
          <ArrowRight />
        </button>
      </div>
      <div className="de-panel">
        <div className="de-head">
          <button className="de-mobile" aria-label="项目与材料" onClick={() => expand(true)}>
            <PanelLeft />
          </button>
          <div>
            <h1>{project}</h1>
            <div className="de-tags">
              <i>合成示例</i>
              <span>北京市 · 教育设施 · 新建</span>
              <span>底账 v{version}</span>
            </div>
          </div>
          <button className="primary" onClick={() => write()}>
            进入报告写作
            <ArrowRight />
          </button>
        </div>
        <div className="de-steps">
          {['项目条件', '依据材料', '推演与核对'].map((s, n) => (
            <button key={n} className={step === n ? 'active' : ''} onClick={() => show(n)}>
              <span>{n + 1}</span>
              {s}
            </button>
          ))}
        </div>
        <div className="de-scroll" key={step}>
          {step === 0 ? (
            <>
              <div className="de-bar">
                <h3>当前底账 · 项目条件</h3>
                <button className="secondary" onClick={history}>
                  版本记录
                </button>
              </div>
              <div className="de-sheet">
                <table>
                  <thead>
                    <tr>
                      <th>项目条件</th>
                      <th>当前取值</th>
                      <th>取值依据</th>
                      <th>操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {inputs.map((k) => (
                      <tr key={k}>
                        <td>{info[k][0]}</td>
                        <td>
                          <strong>{fmt(old[k], k)}</strong>
                        </td>
                        <td>
                          <button
                            onClick={() =>
                              fieldOrigin(book, version, k).version > 1 ? history() : view(related[k])
                            }
                          >
                            {valueBasis(book, version, k)}
                          </button>
                        </td>
                        <td>
                          <button onClick={() => change(k)}>
                            调整试算
                            <ChevronRight />
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p>调整后先看试算结果，确认并发布后才会改变项目底账。建安单价仍为示例假设。</p>
            </>
          ) : step === 1 ? (
            <>
              <div className="de-groups">
                {clauses.map(([t], n) => (
                  <button className={ref === n + 1 ? 'active' : ''} key={n} onClick={() => view(n + 1)}>
                    {t}
                  </button>
                ))}
              </div>
              <div className="de-bar">
                <h3>
                  {active[0]}　·　{active[1]}
                </h3>
                <button className="secondary" onClick={archive}>
                  资产归档
                  <ArrowRight />
                </button>
              </div>
              <blockquote>{active[2]}</blockquote>
              <h4>对应条件与试算</h4>
              {inputs
                .filter((k) => (ref === 4 ? k === 'classes' : related[k] === ref))
                .map((k) => (
                  <div className="de-source" key={k}>
                    <b>{info[k][0]}</b>
                    <span>
                      底账 v{version}　{fmt(old[k], k)}
                    </span>
                    <button className="secondary" onClick={() => change(k, ref === 4 ? '48' : undefined)}>
                      {ref === 4 ? '按 48 班试算' : '调整试算'}
                      <ArrowRight />
                    </button>
                  </div>
                ))}
              <p>原始材料与已采纳决定分别保留。变更后的取值以最新底账为准。</p>
            </>
          ) : (
            <>
              <div className="de-input">
                <label>
                  试算条件
                  <select aria-label="试算条件" value={field} onChange={(e) => change(e.target.value as Key)}>
                    {inputs.map((k) => (
                      <option value={k} key={k}>
                        {info[k][0]}
                      </option>
                    ))}
                  </select>
                </label>
                <span>{fmt(facts[field], field)}</span>
                <ArrowRight />
                <label className="de-num">
                  <input
                    type="number"
                    min={limits[field][0]}
                    max={limits[field][1]}
                    aria-label="试算值"
                    value={amount}
                    onChange={(e) => changeAmount(e.target.value)}
                  />
                  {info[field][1]}
                </label>
                <button
                  className="de-clear"
                  onClick={() => changeAmount(String(facts[field]))}
                  disabled={!diff.length && valid}
                >
                  还原
                </button>
                <button className="primary" disabled={!valid || !diff.length} onClick={publish}>
                  核对并发布
                </button>
              </div>
              {!valid ? (
                <div className="alert">请输入 {limits[field].join(' 至 ')} 的整数。下表保留底账值。</div>
              ) : diff.length ? (
                <div className="de-info">
                  <b>试算结果</b>
                  <span>
                    <strong>{diff.length}</strong> 项指标变化，涉及 <strong>{impacted.length}</strong>{' '}
                    个章节。
                    {next.cost === old.cost
                      ? '地上建安费保持 ' + digits(old.cost) + ' 万元。'
                      : '地上建安费调整为 ' + digits(next.cost) + ' 万元。'}
                  </span>
                  <button onClick={() => choose(3)}>
                    查看影响
                    <ChevronRight />
                  </button>
                </div>
              ) : (
                <div className="de-info">
                  <b>当前底账</b>
                  <span>已发布 v{version}，调整条件可继续比较方案。</span>
                  <button onClick={() => change('classes', facts.classes === 36 ? '48' : '36')}>
                    <Plus />
                    班数比选
                  </button>
                </div>
              )}
              <div className="de-groups">
                {groups.map((s, n) => (
                  <button className={group === n ? 'active' : ''} key={n} onClick={() => choose(n)}>
                    {s}
                    {n === 3 ? ' ' + impacted.length : ''}
                  </button>
                ))}
              </div>
              {group === 3 ? (
                <>
                  {impacted.map((j) => (
                    <button className="de-row" key={j} onClick={() => write(j)}>
                      <span>第 {j + 1} 章</span>
                      {chapterNames[j]}
                      {book.chapters[j].lockedAt && (
                        <i>
                          <LockKeyhole />
                          已锁定
                        </i>
                      )}
                      <ChevronRight />
                    </button>
                  ))}
                  <p>
                    {impacted.length
                      ? '以上为直接绑定的章节，专业论证仍需人工复核。点击章节查看已发布底账的正文。'
                      : '当前无试算差异。'}
                  </p>
                </>
              ) : (
                <>
                  <div className="de-sheet">
                    <table>
                      <thead>
                        <tr>
                          <th>推演项</th>
                          <th>底账 v{version}</th>
                          <th>试算结果与算式</th>
                          <th>来源</th>
                          <th>变化</th>
                        </tr>
                      </thead>
                      {subjects[group].map(({ section, rows }) => (
                        <tbody key={section}>
                          <tr>
                            <td colSpan={5} className="de-sec">
                              {section}
                            </td>
                          </tr>
                          {rows.map((k) => {
                            const input = inputs.includes(k as Key),
                              d = next[k] - old[k],
                              basis = input ? fieldOrigin(book, version, k as Key).version : 0
                            return (
                              <tr key={k}>
                                <td>{info[k][0]}</td>
                                <td>{fmt(old[k], k)}</td>
                                <td>
                                  <strong>{fmt(next[k], k)}</strong>
                                  <small>{detail(k)}</small>
                                </td>
                                <td>
                                  {input ? (
                                    <button
                                      className={'de-origin' + (k === 'price' ? ' assumed' : '')}
                                      onClick={() =>
                                        k === 'classes' && diff.includes(k) && next.classes === 48
                                          ? view(4)
                                          : basis > 1
                                            ? history()
                                            : view(related[k as Key])
                                      }
                                    >
                                      {k === 'classes' && diff.includes(k) && next.classes === 48
                                        ? '比选意见'
                                        : basis > 1
                                          ? '决策记录'
                                          : k === 'price'
                                            ? '测算假设'
                                            : related[k as Key] === 1
                                              ? '项目任务书'
                                              : '规划条件'}
                                      <ChevronRight />
                                    </button>
                                  ) : (
                                    <span className="de-origin formula">计算推导</span>
                                  )}
                                </td>
                                <td>
                                  {d ? (
                                    <strong className="de-delta">
                                      {d > 0 ? '+' : ''}
                                      {digits(Math.round(d * 100) / 100)}
                                    </strong>
                                  ) : (
                                    <span className="de-ok">
                                      <Check />
                                      不变
                                    </span>
                                  )}
                                </td>
                              </tr>
                            )
                          })}
                        </tbody>
                      ))}
                    </table>
                  </div>
                  <p>
                    {group === 0 && diff.includes('area')
                      ? '地上建筑面积变化后需重新核对空间和费用指标。'
                      : notes[group]}
                  </p>
                </>
              )}
              <div className="de-bar">
                <button className="secondary" onClick={delivery}>
                  审校清单 · {blockers(book).length} 项待核
                </button>
                <button className="secondary" onClick={() => write([2, 4, 6, 2][group])}>
                  查看章节正文
                  <ArrowRight />
                </button>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  )
}
