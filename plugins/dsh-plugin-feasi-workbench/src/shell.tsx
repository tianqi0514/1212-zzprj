import { useEffect, useState, type ReactNode } from 'react'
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
  Ellipsis,
} from 'lucide-react'
import { latest, project, blockers, type Book } from './domain'
import './shell.css'

import { answer, type Chat } from './assistant'
const fullNames = {
  write: '富媒体共编工作台',
  matrix: '项目事实矩阵',
  standards: '技术标准库',
  waves: '三波次与 Diff-Audit',
}
export const modules = { write: '报告共编', matrix: '项目事实', standards: '技术标准', waves: '三波次审校' }
const secondary = { archive: '资料归档', deduct: '方案试算', delivery: '审校交付' }
export const allAreas = { ...modules, ...secondary }
export type Area = keyof typeof allAreas
const parentOf = (a: Area) =>
  a === 'archive' ? 'standards' : a === 'deduct' ? 'matrix' : a === 'delivery' ? 'waves' : a
type Props = {
  book: Book
  area: Area
  switchArea: (a: Area) => void
  back?: { label: string; action: () => void }
  openTrial: (q: string) => void
  history: () => void
  reset: () => void
  children: ReactNode
}

export function Shell({ area, switchArea, book, history, reset, children, back, openTrial }: Props) {
  const embedded = location.hash === '#dsh-embedded' && window.parent !== window
  const [collapsed, collapse] = useState(false),
    [drawer, open] = useState(false)
  const [tool, show] = useState<'app' | 'chat'>('app')
  const [more, menu] = useState(false)
  useEffect(() => {
    function escape(e: KeyboardEvent) {
      if (e.key === 'Escape') {
        menu(false)
        open(false)
      }
    }
    document.addEventListener('keydown', escape)
    return () => document.removeEventListener('keydown', escape)
  }, [])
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
    menu(false)
    if (a !== area) switchArea(a)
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
            <button
              className={tool === 'app' && area !== 'delivery' ? 'ds-on' : ''}
              onClick={() => go(tool === 'chat' ? area : 'write')}
            >
              <PanelsTopLeft />
              推演写作
            </button>
            <button
              className={tool === 'app' && area === 'delivery' ? 'ds-on' : ''}
              onClick={() => go('delivery')}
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
                  title={fullNames[k as keyof typeof modules]}
                  className={'ds-tab' + (parentOf(area) === k ? ' active' : '')}
                  aria-current={parentOf(area) === k ? 'page' : undefined}
                  onClick={() => go(k as Area)}
                >
                  {label}
                </button>
              ))}
              <div className="ds-space" />
              <button className="ds-utility" title="底账版本记录" onClick={history}>
                <History />
                底账 v{latest(book).version}
              </button>
              <button
                className="ds-more"
                title="更多操作"
                aria-label="更多操作"
                aria-expanded={more}
                onClick={() => menu(!more)}
              >
                <Ellipsis />
              </button>
              {more && (
                <>
                  <button className="ds-dismiss" aria-label="关闭菜单" onClick={() => menu(false)} />
                  <div className="ds-options">
                    <button
                      onClick={() => {
                        menu(false)
                        history()
                      }}
                    >
                      <History />
                      版本记录 · v{latest(book).version}
                    </button>
                    <button
                      onClick={() => {
                        menu(false)
                        reset()
                      }}
                    >
                      <RotateCcw />
                      重置示例
                    </button>
                  </div>
                </>
              )}
            </>
          ) : (
            <>
              <b>新会话</b>
              <div className="ds-space" />
              <button onClick={() => go(area)}>
                <X />
                返回推演写作
              </button>
            </>
          )}
        </div>
        <div className="ds-body" style={tool === 'app' ? {} : { display: 'none' }}>
          {(back || area !== parentOf(area)) && (
            <div className="co-back">
              <button onClick={back?.action ?? (() => go(parentOf(area)))}>
                ← 返回{back?.label ?? allAreas[parentOf(area)]}
              </button>
            </div>
          )}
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
                  <button
                    onClick={() => {
                      go(aKey)
                      if (aKey === 'deduct') openTrial(q)
                    }}
                  >
                    打开{allAreas[aKey]}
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
      </div>
    </div>
  )
}
