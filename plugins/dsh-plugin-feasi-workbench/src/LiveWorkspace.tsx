import { isDSHMount } from './runtime.ts'
import { useEffect, useRef, useState } from 'react'
import {
  Archive,
  ArrowLeft,
  MessageSquare,
  FolderOpen,
  History,
  ListChecks,
  Menu,
  PanelLeft,
  PanelsTopLeft,
  Upload,
  X,
} from 'lucide-react'
import {
  api,
  command,
  ApiError,
  type Candidate,
  type Project,
  type Workspace,
  type Draft,
  type Ledger,
} from './api'
import { Projects } from './Projects'
import { LiveCuration } from './LiveCuration'
import { LiveQuota } from './LiveQuota'
import { LiveStandards, type StandardCitation } from './LiveStandards'
import type { Editor } from '@tiptap/core'
import { LiveSources } from './LiveSources'
import { LiveAssistant, LiveTrial } from './LiveAssistant'
import { LiveMatrix } from './LiveMatrix'
import { FactDetail, LiveEditor } from './LiveEditor'
import { useDraft, recover } from './live-draft'
import { modules, allAreas } from './shell'
import { LiveWaves } from './LiveWaves'
import './live.css'

type View = keyof typeof modules | 'archive' | 'history'
type Location = { source_id: string; anchor_id?: string }
const labels = { ...allAreas, history: '版本记录' }
const msg = (e: unknown) => (e instanceof ApiError ? e.message : '暂时无法连接服务，请重试。')
const url = (id: string) => '/v2/projects/' + id + '/'
const target = () => location.hash.match(/^#project-([a-f0-9]{32}|prj-[a-f0-9]{10})$/)?.[1]
export function LiveWorkspace() {
  const [pid, choose] = useState(target)
  const [data, update] = useState<Workspace>()
  const [error, fail] = useState('')
  const [attempt, retry] = useState(0)
  const current = useRef(pid),
    person = useRef('')
  function open(p?: Project, user = '') {
    const id = p?.id
    current.current = id
    person.current = user
    history.replaceState(null, '', id ? '#project-' + id : location.pathname)
    update(undefined)
    choose(id)
    fail('')
  }
  async function refresh() {
    const fresh = await api<Workspace>(url(pid!) + 'workspace')
    if (pid !== current.current || (person.current && fresh.user !== person.current))
      throw new ApiError(401, '账号已更换，请重新进入项目')
    person.current = fresh.user
    update((old) => (!old || old.project.revision <= fresh.project.revision ? fresh : old))
    return fresh
  }
  useEffect(() => {
    let active = true
    if (pid)
      refresh().catch((e) => {
        if (active) fail(msg(e))
      })
    return () => {
      active = false
    }
  }, [pid, attempt])
  if (!pid) return <Projects open={open} />
  if (!data)
    return (
      <div className="pj-center">
        {error ? (
          <div role="alert">
            {error}
            <button
              onClick={() => {
                fail('')
                retry((x) => x + 1)
              }}
            >
              重试
            </button>
            <button onClick={() => open()}>返回项目列表</button>
          </div>
        ) : (
          <p>正在打开项目…</p>
        )}
      </div>
    )
  return <Desk data={data} key={pid + data.user} refresh={refresh} leave={() => open()} />
}
function Desk({
  data,
  refresh,
  leave,
}: {
  data: Workspace
  refresh: () => Promise<Workspace>
  leave: () => void
}) {
  const { project, pack, draft } = data
  const [view, show] = useState<View>('write')
  const [previous, back] = useState<View>('write')
  const [sid, section] = useState(
    () =>
      recover(data)?.sid ??
      data.cursor.section ??
      pack.sections.find((s) => s.fields.length && s.wave === 1)?.id ??
      pack.sections[0].id,
  )
  const [drawer, toggle] = useState(false),
    [collapsed, fold] = useState(false),
    [outline, list] = useState(false)
  const [archiveType, setArchiveType] = useState<{ kind: 'standard' | 'report' }>()
  const [evidence, locate] = useState<Location>()
  const [focus, pick] = useState<Candidate>(),
    [focusField, focusOn] = useState<string>()
  const [field, inspect] = useState<string>()
  const [chat, assistant] = useState(false)
  const [trial, propose] = useState<Parameters<typeof LiveTrial>[0]['initial']>()
  const [targetBlock, focusBlock] = useState<{ block: string; start?: number; end?: number; seq: number }>()
  const editorRef = useRef<Editor | null>(null)
  const [citation, cite] = useState<StandardCitation>()
  const save = useDraft(data, refresh)
  const active = draft?.sections.find((s) => s.id === sid) ?? draft?.sections[0]
  const [generation, bump] = useState(0)
  const sync = async () => {
    const next = await refresh()
    if (next.draft?.sha256 !== draft?.sha256 && !save.pending) bump((n) => n + 1)
    return next
  }
  const getProject = async () => (await sync()).project
  const changed = Object.values(data.facts).filter((f) => f.state === 'conflict').length
  const gaps = Object.entries(data.facts).filter(([, f]) => f.value == null)
  const jump = async (next: View, target?: string) => {
    if (view === 'write' && !(await save.flush())) return
    if (next !== view) back(view)
    if (target && target !== sid) {
      section(target)
      inspect(undefined)
      void api(url(project.id) + 'cursor', { section: target }).catch(() => {})
    }
    toggle(false)
    list(false)
    show(next)
  }
  function toBlock(sid: string, block?: string, span?: { start?: number; end?: number }) {
    focusBlock(block ? { ...span, block, seq: Date.now() } : undefined)
    assistant(false)
    inspect(undefined)
    void jump('write', sid)
  }
  function source(source_id: string, anchor_id?: string) {
    locate({ source_id, anchor_id })
    void jump('archive')
  }
  function facts(key?: string, candidate?: Candidate) {
    focusOn(key)
    pick(candidate)
    void jump('matrix')
  }
  function rail() {
    if (window.matchMedia('(max-width:1060px)').matches) {
      fold(false)
      toggle(true)
    } else fold(!collapsed)
  }
  useEffect(() => {
    const esc = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        toggle(false)
        list(false)
        inspect(undefined)
        assistant(false)
      }
    }
    window.addEventListener('keydown', esc)
    return () => window.removeEventListener('keydown', esc)
  }, [])
  const toProjectList = async () => {
    if (await save.flush()) leave()
  }
  const current = view === 'archive' ? 'standards' : view === 'history' ? 'write' : view
  const top = (name: string) => (
    <div className="lw-top lw-line">
      <button onClick={() => void jump(previous)}>
        <ArrowLeft />
        {labels[previous]}
      </button>
      <b>{name}</b>
    </div>
  )
  return (
    <div className={'ds-host lw-host' + (collapsed ? ' folded' : '')}>
      {drawer && <button className="ds-shade" aria-label="关闭导航" onClick={() => toggle(false)} />}
      <div className={'ds-rail' + (drawer ? ' ds-open' : '')}>
        <div className="ds-brand">
          <span>推演写作</span>
          <b>2.0</b>
          <button
            title="折叠导航"
            onClick={() => {
              fold(true)
              toggle(false)
            }}
          >
            <PanelLeft />
          </button>
        </div>
        <button className="ds-start" onClick={() => void toProjectList()}>
          <FolderOpen />
          切换项目
        </button>
        <div className="ds-section lw-project">当前项目</div>
        <button className={view === 'write' ? 'ds-on' : ''} onClick={() => void jump('write')}>
          <PanelsTopLeft />
          报告共编
        </button>
        <button className={view === 'archive' ? 'ds-on' : ''} onClick={() => void jump('archive')}>
          <Archive />
          资料归档<span>{data.sources.length}</span>
        </button>
        <button className={view === 'waves' ? 'ds-on' : ''} onClick={() => void jump('waves')}>
          <ListChecks />
          项目待办<span>{gaps.length}</span>
        </button>
        <button className={view === 'history' ? 'ds-on' : ''} onClick={() => void jump('history')}>
          <History />
          版本记录
        </button>
        <div className="ds-space" />
        <div className="ds-local">
          <span>{data.user[0]}</span>
          <div>
            {data.user}
            <small>{isDSHMount() ? '服务器项目库' : '本地项目库'}</small>
          </div>
        </div>
      </div>
      <div className="ds-frame">
        <div className="ds-tabs" role="navigation" aria-label="推演写作模块">
          <button title="项目导航" className="ds-menu" onClick={rail}>
            <Menu />
          </button>
          {Object.entries(modules).map(([k, label]) => (
            <button
              key={k}
              className={'ds-tab' + (current === k ? ' active' : '')}
              aria-current={current === k ? 'page' : undefined}
              onClick={() => void jump(k as View)}
            >
              {label}
            </button>
          ))}
          <div className="ds-space" />
          <button className="ds-utility" onClick={() => void jump('archive')}>
            <Archive />
            资料归档
          </button>
          <button className="ds-utility" title="底账版本记录" onClick={() => void jump('history')}>
            <History />
            版本记录
          </button>
        </div>
        <div className="lw-bar lw-line">
          <span title={project.name}>{project.name}</span>
          {view !== 'matrix' &&
            (data.ledger ? (
              <button onClick={() => facts()}>
                底账 v{data.ledger.version} ·{' '}
                {!data.current ? '待更新' : data.confirmed ? '已确认' : '待确认'}
              </button>
            ) : (
              <small>{pack.title}</small>
            ))}
          {view === 'write' && active && (
            <button
              aria-label="写作助手"
              className="lw-ask"
              aria-pressed={chat}
              onClick={() => {
                inspect(undefined)
                assistant(!chat)
              }}
            >
              <MessageSquare />
              <span>写作助手</span>
            </button>
          )}
          <button className="lw-archive" onClick={() => void jump('archive')}>
            <Archive />
            材料
          </button>
        </div>
        <div className="ds-body" hidden={view !== 'write'}>
          {!active ? (
            <div className="lw-empty">
              <div>
                <h3>{data.sources.length ? '核对项目取值' : '从项目资料开始'}</h3>
                {data.sources.length ? (
                  <p>
                    {changed
                      ? changed + ' 项取值有分歧，请选择依据。'
                      : '已有 ' + data.sources.length + ' 份材料，核对取值后即可开始编写。'}
                  </p>
                ) : (
                  <p>可上传任务书、规划条件或设计资料。</p>
                )}
                <div className="lw-line">
                  {!data.sources.length && (
                    <button className="primary" onClick={() => void jump('archive')}>
                      <Upload />
                      上传材料
                    </button>
                  )}
                  <button className={data.sources.length ? 'primary' : 'secondary'} onClick={() => facts()}>
                    {data.sources.length ? '核对项目事实' : '直接录入'}
                  </button>
                </div>
              </div>
            </div>
          ) : (
            <div className="lw-layout">
              {outline && <button className="lw-overlay" aria-label="收起目录" onClick={() => list(false)} />}
              <div className={'lw-outline' + (outline ? ' open' : '')}>
                <strong>目录</strong>
                {draft!.sections.map((s) => (
                  <button
                    key={s.id}
                    aria-current={active.id === s.id ? 'true' : undefined}
                    onClick={() => void jump('write', s.id)}
                  >
                    {s.title}
                    {s.status === 'stale' && <small>待核</small>}
                  </button>
                ))}
              </div>
              <LiveEditor
                key={active.id + '/' + data.ledger?.version + '/' + save.reset + '/' + generation}
                data={data}
                section={active}
                save={save}
                editorRef={editorRef}
                citation={citation}
                clearCitation={() => cite(undefined)}
                upload={() => {
                  setArchiveType(undefined)
                  void jump('archive')
                }}
                active={view === 'write'}
                onSource={source}
                inspect={(k) => {
                  assistant(false)
                  inspect(k)
                }}
                {...{ onReference: toBlock, target: targetBlock }}
                showNav={() => list(true)}
                onMatrix={facts}
              />
              {(field || chat) && (
                <button
                  aria-label="关闭取值面板"
                  className="lw-overlay lw-screen"
                  onClick={() => {
                    inspect(undefined)
                    assistant(false)
                  }}
                />
              )}
              <div className="lw-chat-holder" hidden={!chat}>
                <LiveAssistant
                  editorRef={editorRef}
                  data={data}
                  onMatrix={facts}
                  onSource={source}
                  close={() => assistant(false)}
                  trial={propose}
                />
              </div>
              {trial && (
                <LiveTrial
                  data={data}
                  initial={trial}
                  refresh={refresh}
                  close={() => propose(undefined)}
                  onMatrix={facts}
                />
              )}
              {chat ? null : field ? (
                <FactDetail
                  field={field}
                  {...{
                    onTrial: async (key: string) => {
                      if (await save.flush()) propose({ field: key })
                    },
                  }}
                  onSource={source}
                  data={data}
                  inspect={inspect}
                  onMatrix={facts}
                  close={() => inspect(undefined)}
                />
              ) : (
                <div className="lw-side">
                  {data.audit &&
                    data.audit.issues.some((i) => i.code === 'MANUAL_VALUE' && i.section === active.id) && (
                      <button className="lw-link" onClick={() => void jump('waves')}>
                        核对手写取值
                      </button>
                    )}
                  <div className="lw-line">
                    <strong>待补资料</strong>
                    <small>{gaps.length} 项</small>
                  </div>
                  {gaps.map(([k, f]) => (
                    <button key={k} onClick={() => facts(k)}>
                      {pack.fields[k].label}
                      <span>{f.state === 'conflict' ? '待裁定' : '补充'}</span>
                    </button>
                  ))}
                  {!gaps.length && <p>当前项目取值已齐。</p>}
                  <button className="lw-link" onClick={() => void jump('archive')}>
                    <Archive />
                    查阅项目材料
                  </button>
                </div>
              )}
            </div>
          )}
        </div>
        <div className="ds-body" hidden={view !== 'matrix'}>
          <LiveMatrix
            data={data}
            focus={focus}
            focusField={focusField}
            refresh={getProject}
            onSource={source}
            onWrite={() => void jump('write')}
          />
        </div>
        <div className="ds-body" hidden={view !== 'archive'}>
          {top('资料归档')}
          <LiveSources
            pack={data.pack}
            project={project}
            sources={data.sources}
            candidates={data.candidates}
            initial={evidence}
            uploadType={archiveType}
            refresh={getProject}
            onFact={(c) => facts(c.field, c)}
          />
        </div>
        <div className="ds-body" hidden={view !== 'standards'}>
          <LiveCuration data={data} refresh={getProject} onSource={source} />
          <LiveQuota data={data} refresh={getProject} onSource={source} />
          <LiveStandards
            data={data}
            onCite={(hit) => {
              cite(hit)
              inspect(undefined)
              assistant(false)
              void jump('write')
            }}
            refresh={getProject}
            onSource={source}
            upload={(kind) => {
              setArchiveType({ kind })
              void jump('archive')
            }}
          />
        </div>
        <div className="ds-body" hidden={view !== 'waves'}>
          <LiveWaves
            data={data}
            refresh={sync}
            onMatrix={facts}
            onSource={source}
            jump={toBlock}
            active={view === 'waves'}
          />
        </div>
        {view === 'history' && (
          <>
            {top('版本记录')}
            <Versions data={data} refresh={sync} jump={toBlock} />
          </>
        )}
      </div>
    </div>
  )
}
type Versions = {
  events: { work_revision: number; actor: string; operation: string; issued_at: string }[]
  drafts: { version: number; ledger_version: number }[]
  versions: { version: number; note: string }[]
}
function Versions({
  data,
  refresh,
  jump,
}: {
  data: Workspace
  refresh: () => Promise<Workspace>
  jump: (sid: string, block?: string) => void
}) {
  const [reason, explain] = useState(''),
    [busy, wait] = useState(false),
    [notice, notify] = useState('')
  const writer = ['owner', 'editor'].includes(data.project.role)
  async function restore() {
    if (!old || !data.draft || !reason.trim() || busy) return
    if (
      !window.confirm(
        '按稿件 v' + old.version + ' 恢复全书正文？将保留当前底账和全部历史，生成待复核的新版本。',
      )
    )
      return
    wait(true)
    fail('')
    try {
      const result = await api<{ version: number }>(base + 'drafts/' + old.version + '/restore', {
        ...command(data.project),
        draft_sha256: data.draft.sha256,
        restore_sha256: old.sha256,
        confirmed: true,
        reason,
      })
      await refresh()
      loadAll()
      snapshot(undefined)
      explain('')
      notify('已生成稿件 v' + result.version + '，请重新审校。')
    } catch (e) {
      fail(msg(e))
    } finally {
      wait(false)
    }
  }
  const [rows, load] = useState<Versions>(),
    [error, fail] = useState(''),
    [old, snapshot] = useState<Draft>(),
    [past, ledger] = useState<Ledger>()
  const base = url(data.project.id)
  const seq = useRef(0)
  async function compare(type: 'ledgers' | 'drafts', v: number) {
    const n = ++seq.current
    try {
      const result = await api<Draft | Ledger>(base + type + '/' + v)
      if (n !== seq.current) return
      snapshot('sections' in result ? result : undefined)
      ledger('facts' in result ? result : undefined)
      fail('')
    } catch (e) {
      fail(msg(e))
    }
  }
  function loadAll() {
    fail('')
    api<Versions>(base + 'history')
      .then(load)
      .catch((e) => fail(msg(e)))
  }
  useEffect(loadAll, [base])
  return (
    <div className="lw-list">
      {error && (
        <p role="alert">
          {error}
          <button onClick={loadAll}>重试</button>
        </p>
      )}
      {notice && <p role="status">{notice}</p>}
      {(old || past) && (
        <div>
          <div className="lw-line">
            <h3>{old ? '稿件 v' + old.version : '底账 v' + past?.version} 与当前版本</h3>
            <button
              aria-label="关闭对照"
              onClick={() => {
                snapshot(undefined)
                ledger(undefined)
              }}
            >
              <X />
            </button>
          </div>
          {writer && old && data.draft && old.version < data.draft.version && (
            <div className="lw-line lw-form">
              <input
                placeholder="填写恢复原因"
                aria-label="恢复原因"
                value={reason}
                maxLength={800}
                onChange={(e) => explain(e.target.value)}
              />
              <button className="secondary" disabled={busy || !reason.trim()} onClick={() => void restore()}>
                恢复为新稿
              </button>
            </div>
          )}
          {old
            ? old.sections.map((s) => {
                const now = data.draft?.sections.find((t) => s.id === t.id)
                const before = s.blocks.map((b) => b.rendered).join('\n'),
                  after = now?.blocks.map((b) => b.rendered).join('\n')
                return before !== after ? (
                  <div key={s.id}>
                    <h4>{s.title}</h4>
                    <div className="lw-pair">
                      <p>{before}</p>
                      <p>{after}</p>
                    </div>
                  </div>
                ) : null
              })
            : Object.entries(past!.calculation.values).map(([k, v]) => {
                const spec = past!.pack.fields[k] ?? past!.pack.metrics[k]
                const now = data.ledger?.calculation.values[k]
                return (
                  <p key={k}>
                    {spec.label}　{v ?? '待补'} → {now ?? '待补'} {spec.unit}
                  </p>
                )
              })}
        </div>
      )}
      {rows && (
        <>
          {data.decisions.length > 0 && (
            <>
              <h4>人工意见处理</h4>
              {data.decisions.map((d) => (
                <div className="lw-line" key={d.id}>
                  <button onClick={() => jump(d.section, d.block)}>
                    {d.actor} ·{' '}
                    {{ keep: '保留', reject: '拒绝', defer: '稍后处理', bind: '已绑定' }[d.action]}　{d.note}
                  </button>
                  <button onClick={() => void compare('drafts', d.before)}>对照处理前稿件 v{d.before}</button>
                </div>
              ))}
            </>
          )}
          <h4>底账</h4>
          {rows.versions.length === 0 && <p>暂无底账</p>}
          {rows.versions.map((v) => (
            <button className="lw-row" key={v.version} onClick={() => void compare('ledgers', v.version)}>
              v{v.version}　{v.note}
              <span>对照</span>
            </button>
          ))}
          <h4>稿件</h4>
          {rows.drafts.map((v) => (
            <button key={v.version} className="lw-row" onClick={() => void compare('drafts', v.version)}>
              稿件 v{v.version} · 底账 v{v.ledger_version}
              <span>对照</span>
            </button>
          ))}
        </>
      )}
    </div>
  )
}
