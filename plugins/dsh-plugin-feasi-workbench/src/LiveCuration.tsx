import { randomUUID } from './runtime.ts'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { ArrowUpRight, BookCheck, ChevronLeft, ChevronRight } from 'lucide-react'
import { api, ApiError, type Project, type Workspace } from './api'
import './livecuration.css'

type Props = {
  data: Workspace
  refresh: () => Promise<Project>
  onSource: (id: string, anchor?: string) => void
}
type Source = { source_id: string; name: string; version: number; edition: string; applicability: string }
type Hit = {
  source_id: string
  anchor_id: string
  text_sha256: string
  label: string
  manual: boolean
  part: string
  excerpt: string
}
type Page = {
  results: Hit[]
  documents: Source[]
  offset: number
  limit: number
  total: number
  revision: number
}
type Detail = Hit & { text: string; document: Source; revision: number }
const states = { pending: '待发布', sealed: '本版已核定', invalid: '依据或授权已变更', expired: '已过版' }
type RecordItem = {
  approval_id: string
  name: string
  source_id: string
  anchor_id: string
  section_id: string
  version: number
  edition: string
  slot: string
  state: keyof typeof states
  expert: string
}
type Review = { revision: number; version: number; items: RecordItem[] }
const message = (e: unknown) => (e instanceof ApiError ? e.message : '连接暂不可用，请刷新后重试。')

export function LiveCuration(props: Props) {
  const [open, toggle] = useState(false)
  if (props.data.project.role !== 'reviewer') return null
  return (
    <details className="lc-root" onToggle={(e) => toggle(e.currentTarget.open)}>
      <summary>
        <BookCheck />
        核定章节依据 <small>强条与脱敏范例</small>
      </summary>
      {open && <Panel {...props} key={props.data.project.id + '/' + props.data.project.revision} />}
    </details>
  )
}

function Panel({ data, refresh, onSource }: Props) {
  const root = '/v2/projects/' + data.project.id + '/'
  const revision = data.project.revision
  const sections = data.pack.sections
  const fields = { ...data.pack.fields, ...data.pack.metrics }
  const [sid, select] = useState(sections[0].id)
  const [kind, mode] = useState('standard')
  const [query, search] = useState('')
  const [offset, move] = useState(0)
  const [state, load] = useState<Review>()
  const [page, list] = useState<Page>()
  const [hit, open] = useState<Detail>()
  const [revoke, withdraw] = useState('')
  const [error, fail] = useState('')
  const [busy, wait] = useState(false)
  const retry = useRef<{ id: string; key: string } | undefined>(undefined)
  const section = sections.find((s) => s.id === sid)!
  const example = kind === 'report'
  const current = (result: { revision: number }) => {
    if (result.revision !== revision) throw new ApiError(409, '项目已变更，请刷新后重新核对。')
  }
  useEffect(() => {
    const request = new AbortController()
    void api<Review>(root + 'curation', { action: 'list' }, 'POST', request.signal)
      .then((result) => {
        current(result)
        load(result)
      })
      .catch((e) => {
        if (!request.signal.aborted) fail(message(e))
      })
    return () => request.abort()
  }, [root, revision])
  useEffect(() => {
    const request = new AbortController()
    list(undefined)
    const timer = window.setTimeout(() => {
      void api<Page>(
        root + 'curation',
        { action: 'search', kind, query, offset, scope: 'all' },
        'POST',
        request.signal,
      )
        .then((result) => {
          current(result)
          list(result)
        })
        .catch((e) => {
          if (!request.signal.aborted) fail(message(e))
        })
    }, 180)
    return () => {
      request.abort()
      clearTimeout(timer)
    }
  }, [kind, offset, query, revision, root])
  async function inspect(row: Hit) {
    wait(true)
    fail('')
    try {
      const result = await api<Detail>(root + 'curation', {
        action: 'open',
        source_id: row.source_id,
        anchor_id: row.anchor_id,
        text_sha256: row.text_sha256,
      })
      current(result)
      open(result)
    } catch (e) {
      fail(message(e))
    } finally {
      wait(false)
    }
  }
  async function commit(body: object) {
    if (!state || busy) return
    wait(true)
    fail('')
    const key = JSON.stringify(body)
    if (retry.current?.key !== key) retry.current = { key, id: randomUUID() }
    let saved = false
    try {
      await api(root + 'curation', {
        ...body,
        expected_revision: state.revision,
        command_id: retry.current.id,
      })
      saved = true
      await refresh()
    } catch (e) {
      fail((saved ? '更改已登记。' : '') + message(e))
    } finally {
      wait(false)
    }
  }
  function approve(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!hit) return
    const form = new FormData(event.currentTarget)
    const value = (name: string) => String(form.get(name) ?? '').trim()
    void commit({
      action: 'approve',
      section_id: sid,
      source_id: hit.source_id,
      anchor_id: hit.anchor_id,
      text_sha256: hit.text_sha256,
      edition: value('edition'),
      reason: value('reason'),
      outbound: form.has('outbound'),
      ...(example
        ? { slot: 'example', excerpt: value('excerpt'), redacted: form.has('redacted') }
        : { slot: 'clause', subject_key: value('subject_key'), expected: value('expected') }),
    })
  }
  const next = (state?.version ?? 0) + 1
  return (
    <div className="lc-scroll">
      {error && (
        <p role="alert">
          {error}
          <button type="button" onClick={() => void refresh().catch((e) => fail(message(e)))}>
            刷新
          </button>
        </p>
      )}
      {state && <p>核定范围仅限底账 v{next}，请负责人发布底账后再运行任务。变更取值、原件或授权后需重核。</p>}
      {state?.items.map((item) => (
        <div key={item.approval_id} className="lc-item">
          <div className="lc-row">
            <span>
              {sections.find((s) => s.id === item.section_id)?.title} ·{' '}
              {item.slot === 'example' ? '范例' : '强条'}
            </span>
            <button className="lc-link" onClick={() => onSource(item.source_id, item.anchor_id)}>
              {item.name} · {item.edition} · {item.anchor_id}
              <ArrowUpRight />
            </button>
            <small>
              v{item.version} · {states[item.state]} · {item.expert}
            </small>
            {!data.project.archived && (
              <button
                disabled={busy}
                onClick={() => {
                  withdraw(item.approval_id)
                  open(undefined)
                }}
              >
                撤销核定
              </button>
            )}
          </div>
          {revoke === item.approval_id && (
            <form
              className="lc-row"
              onSubmit={(e) => {
                e.preventDefault()
                void commit({
                  action: 'revoke',
                  approval_id: item.approval_id,
                  reason: new FormData(e.currentTarget).get('reason'),
                })
              }}
            >
              <input name="reason" placeholder="撤销原因" aria-label="撤销原因" maxLength={500} required />
              <button type="button" disabled={busy} onClick={() => withdraw('')}>
                取消
              </button>
              <button className="danger" disabled={busy}>
                确认撤销
              </button>
            </form>
          )}
        </div>
      ))}
      {state && !data.project.archived && !revoke && (
        <fieldset disabled={busy}>
          <div className="lc-row">
            <select aria-label="核定章节" value={sid} onChange={(e) => select(e.target.value)}>
              {sections.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.title}
                </option>
              ))}
            </select>
            <select
              aria-label="核定类型"
              value={kind}
              onChange={(e) => {
                mode(e.target.value)
                move(0)
                open(undefined)
                search('')
              }}
            >
              <option value="standard">强条原文</option>
              <option value="report">脱敏范例</option>
            </select>
            <input
              type="search"
              aria-label="查找待核原文"
              placeholder="查找待核原文"
              maxLength={160}
              value={query}
              onChange={(e) => {
                search(e.target.value)
                move(0)
                open(undefined)
              }}
            />
          </div>
          {!hit && page && (
            <>
              {page.results.length === 0 && <p>暂无匹配原文。请核对检索范围和原件授权。</p>}
              {page.results.map((row) => {
                const doc = page.documents.find((d) => d.source_id === row.source_id)!
                const deny = row.manual || row.part === '条文说明' || doc.applicability === '不适用'
                return (
                  <button
                    className="lc-hit"
                    key={row.source_id + '/' + row.anchor_id}
                    disabled={deny}
                    onClick={() => void inspect(row)}
                  >
                    <small>
                      {doc.name} · {row.label}
                      {deny ? ' · 不可核定' : ''}
                    </small>
                    <span>{row.excerpt}</span>
                  </button>
                )
              })}
              {page.total > page.limit && (
                <div className="lc-row">
                  <button
                    aria-label="上一页待核原文"
                    disabled={!offset}
                    onClick={() => move(Math.max(0, offset - page.limit))}
                  >
                    <ChevronLeft />
                  </button>
                  {offset + 1}–{offset + page.results.length} / {page.total}
                  <button
                    aria-label="下一页待核原文"
                    disabled={offset + page.limit >= page.total}
                    onClick={() => move(offset + page.limit)}
                  >
                    <ChevronRight />
                  </button>
                </div>
              )}
            </>
          )}
          {hit && (
            <form key={sid} onSubmit={approve}>
              <div className="lc-row">
                <button type="button" onClick={() => open(undefined)}>
                  重选原文
                </button>
                <button
                  type="button"
                  className="lc-link"
                  onClick={() => onSource(hit.source_id, hit.anchor_id)}
                >
                  {hit.document.name} · v{hit.document.version} · {hit.label}
                  <ArrowUpRight />
                </button>
              </div>
              <blockquote>{hit.text}</blockquote>
              <div className="lc-row">
                <label>
                  原件版次
                  <input
                    name="edition"
                    defaultValue={hit.document.edition}
                    readOnly={!!hit.document.edition}
                    maxLength={60}
                    required
                  />
                </label>
                {!example && (
                  <>
                    <label>
                      复核对象
                      <select name="subject_key">
                        <option value="section">{section.title}</option>
                        {section.fields.map((key) => (
                          <option key={key} value={key}>
                            {fields[key]?.label}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label>
                      预期判断（仅本地比对）
                      <select name="expected" required defaultValue="">
                        <option disabled value="">
                          请选择
                        </option>
                        {['符合', '不符合', '资料不足', '不适用', '冲突', '需人工复核'].map((v) => (
                          <option key={v}>{v}</option>
                        ))}
                      </select>
                    </label>
                  </>
                )}
              </div>
              {example && (
                <>
                  <textarea
                    name="excerpt"
                    required
                    maxLength={1800}
                    aria-label="脱敏摘录"
                    placeholder="只粘贴已脱敏的连续原文，不包含项目名称、人员和联系方式。"
                  />
                  <label>
                    <input name="redacted" type="checkbox" required /> 已人工核对脱敏范围
                  </label>
                </>
              )}
              <textarea
                name="reason"
                required
                maxLength={500}
                aria-label="核定说明"
                placeholder="填写适用对象与核定理由，仅供本地记录。"
              />
              <label>
                <input name="outbound" type="checkbox" required /> 已核对原件及权限，允许将
                {example ? '此摘录用于章节补写' : '这段条文用于章节补写和独立盲审'}
                ，可发送至本项目获准的模型服务。
              </label>
              <button className="primary" disabled={busy}>
                核定至 v{next}
              </button>
            </form>
          )}
        </fieldset>
      )}
    </div>
  )
}
