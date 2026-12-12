import { randomUUID } from './runtime.ts'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import {
  ArrowLeft,
  ArrowUpRight,
  ChevronLeft,
  ChevronRight,
  Search,
  SlidersHorizontal,
  Upload,
  X,
} from 'lucide-react'
import { api, ApiError, type Asset, type Project, type Workspace } from './api'
import './livestandards.css'

type Kind = 'standard' | 'report'
export type StandardCitation = {
  source_id: string
  anchor_id: string
  text: string
  text_sha256: string
  source_sha256: string
  name: string
  edition: string
  article: string
  label: string
  revision: number
}
type Props = {
  data: Workspace
  refresh: () => Promise<Project>
  onSource: (source_id: string, anchor_id?: string) => void
  upload: (kind: Kind) => void
  onCite?: (citation: StandardCitation) => void
}
const labels = { industry: '行业', region: '地域', stage: '学段', edition: '版次', discipline: '专业' }
const fields = Object.keys(labels) as (keyof typeof labels)[]
const filters = { ...labels, applicability: '适用性', coverage: '覆盖状态' }
type Tags = Record<keyof typeof labels, string> & {
  enabled: boolean
  common: boolean
  applicability: string
  reason: string
}
type Doc = Asset & Tags & { coverage: string }
type Hit = {
  source_id: string
  anchor_id: string
  label: string
  excerpt: string
  article: string
  part: string
  text_sha256: string
  manual: boolean
  channel: 'local' | 'candidate'
}
type Page = {
  documents: Doc[]
  results: Hit[]
  total: number
  offset: number
  limit: number
  expanded: boolean
  revision: number
  sidecar: string
}
type Detail = Hit & { document: Doc; revision: number; text: string; related: (Hit & { text: string })[] }
type Filters = Partial<Record<keyof typeof filters | 'article' | 'part' | 'source_id', string>>
const message = (e: unknown) => (e instanceof ApiError ? e.message : '读取失败，请稍后重试。')
const title = (doc: Doc) => doc.name + ' · v' + doc.version
const keyOf = (hit: Hit) => hit.source_id + ':' + hit.anchor_id
const isStandardText = (item: Detail) =>
  item.document.kind === 'standard' &&
  item.document.enabled &&
  item.document.applicability !== '不适用' &&
  item.part === '正文' &&
  !item.manual &&
  !!item.text.trim()

function Marked({ text, query }: { text: string; query: string }) {
  const words = query
    .trim()
    .split(/\s+/)
    .filter(Boolean)
    .map((word) => word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
  if (!words.length) return <>{text}</>
  return (
    <>
      {text
        .split(new RegExp('(' + words.join('|') + ')', 'ig'))
        .map((part, i) => (i % 2 ? <mark key={i}>{part}</mark> : part))}
    </>
  )
}

function TagsForm({
  doc,
  base,
  project,
  close,
  refresh,
}: {
  doc: Doc
  base: string
  project: Project
  close: () => void
  refresh: Props['refresh']
}) {
  const [values, change] = useState<Tags>(doc)
  const [busy, wait] = useState(false),
    [error, fail] = useState('')
  const [revision] = useState(project.revision)
  const retry = useRef<{ request: string; id: string } | null>(null)
  async function save(e: FormEvent) {
    e.preventDefault()
    if (busy) return
    wait(true)
    fail('')
    const tags = {
      ...Object.fromEntries(fields.map((k) => [k, values[k]])),
      enabled: values.enabled,
      common: values.common,
      applicability: values.applicability,
      reason: values.reason,
    }
    const signature = JSON.stringify(tags)
    if (retry.current?.request !== signature) retry.current = { request: signature, id: randomUUID() }
    let saved = false
    try {
      await api(base, {
        action: 'tag',
        source_id: doc.source_id,
        tags,
        expected_revision: revision,
        command_id: retry.current.id,
      })
      saved = true
      await refresh()
      close()
    } catch (e) {
      fail((saved ? '已保存，重新读取失败。' : '') + message(e))
    } finally {
      wait(false)
    }
  }
  return (
    <form className="lk-tags" onSubmit={save}>
      <div className="lk-row">
        <h4>检索设置</h4>
        <button disabled={busy} type="button" onClick={close} aria-label="关闭设置">
          <X />
        </button>
      </div>
      <p>{title(doc)}</p>
      <div className="lk-meta">
        {fields.map((k) => (
          <label key={k}>
            {labels[k]}
            <input
              maxLength={60}
              value={values[k]}
              onChange={(e) => change({ ...values, [k]: e.target.value })}
            />
          </label>
        ))}
        <label>
          适用性
          <select
            value={values.applicability}
            onChange={(e) => change({ ...values, applicability: e.target.value })}
          >
            {['待核', '相关', '不适用'].map((v) => (
              <option key={v}>{v}</option>
            ))}
          </select>
        </label>
      </div>
      <label>
        判断理由
        <textarea
          rows={2}
          required={values.applicability !== '待核'}
          maxLength={400}
          value={values.reason}
          onChange={(e) => change({ ...values, reason: e.target.value })}
        />
      </label>
      <div className="lk-row">
        <label>
          <input
            type="checkbox"
            checked={values.enabled}
            onChange={(e) => change({ ...values, enabled: e.target.checked })}
          />
          纳入本项目检索
        </label>
        <label>
          <input
            type="checkbox"
            disabled={!values.enabled}
            checked={values.common}
            onChange={(e) => change({ ...values, common: e.target.checked })}
          />
          常用
        </label>
      </div>
      <small>调整检索范围不改变项目归档权限。标签仅供筛选。</small>
      {error && <p role="alert">{error}</p>}
      {project.revision !== revision && <p role="alert">项目有变化，请关闭并重新核对。</p>}
      <div className="lk-row">
        <button disabled={busy} type="button" onClick={close} className="secondary">
          取消
        </button>
        <button disabled={busy || project.revision !== revision} className="primary">
          保存设置
        </button>
      </div>
    </form>
  )
}

export function LiveStandards(props: Props) {
  const { project, user } = props.data
  return <Library key={JSON.stringify([project.id, user, project.role, project.archived])} {...props} />
}

function Library({ data, refresh, onSource, upload, onCite }: Props) {
  const { project } = data
  const manage = project.role === 'owner' && !project.archived
  const editable = manage || (project.role === 'editor' && !project.archived)
  const base = '/v2/projects/' + encodeURIComponent(project.id) + '/library'
  const [kind, choose] = useState<Kind>('standard')
  const [query, search] = useState(''),
    [scope, range] = useState('all')
  const [showFilters, expand] = useState(false),
    [selected, select] = useState<Filters>({})
  const [offset, jump] = useState(0),
    [attempt, retry] = useState(0)
  const [page, show] = useState<Page>(),
    [detail, read] = useState<Detail>()
  const [active, activate] = useState<Hit>(),
    [editing, edit] = useState<Doc>()
  const [pending, busy] = useState(false),
    [error, fail] = useState('')
  const [visible, setVisible] = useState(false)
  const root = useRef<HTMLDivElement>(null),
    list = useRef<HTMLDivElement>(null)
  const results = useRef(''),
    lastReading = useRef('')
  const detailPane = useRef<HTMLDivElement>(null)
  const [checked, check] = useState('')
  const key = JSON.stringify([kind, scope, query, selected, offset])
  const titleType = kind === 'standard' ? '标准' : '范例'
  const revision = project.revision
  const tags = page?.documents ?? []
  const current = tags.find((d) => d.source_id === selected.source_id)
  const hasFilters = Object.values(selected).some(Boolean)
  useEffect(() => {
    const el = root.current
    if (!el) return
    const observer = new ResizeObserver(() => setVisible(el.getClientRects().length > 0))
    observer.observe(el)
    return () => observer.disconnect()
  }, [])
  useEffect(() => {
    if (!visible) return
    const ctrl = new AbortController()
    busy(true)
    fail('')
    const timer = setTimeout(
      async () => {
        try {
          const result = await api<Page>(
            base,
            { kind, query, scope, filters: selected, offset },
            'POST',
            ctrl.signal,
          )
          if (ctrl.signal.aborted) return
          if (result.offset > 0 && result.offset >= result.total) {
            jump(0)
            return
          }
          if (results.current !== key) {
            if (list.current) list.current.scrollTop = 0
            results.current = key
          }
          show(result)
          if (result.revision !== revision) {
            await refresh()
            return
          }
          if (active) {
            const item = result.results.find(
              (r) => keyOf(r) === keyOf(active) && r.text_sha256 === active.text_sha256,
            )
            if (!item) {
              activate(undefined)
              read(undefined)
            } else await load(item, ctrl.signal)
          }
        } catch (e) {
          if (!ctrl.signal.aborted) {
            show(undefined)
            read(undefined)
            fail(message(e))
          }
        } finally {
          if (!ctrl.signal.aborted) busy(false)
        }
      },
      query ? 200 : 0,
    )
    return () => {
      clearTimeout(timer)
      ctrl.abort()
    }
  }, [visible, key, revision, attempt])
  const reading = useRef<AbortController | undefined>(undefined)
  const citing = useRef<AbortController | undefined>(undefined)
  const [verifying, verify] = useState(false)
  useEffect(() => () => reading.current?.abort(), [])
  useEffect(() => {
    verify(false)
    return () => {
      citing.current?.abort()
      citing.current = undefined
    }
  }, [active, visible, key, revision, attempt])
  function openOriginal(hit: Hit, signal: AbortSignal) {
    return api<Detail>(
      base,
      { action: 'open', source_id: hit.source_id, anchor_id: hit.anchor_id, text_sha256: hit.text_sha256 },
      'POST',
      signal,
    )
  }
  async function load(hit: Hit, signal: AbortSignal) {
    const result = await openOriginal(hit, signal)
    if (signal.aborted) return
    if (result.revision !== revision) {
      await refresh()
      return
    }
    read(result)
    check(keyOf(hit))
    if (lastReading.current !== keyOf(hit) && detailPane.current) detailPane.current.scrollTop = 0
    lastReading.current = keyOf(hit)
  }
  async function inspect(hit: Hit) {
    reading.current?.abort()
    const ctrl = new AbortController()
    reading.current = ctrl
    edit(undefined)
    activate(hit)
    read(undefined)
    check('')
    fail('')
    try {
      await load(hit, ctrl.signal)
    } catch (e) {
      if (!ctrl.signal.aborted) fail(message(e))
    }
  }
  function clearReading() {
    reading.current?.abort()
    activate(undefined)
    read(undefined)
    edit(undefined)
    check('')
    jump(0)
  }
  function reset() {
    clearReading()
    select({})
    search('')
    range('all')
  }
  function filter(k: keyof Filters, value: string) {
    clearReading()
    select({ ...selected, [k]: value })
  }
  function configure(doc: Doc) {
    clearReading()
    edit(doc)
  }
  const item =
    detail && active && checked === keyOf(active) && detail.revision === revision ? detail : undefined
  const noFiles = page && !pending && !tags.length
  const localOnly = page && !pending && !error && !['disabled', 'ok', 'empty'].includes(page.sidecar)
  const canCite =
    onCite && editable && data.draft && active?.channel === 'local' && item && isStandardText(item)
  async function cite() {
    if (!canCite || !item || !onCite || pending || citing.current) return
    const controller = new AbortController()
    citing.current = controller
    verify(true)
    fail('')
    try {
      const fresh = await openOriginal(item, controller.signal)
      if (controller.signal.aborted || !root.current?.getClientRects().length) return
      if (
        fresh.revision !== revision ||
        keyOf(fresh) !== keyOf(item) ||
        fresh.text_sha256 !== item.text_sha256 ||
        fresh.document.sha256 !== item.document.sha256 ||
        !isStandardText(fresh)
      ) {
        read(undefined)
        fail('原件或项目已变更，请重新检索后引用。')
        return
      }
      onCite({
        source_id: fresh.source_id,
        anchor_id: fresh.anchor_id,
        text: fresh.text,
        text_sha256: fresh.text_sha256,
        source_sha256: fresh.document.sha256,
        name: fresh.document.name,
        edition: fresh.document.edition,
        article: fresh.article,
        label: fresh.label,
        revision: fresh.revision,
      })
    } catch (e) {
      if (!controller.signal.aborted) fail(message(e))
    } finally {
      if (citing.current === controller) {
        citing.current = undefined
        verify(false)
      }
    }
  }
  return (
    <div className={'lk-root' + (editing || active ? ' lk-reading' : '')} ref={root}>
      <div className="lk-row lk-header">
        <h3>技术标准</h3>
        <div className="lk-tabs">
          {(['standard', 'report'] as Kind[]).map((k) => (
            <button
              key={k}
              aria-pressed={kind === k}
              onClick={() => {
                if (k !== kind) {
                  choose(k)
                  reset()
                }
              }}
            >
              {k === 'standard' ? '标准原文' : '写作范例'}
            </button>
          ))}
        </div>
        {editable && (
          <button className="primary" onClick={() => upload(kind)}>
            <Upload />
            归档{titleType}
          </button>
        )}
      </div>
      <div className="lk-toolbar">
        <div className="lk-row">
          <label className="lk-search">
            <Search />
            <input
              type="search"
              aria-label="检索原文"
              placeholder={kind === 'standard' ? '查标准名称、条号或原文' : '查报告名称或写法'}
              maxLength={160}
              value={query}
              onChange={(e) => {
                clearReading()
                search(e.target.value)
              }}
            />
          </label>
          <select
            aria-label="检索范围"
            value={scope}
            onChange={(e) => {
              clearReading()
              range(e.target.value)
            }}
          >
            <option value="all">项目全部</option>
            <option value="common">常用</option>
          </select>
          <button aria-expanded={showFilters} onClick={() => expand(!showFilters)}>
            <SlidersHorizontal />
            筛选{hasFilters ? ' · ' + Object.values(selected).filter(Boolean).length : ''}
          </button>
          {(hasFilters || query || scope !== 'all') && (
            <button className="lk-link" onClick={reset}>
              重置
            </button>
          )}
        </div>
        {showFilters && (
          <div className="lk-filters">
            <select
              aria-label="按原件筛选"
              value={selected.source_id ?? ''}
              onChange={(e) => filter('source_id', e.target.value)}
            >
              <option value="">全部原件</option>
              {tags.map((d) => (
                <option key={d.source_id} value={d.source_id}>
                  {title(d)}
                  {d.enabled ? '' : ' · 已移出'}
                </option>
              ))}
            </select>
            {(Object.keys(filters) as (keyof typeof filters)[]).map((k) => (
              <select
                key={k}
                aria-label={'按' + filters[k] + '筛选'}
                value={selected[k] ?? ''}
                onChange={(e) => filter(k, e.target.value)}
              >
                <option value="">{filters[k]}</option>
                {Array.from(new Set([...tags.map((d) => d[k]), selected[k]]))
                  .filter(Boolean)
                  .map((v) => (
                    <option key={v}>{v}</option>
                  ))}
              </select>
            ))}
            {kind === 'standard' && (
              <>
                <input
                  aria-label="精确条号"
                  placeholder="精确条号"
                  maxLength={60}
                  value={selected.article ?? ''}
                  onChange={(e) => filter('article', e.target.value)}
                />
                <select
                  aria-label="按内容筛选"
                  value={selected.part ?? ''}
                  onChange={(e) => filter('part', e.target.value)}
                >
                  <option value="">全部内容</option>
                  <option>正文</option>
                  <option>条文说明</option>
                </select>
              </>
            )}
            {manage && current && (
              <button className="lk-link" onClick={() => configure(current)}>
                检索设置
              </button>
            )}
          </div>
        )}
      </div>
      {error && (
        <div role="alert">
          {error}
          <button onClick={() => retry(attempt + 1)}>重试</button>
        </div>
      )}
      {localOnly && (
        <div role="alert">
          补充检索暂不可用，当前仅显示本项目的本地结果。
          <button onClick={() => retry(attempt + 1)}>重新检索</button>
        </div>
      )}
      {noFiles ? (
        <div className="lk-empty">
          <h4>项目中暂无可检索的{titleType}</h4>
          {editable && (
            <p>在项目材料中选择「{kind === 'standard' ? '标准规范' : '历史报告'}」并上传有权使用的原件。</p>
          )}
        </div>
      ) : (
        <div className="lk-content">
          <div className="lk-catalog">
            <div className="lk-row lk-count">
              <small role="status">
                {pending
                  ? '检索中…'
                  : page?.total
                    ? offset + 1 + '–' + (offset + page.results.length) + ' / ' + page.total
                    : '暂无匹配'}
              </small>
              {page?.expanded && <small>已扩至项目全部</small>}
              {!!page && page.total > page.limit && (
                <>
                  <button
                    aria-label="上一页"
                    disabled={pending || !offset}
                    onClick={() => {
                      clearReading()
                      jump(Math.max(0, offset - page.limit))
                    }}
                  >
                    <ChevronLeft />
                  </button>
                  <button
                    aria-label="下一页"
                    disabled={pending || offset + page.limit >= page.total}
                    onClick={() => {
                      clearReading()
                      jump(offset + page.limit)
                    }}
                  >
                    <ChevronRight />
                  </button>
                </>
              )}
            </div>
            <div className="lk-list" ref={list}>
              {!pending && !page?.total && !error && (
                <div className="lk-empty">
                  <p>请核对关键词、筛选条件和原件覆盖范围。</p>
                  {manage &&
                    tags
                      .filter((d) => !d.enabled)
                      .map((d) => (
                        <button className="lk-link" key={d.source_id} onClick={() => configure(d)}>
                          已移出 · {title(d)}
                        </button>
                      ))}
                </div>
              )}
              {page?.results.map((hit) => {
                const doc = tags.find((d) => d.source_id === hit.source_id)!
                return (
                  <button
                    className="lk-hit"
                    key={keyOf(hit)}
                    disabled={pending}
                    aria-pressed={!!active && keyOf(active) === keyOf(hit)}
                    onClick={() => inspect(hit)}
                  >
                    <b>{title(doc)}</b>
                    <small>
                      {[
                        hit.label,
                        hit.article,
                        hit.part,
                        doc.edition,
                        doc.applicability,
                        hit.channel === 'candidate' ? '待核线索' : '',
                      ]
                        .filter(Boolean)
                        .join(' · ')}
                    </small>
                    <span>
                      {hit.manual ? '请对照原件人工读取' : <Marked text={hit.excerpt} query={query} />}
                    </span>
                  </button>
                )
              })}
            </div>
          </div>
          <div className="lk-detail" ref={detailPane}>
            {editing ? (
              <TagsForm
                key={editing.source_id}
                doc={editing}
                base={base}
                project={project}
                close={() => edit(undefined)}
                refresh={refresh}
              />
            ) : active ? (
              <>
                <button
                  className="lk-back"
                  onClick={() => {
                    activate(undefined)
                    read(undefined)
                    reading.current?.abort()
                  }}
                >
                  <ArrowLeft />
                  返回结果
                </button>
                {item ? (
                  <>
                    <div className="lk-row">
                      <h4>{title(item.document)}</h4>
                      {manage && (
                        <button className="lk-link" onClick={() => configure(item.document)}>
                          检索设置
                        </button>
                      )}
                    </div>
                    <small>
                      {[
                        item.document.edition || '版次待核',
                        item.article,
                        item.part,
                        item.label,
                        item.document.coverage,
                      ]
                        .filter(Boolean)
                        .join(' · ')}
                    </small>
                    <div className="lk-excerpt">
                      {item.manual ? '请打开原件人工读取。' : <Marked text={item.text} query={query} />}
                    </div>
                    <button className="lk-link" onClick={() => onSource(item.source_id, item.anchor_id)}>
                      查看原件
                      <ArrowUpRight />
                    </button>
                    {canCite && (
                      <div className="lk-row">
                        <button className="primary" disabled={pending || verifying || !!error} onClick={cite}>
                          {verifying ? '核对原件…' : '引用到报告'}
                        </button>
                        <small>引用原文不代表已核准适用性。</small>
                      </div>
                    )}
                    {item.related.map((r) => (
                      <div key={r.anchor_id} className="lk-related">
                        <small>
                          同号{r.part} · {r.label}
                        </small>
                        <p>{r.text}</p>
                        <button className="lk-link" onClick={() => onSource(r.source_id, r.anchor_id)}>
                          定位原文
                          <ArrowUpRight />
                        </button>
                      </div>
                    ))}
                    <div className="lk-related">
                      <b>
                        {kind === 'report' ? '仅参考结构与写法' : '适用性 · ' + item.document.applicability}
                      </b>
                      <p>
                        {fields
                          .filter((k) => item.document[k])
                          .map((k) => item.document[k])
                          .join(' · ')}
                      </p>
                      {item.document.reason && <p>{item.document.reason}</p>}
                      <small>
                        {kind === 'report'
                          ? '历史数据不进入本项目底账。'
                          : '条号与说明按原件文字识别，强制性与效力需另行核实。'}
                      </small>
                      <details>
                        <summary>查看原件摘要</summary>
                        <small>SHA-256 · {item.document.sha256}</small>
                      </details>
                    </div>
                  </>
                ) : (
                  !error && <p>正在核对原件…</p>
                )}
              </>
            ) : (
              <div className="lk-empty">
                <h4>选择一条结果查看原文</h4>
                <p>
                  {kind === 'report'
                    ? '历史报告仅用于参考结构和写法。'
                    : '仅检索本项目已归档的标准，适用性仍需核实。'}
                </p>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
