import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import {
  Archive,
  ArchiveRestore,
  ArrowRight,
  FileText,
  FolderOpen,
  LogOut,
  Plus,
  Search,
  UserRound,
  Users,
  X,
} from 'lucide-react'
import { api, ApiError, type Project, type Session } from './api'
import { isDSHMount, randomUUID } from './runtime'
import './projects.css'

type Choice = {
  id: string
  title: string
  version: number
  outline: string[]
  stage_label?: string
  stage_example?: string
}
const templates = new Map([
  ['default', '默认 A4 · v2'],
  ['a4-classic/1', '经典 A4 · v1（居中章题）'],
  ['a4-compact/1', '紧凑 A4 · v1（小行距）'],
])
const roles = { owner: '负责人', editor: '编写', reviewer: '专业复核', approver: '批准', reader: '只读' }
type Role = Project['role']
type Member = { user: string; role: Role }
type Change = { user: string; role: Role | 'remove' } | { archived: boolean }

function errorText(error: unknown) {
  if (error instanceof ApiError) return error.message
  return '无法连接项目服务，请检查连接后重试。'
}

// Keep the same command ID when the response was lost and the user retries the identical form.
function useCommand() {
  const last = useRef<{ payload: string; id: string } | null>(null)
  return (fields: object) => {
    const payload = JSON.stringify(fields)
    if (last.current?.payload !== payload) last.current = { payload, id: randomUUID() }
    return { ...fields, command_id: last.current.id }
  }
}

function useRequest() {
  const controller = useRef<AbortController | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  useEffect(
    () => () => {
      controller.current?.abort()
      controller.current = null
    },
    [],
  )
  async function run<T>(request: (signal: AbortSignal) => Promise<T>, done: (result: T) => void) {
    if (controller.current) return
    const ctrl = new AbortController()
    controller.current = ctrl
    setBusy(true)
    setError('')
    try {
      const result = await request(ctrl.signal)
      if (!ctrl.signal.aborted) done(result)
    } catch (e) {
      if (!ctrl.signal.aborted) setError(errorText(e))
    } finally {
      if (controller.current === ctrl) {
        controller.current = null
        setBusy(false)
      }
    }
  }
  return { run, busy, error }
}

function Modal({ title, close, children }: { title: string; close: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const dialog = ref.current!
    dialog.showModal()
    return () => dialog.close()
  }, [])
  return (
    <dialog
      ref={ref}
      aria-label={title}
      className="pj-modal"
      onCancel={(event) => {
        event.preventDefault()
        close()
      }}
    >
      <div className="pj-flex pj-heading">
        <h3>{title}</h3>
        <button type="button" onClick={close} aria-label="关闭">
          <X />
        </button>
      </div>
      {children}
    </dialog>
  )
}

const usernameProps = {
  required: true,
  minLength: 2,
  maxLength: 40,
  pattern: '[\\p{L}\\p{N}._\\-]{2,40}',
  title: '2 至 40 个汉字、字母、数字或 . _ -',
}

function SignIn({ setup, onSession }: { setup: boolean; onSession: (s: Session) => void }) {
  const { busy, run, error } = useRequest()
  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const data = new FormData(e.currentTarget)
    const body = { user: String(data.get('user')).trim(), password: String(data.get('password')) }
    run((signal) => api<Session>(setup ? '/v2/setup' : '/v2/login', body, 'POST', signal), onSession)
  }
  return (
    <div className="pj-center">
      <form className="pj-auth pj-form" onSubmit={submit}>
        <h1>{setup ? '创建首个账号' : '登录工作台'}</h1>
        <label>
          用户名
          <input name="user" autoComplete="username" autoCapitalize="none" autoFocus {...usernameProps} />
        </label>
        <label>
          密码
          <input
            type="password"
            name="password"
            required
            minLength={10}
            maxLength={128}
            autoComplete={setup ? 'new-password' : 'current-password'}
            placeholder="10 至 128 个字符"
          />
        </label>
        {error && <p role="alert">{error}</p>}
        <button className="primary" disabled={busy}>
          {busy ? '正在连接…' : setup ? '创建并登录' : '登录'}
          <ArrowRight />
        </button>
      </form>
    </div>
  )
}

function NewProject({
  open,
  cancel,
  choices,
}: {
  choices: Choice[]
  open: (p: Project) => void
  cancel: () => void
}) {
  const { run, busy, error } = useRequest()
  const [pack, choose] = useState(choices[0].id)
  const selected = choices.find((i) => i.id === pack)
  const command = useCommand()
  function create(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const data = new FormData(e.currentTarget)
    const get = (key: string) => String(data.get(key) ?? '').trim()
    const fields = {
      name: get('name'),
      region: get('region'),
      stage: get('stage'),
      pack_id: pack,
      build_type: get('build_type'),
      baseline: get('baseline'),
      template: get('template') || 'default',
    }
    run((signal) => api<Project>('/v2/projects', command(fields), 'POST', signal), open)
  }
  return (
    <Modal
      title="新建项目"
      close={() => {
        if (!busy) cancel()
      }}
    >
      <form className="pj-form" onSubmit={create}>
        <label>
          项目名称
          <input name="name" required pattern=".*\S.*" maxLength={120} autoFocus placeholder="填写项目名称" />
        </label>
        <div className="pj-grid">
          <label>
            项目类型
            <select value={pack} onChange={(e) => choose(e.target.value)}>
              {choices.map(({ id, title }) => (
                <option value={id} key={id}>
                  {title}
                </option>
              ))}
            </select>
          </label>
          <label>
            所在地区
            <input name="region" maxLength={80} placeholder="省、市或区县" />
          </label>
          <label>
            建设性质
            <select name="build_type" defaultValue="">
              <option value="">待确定</option>
              {['新建', '改建', '扩建', '改扩建'].map((v) => (
                <option key={v}>{v}</option>
              ))}
            </select>
          </label>
          {selected?.stage_label && (
            <label key={pack}>
              {selected.stage_label}
              <input name="stage" maxLength={80} placeholder={selected.stage_example} />
            </label>
          )}
          <label>
            研究基准日
            <input type="date" name="baseline" />
          </label>
          <label>
            报告模板
            <select name="template" defaultValue="default">
              {[...templates].map(([id, label]) => (
                <option key={id} value={id}>
                  {label}
                </option>
              ))}
            </select>
          </label>
        </div>
        {selected && (
          <details className="pj-outline" key={pack}>
            <summary>适用大纲 · {selected.outline.length} 节</summary>
            {selected.outline.map((line, i) => (
              <p key={i}>{line}</p>
            ))}
          </details>
        )}
        {error && <p role="alert">{error}</p>}
        <div className="pj-flex pj-end">
          <button type="button" className="secondary" disabled={busy} onClick={cancel}>
            取消
          </button>
          <button className="primary" disabled={busy}>
            {busy ? '正在创建…' : '创建并打开'}
          </button>
        </div>
      </form>
    </Modal>
  )
}

type MemberProps = { project: Project; onUpdate: () => void }
export function Members({ project, onUpdate }: MemberProps) {
  if (project.role !== 'owner') return <p>请联系项目负责人管理成员。</p>
  return <MemberPanel key={project.id + '@' + project.revision} project={project} onUpdate={onUpdate} />
}

function MemberPanel({ project, onUpdate }: MemberProps) {
  const base = '/v2/projects/' + encodeURIComponent(project.id)
  const [members, list] = useState<Member[] | null>(null)
  const [pending, confirm] = useState<Change | null>(null)
  const [conflict, refresh] = useState(false)
  const [user, selectUser] = useState('')
  const [role, selectRole] = useState<Role>('reader')
  const [notice, message] = useState('')
  const command = useCommand()
  const { run, busy, error } = useRequest()
  function load() {
    run(
      (signal) => api<{ members: Member[] }>(base + '/members', undefined, 'GET', signal),
      (result) => list(result.members),
    )
  }
  useEffect(() => {
    if (!project.archived) load()
  }, [])
  function save(change: Change) {
    const path = base + ('archived' in change ? '/archive' : '/members')
    const body = command({ ...change, expected_revision: project.revision })
    run(
      async (signal) => {
        try {
          return await api(path, body, 'POST', signal)
        } catch (e) {
          if (!signal.aborted && e instanceof ApiError && [401, 403, 409].includes(e.status)) refresh(true)
          throw e
        }
      },
      () => {
        confirm(null)
        refresh(true)
        message('已保存，请刷新项目信息。')
        onUpdate()
      },
    )
  }
  const account = user.trim()
  const existing = members?.find((m) => m.user === account)
  const name =
    pending &&
    ('archived' in pending
      ? pending.archived
        ? '归档项目'
        : '恢复项目'
      : pending.role === 'remove'
        ? '移除成员'
        : members?.some((m) => m.user === pending.user)
          ? '修改角色'
          : '添加成员')
  return (
    <section className="pj-members" aria-label="项目成员与归档">
      <strong className="pj-project-name">{project.name}</strong>
      {notice && <p role="status">{notice}</p>}
      {error && <p role="alert">{error}</p>}
      {conflict ? (
        <button className="secondary" onClick={onUpdate}>
          刷新项目
        </button>
      ) : pending ? (
        <div className="pj-question">
          <h4>{name}</h4>
          <p>
            {'archived' in pending
              ? pending.archived
                ? '归档后，其他成员将无法访问此项目。负责人可恢复。'
                : '恢复后，已授权成员可再次访问此项目。'
              : pending.role === 'remove'
                ? '移除后，' + pending.user + ' 将无法访问此项目。'
                : '将 ' + pending.user + ' 的角色设为「' + roles[pending.role] + '」。'}
          </p>
          <div className="pj-flex pj-end">
            <button className="secondary" onClick={() => confirm(null)} disabled={busy}>
              取消
            </button>
            <button className="primary" disabled={busy} onClick={() => save(pending)}>
              {'archived' in pending
                ? pending.archived
                  ? '确认归档'
                  : '确认恢复'
                : pending.role === 'remove'
                  ? '确认移除'
                  : '确认保存'}
            </button>
          </div>
        </div>
      ) : (
        <>
          {!project.archived &&
            (!members ? (
              busy ? (
                <p role="status">正在读取成员…</p>
              ) : (
                <button className="secondary" onClick={load}>
                  重新加载
                </button>
              )
            ) : (
              <>
                <div className="pj-roster">
                  {members.map((m) => (
                    <div key={m.user} className="pj-flex pj-member">
                      <span>{m.user}</span>
                      <small>{roles[m.role]}</small>
                      {m.role !== 'owner' && (
                        <>
                          <button
                            aria-label={'修改 ' + m.user + ' 的角色'}
                            onClick={() => {
                              selectUser(m.user)
                              selectRole(m.role)
                            }}
                          >
                            修改
                          </button>
                          <button
                            aria-label={'移除 ' + m.user}
                            onClick={() => confirm({ user: m.user, role: 'remove' })}
                          >
                            移除
                          </button>
                        </>
                      )}
                    </div>
                  ))}
                </div>
                <form
                  className="pj-form"
                  onSubmit={(e) => {
                    e.preventDefault()
                    if (existing?.role !== 'owner' && existing?.role !== role)
                      confirm({ user: account, role })
                  }}
                >
                  <div className="pj-grid">
                    <label>
                      成员用户名
                      <input
                        {...(isDSHMount() ? { required: true, maxLength: 40 } : usernameProps)}
                        value={user}
                        onChange={(e) => selectUser(e.target.value)}
                        placeholder={isDSHMount() ? '已进入过 2.0 的 DSH 用户名' : '已开通的账号'}
                        autoComplete="off"
                      />
                    </label>
                    <label>
                      角色
                      <select value={role} onChange={(e) => selectRole(e.target.value as Role)}>
                        {Object.entries(roles)
                          .filter(([key]) => key !== 'owner')
                          .map(([key, name]) => (
                            <option key={key} value={key}>
                              {name}
                            </option>
                          ))}
                      </select>
                    </label>
                  </div>
                  {existing?.role === 'owner' && <p>负责人角色不可修改。</p>}
                  <button
                    className="secondary"
                    disabled={!account || existing?.role === 'owner' || existing?.role === role}
                  >
                    {existing ? '修改角色' : '添加成员'}
                  </button>
                </form>
              </>
            ))}
          <div className="pj-archive">
            <button disabled={busy} onClick={() => confirm({ archived: !project.archived })}>
              {project.archived ? (
                <>
                  <ArchiveRestore />
                  恢复项目
                </>
              ) : (
                <>
                  <Archive />
                  归档项目
                </>
              )}
            </button>
          </div>
        </>
      )}
    </section>
  )
}

function ProjectList({
  user,
  open,
  expired,
}: {
  user: string
  open: (project: Project) => void
  expired: () => void
}) {
  const { busy, run, error } = useRequest()
  const [projects, list] = useState<Project[] | null>(null)
  const [choices, setChoices] = useState<Choice[]>([])
  const packs = Object.fromEntries(choices.map(({ id, title }) => [id, title]))
  const [query, search] = useState('')
  const [archived, filter] = useState(false)
  const [create, creating] = useState(false)
  const [management, manage] = useState<string | null>(null)
  const selected = projects?.find((p) => p.id === management && p.role === 'owner')
  function load() {
    run(
      async (signal) => {
        try {
          const result = await api<{ projects: Project[]; industries: Choice[] }>(
            '/v2/projects',
            undefined,
            'GET',
            signal,
          )
          const session = await api<Session>('/v2/session', undefined, 'GET', signal)
          return session.user === user ? result : null
        } catch (e) {
          if (e instanceof ApiError && e.status === 401) return null
          throw e
        }
      },
      (data) => {
        if (!data) {
          expired()
          return
        }
        const rows = data.projects
        setChoices(data.industries)
        list(rows)
        if (selected) {
          const update = rows.find((p) => p.id === selected.id)
          if (!update || update.archived !== selected.archived) {
            manage(null)
            if (update) filter(update.archived)
          }
        }
      },
    )
  }
  useEffect(() => {
    load()
    function onVisible() {
      if (document.visibilityState === 'visible') load()
    }
    document.addEventListener('visibilitychange', onVisible)
    return () => document.removeEventListener('visibilitychange', onVisible)
  }, [])
  const visible = (projects ?? []).filter(
    (p) =>
      p.archived === archived &&
      [p.name, p.region, p.stage, packs[p.pack_id]]
        .join(' ')
        .toLowerCase()
        .includes(query.trim().toLowerCase()),
  )
  return (
    <div className="pj-content">
      <div className="pj-flex pj-heading">
        <h1>我的项目</h1>
        <button
          className="primary"
          onClick={() => creating(true)}
          disabled={busy || !projects || !choices.length}
        >
          <Plus />
          新建项目
        </button>
      </div>
      {error && (
        <div className="pj-flex" role="alert">
          {error}
          <button onClick={load}>重试</button>
        </div>
      )}
      {!projects && busy && <p role="status">正在加载项目…</p>}
      {projects &&
        (projects.length === 0 ? (
          <div className="pj-empty">
            <FolderOpen />
            <h3>还没有项目</h3>
            <p>新建项目后，可上传任务书和规划条件。</p>
          </div>
        ) : (
          <>
            <div className="pj-flex pj-filters">
              <button aria-pressed={!archived} onClick={() => filter(false)}>
                进行中
              </button>
              <button aria-pressed={archived} onClick={() => filter(true)}>
                已归档
              </button>
              <div className="pj-flex pj-search">
                <Search />
                <input
                  type="search"
                  aria-label="搜索项目"
                  value={query}
                  onChange={(e) => search(e.target.value)}
                  placeholder="搜索项目或地区"
                />
              </div>
            </div>
            {!visible.length && (
              <div className="pj-empty">
                {query.trim() ? (
                  <>
                    未找到匹配的项目<button onClick={() => search('')}>清空搜索</button>
                  </>
                ) : archived ? (
                  '暂无归档项目'
                ) : (
                  '暂无进行中的项目'
                )}
              </div>
            )}
            {visible.map((p) => (
              <div key={p.id} className="pj-flex pj-row">
                <button className="pj-open" disabled={busy} onClick={() => open(p)}>
                  <FileText />
                  <span>
                    <strong>{p.name}</strong>
                    <small>
                      {[
                        packs[p.pack_id] ?? p.pack_id,
                        p.region,
                        p.stage,
                        p.build_type,
                        p.baseline,
                        templates.get(p.template) ?? '默认 A4（旧项目）',
                      ]
                        .filter(Boolean)
                        .join(' · ')}
                    </small>
                  </span>
                  <span className="pj-badge">{roles[p.role]}</span>
                  <ArrowRight />
                </button>
                {p.role === 'owner' && (
                  <button
                    className="pj-manage"
                    title={p.name + ' · 成员与归档'}
                    disabled={busy}
                    onClick={() => manage(p.id)}
                  >
                    {p.archived ? (
                      <>
                        <ArchiveRestore />
                        恢复项目
                      </>
                    ) : (
                      <>
                        <Users />
                        成员与归档
                      </>
                    )}
                  </button>
                )}
              </div>
            ))}
          </>
        ))}
      {create && !!choices.length && (
        <NewProject choices={choices} open={open} cancel={() => creating(false)} />
      )}
      {selected && (
        <Modal title={selected.archived ? '项目归档' : '成员与归档'} close={() => manage(null)}>
          <Members project={selected} onUpdate={load} />
        </Modal>
      )}
    </div>
  )
}

export function Projects({ open }: { open: (project: Project, user: string) => void }) {
  const { run, busy, error } = useRequest()
  const [session, setSession] = useState<Session | null>(null)
  const user = session?.user
  function refresh() {
    run((signal) => api<Session>('/v2/session', undefined, 'GET', signal), setSession)
  }
  useEffect(() => {
    refresh()
  }, [])
  return (
    <div className="pj-root">
      <div className="pj-flex pj-top">
        <b>
          <FileText />
          {isDSHMount() ? '推演写作 2.0' : '推演写作'}
        </b>
        {user && (
          <>
            <span>
              <UserRound />
              {user}
            </span>
            {!session?.sso && !isDSHMount() && (
              <button
                disabled={busy}
                onClick={() => run((signal) => api<Session>('/v2/logout', {}, 'POST', signal), setSession)}
              >
                <LogOut />
                退出登录
              </button>
            )}
          </>
        )}
      </div>
      {error && (
        <div className="pj-flex pj-error" role="alert">
          {error}
          <button onClick={refresh}>重试</button>
        </div>
      )}
      {!session ? (
        busy && (
          <p className="pj-center" role="status">
            正在连接项目服务…
          </p>
        )
      ) : user ? (
        <ProjectList key={user} user={user} open={(p) => open(p, user)} expired={refresh} />
      ) : isDSHMount() ? (
        <p role="alert">请在 DSH 中重新登录，再打开推演写作 2.0。</p>
      ) : (
        <SignIn key={String(session.setup)} setup={session.setup} onSession={setSession} />
      )}
    </div>
  )
}
