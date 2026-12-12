import { useState, type ReactNode } from 'react'
import {
  PanelLeft,
  Plus,
  PanelsTopLeft,
  ListChecks,
  MessageSquare,
  X,
  ArrowUp,
  ArrowRight,
  History,
  RotateCcw,
  Menu,
  ChevronRight,
} from 'lucide-react'
import { calc, latest, project, blockers, pending, chapterNames, digits, type Book } from './domain'
import './shell.css'

const modules = { archive: '资产归档', deduct: '立项推演', write: '报告写作', delivery: '审校交付' }
export type Area = keyof typeof modules
type Chat = { asks: { q: string; a: string; area: Area; version: number }[] }
type Props = {
  book: Book
  area: Area
  switchArea: (a: Area) => void
  history: () => void
  reset: () => void
  children: ReactNode
}

function answer(q: string, b: Book): Chat['asks'][number] {
  const { version, facts } = latest(b),
    now = calc(facts)
  let a = '',
    area: Area = 'deduct'
  if (/资料|来源|依据|任务书/.test(q)) {
    area = 'archive'
    a =
      '项目资料有任务书、规划条件、测算说明与规模比选意见。原任务书采用 36 班，48 班来自比选意见。实际采用的数值请按底账及后续决策核对。'
  } else if (/审|核对|锁|交付|缺|导出/.test(q)) {
    area = 'delivery'
    a = '审阅前还有 ' + blockers(b).length + ' 项提醒。' + blockers(b).join('。') + '。'
  } else if (/写作|报告|正文|章节/.test(q)) {
    area = 'write'
    a =
      '可以从第三章“需求分析与产出方案”开始核对，当前底账是 ' +
      now.classes +
      ' 班、' +
      digits(now.seats) +
      ' 个学位。点击行内数字可查看依据。'
  } else if (/班|学位|试算|投资|建安|单价|面积/.test(q)) {
    const n = Number(q.match(/(\d+)\s*班/)?.[1] ?? facts.classes)
    if (n < 1 || n > 150) a = '合成案例支持试算 1 至 150 班。'
    else {
      const v = calc({ ...facts, classes: n })
      a =
        '按 ' +
        n +
        ' 班、每班 ' +
        v.size +
        ' 人测算，共 ' +
        digits(v.seats) +
        ' 个学位，生均地上面积 ' +
        digits(v.per) +
        ' ㎡。按底账面积和假设单价，地上建安费为 ' +
        digits(v.cost) +
        ' 万元。试算不改变底账。'
    }
  } else a = '当前为离线演示。可以问我“48 班有多少学位”“有哪些资料”或“交付前还缺什么”。'
  return { q, a, area, version }
}

export function Shell({ area, switchArea, book, history, reset, children }: Props) {
  const embedded = location.hash === '#dsh-embedded' && window.parent !== window
  const [collapsed, collapse] = useState(false),
    [drawer, open] = useState(false)
  const [tool, show] = useState<'app' | 'chat' | 'tasks'>('app')
  const [sessions, setSessions] = useState<Chat[]>([{ asks: [] }]),
    [session, setSession] = useState(0)
  const [input, change] = useState('')
  const list = sessions[session].asks
  const prompts = ['48 班有多少学位？', '有哪些资料？', '交付前还缺什么？']
  function send(q: string) {
    if (!q.trim()) return
    const next = sessions.slice()
    next[session] = { asks: [...list, answer(q.trim(), book)] }
    setSessions(next)
    change('')
    requestAnimationFrame(() => {
      const e = document.querySelector('.ds-thread')
      if (e) e.scrollTop = e.scrollHeight
    })
  }
  function go(a: Area) {
    switchArea(a)
    show('app')
    open(false)
  }
  function chat(n?: number) {
    if (n === undefined && sessions[0].asks.length) setSessions([{ asks: [] }, ...sessions])
    setSession(n ?? 0)
    show('chat')
    change('')
    open(false)
  }
  const tasks = blockers(book)
  const locked = book.chapters.flatMap((_, i) => (pending(book, i).length ? [chapterNames[i]] : []))
  return (
    <div className={'ds-host' + (embedded ? ' embedded' : '') + (collapsed ? ' folded' : '')}>
      {!embedded && (
        <>
          {drawer && <button className="ds-shade" aria-label="关闭导航" onClick={() => open(false)} />}
          <div className={'ds-rail' + (drawer ? ' ds-open' : '')} aria-label="DeepSeek Harness">
            <div className="ds-brand">
              <span>deepseek</span>
              <b>HARNESS</b>
              <button
                title="折叠导航"
                onClick={() => {
                  collapse(true)
                  open(false)
                }}
              >
                <PanelLeft />
              </button>
            </div>
            <button className="ds-start" onClick={() => chat()}>
              <Plus />
              新会话
            </button>
            <div className="ds-section">插件</div>
            <button className={tool === 'app' ? 'ds-on' : ''} onClick={() => go(area)}>
              <PanelsTopLeft />
              推演写作
            </button>
            <button
              className={tool === 'tasks' ? 'ds-on' : ''}
              onClick={() => {
                show('tasks')
                open(false)
              }}
            >
              <ListChecks />
              项目待办<span>{tasks.length}</span>
            </button>
            {sessions.some((s) => s.asks.length > 0) && (
              <>
                <div className="ds-section">最近会话</div>
                {sessions.map((s, n) =>
                  s.asks.length ? (
                    <button
                      key={n}
                      className={tool === 'chat' && session === n ? 'ds-on' : ''}
                      onClick={() => chat(n)}
                    >
                      <MessageSquare />
                      <div>{s.asks[0].q}</div>
                    </button>
                  ) : null,
                )}
              </>
            )}
            <div className="ds-space" />
            <div className="ds-local">
              <span>DE</span>
              <div>
                演示空间<small>本地 · 合成项目</small>
              </div>
            </div>
          </div>
        </>
      )}
      <div className="ds-frame">
        <div className="ds-tabs" role="navigation" aria-label="推演写作模块">
          {!embedded && (
            <button
              aria-label="展开导航"
              className="ds-menu"
              onClick={() => {
                open(window.innerWidth <= 1060)
                collapse(false)
              }}
            >
              <Menu />
            </button>
          )}
          {tool === 'app' ? (
            <>
              {Object.entries(modules).map(([k, label]) => (
                <button
                  key={k}
                  className={'ds-tab' + (area === k ? ' active' : '')}
                  aria-current={area === k ? 'page' : undefined}
                  onClick={() => go(k as Area)}
                >
                  {label}
                  {k === 'delivery' && <span>{tasks.length}</span>}
                </button>
              ))}
              <div className="ds-space" />
              <button className="ds-utility" title="底账版本记录" onClick={history}>
                <History />
                底账 v{latest(book).version}
              </button>
              <button className="ds-utility" onClick={reset} title="重置示例">
                <RotateCcw />
                <span>重置示例</span>
              </button>
            </>
          ) : (
            <>
              <b>{tool === 'tasks' ? '项目待办' : '新会话'}</b>
              <div className="ds-space" />
              <button onClick={() => go(area)}>
                <X />
                返回推演写作
              </button>
            </>
          )}
        </div>
        <div className="ds-body" style={tool === 'app' ? {} : { display: 'none' }}>
          {children}
        </div>
        {tool === 'chat' && (
          <div className="ds-chat">
            <div className="ds-thread">
              <small>{project} · 本地规则演示，未接入模型</small>
              {!list.length && <h2>想核对项目的哪一项？</h2>}
              {list.map(({ q, a, version, area: aKey }, n) => (
                <div key={n}>
                  <p>{q}</p>
                  <small>底账 v{version}</small>
                  <div>{a}</div>
                  <button onClick={() => go(aKey)}>
                    打开{modules[aKey]}
                    <ArrowRight />
                  </button>
                </div>
              ))}
            </div>
            <div className="ds-prompts">
              {prompts.map((q) => (
                <button key={q} onClick={() => send(q)}>
                  {q}
                </button>
              ))}
            </div>
            <form
              onSubmit={(e) => {
                e.preventDefault()
                send(input)
              }}
            >
              <input
                aria-label="会话问题"
                value={input}
                placeholder="询问当前底账、资料或待办"
                onChange={(e) => change(e.target.value)}
              />
              <button disabled={!input.trim()} aria-label="发送">
                <ArrowUp />
              </button>
            </form>
          </div>
        )}
        {tool === 'tasks' && (
          <div className="ds-tasks">
            <h2>{project}</h2>
            <p>
              底账 v{latest(book).version} ·{' '}
              {locked.length ? '待合入章节　' + locked.join('、') : '无待合入的锁定章节'}
            </p>
            {tasks.map((t) => (
              <button key={t} onClick={() => go('delivery')}>
                {t}
                <ChevronRight />
              </button>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
