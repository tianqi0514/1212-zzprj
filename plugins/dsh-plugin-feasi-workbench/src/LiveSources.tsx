import { useEffect, useRef, useState, type ReactNode } from 'react'
import {
  Archive,
  ArrowLeft,
  ArrowUpRight,
  ChevronLeft,
  ChevronRight,
  Download,
  FileText,
  FolderOpen,
  Search,
  Upload,
  X,
} from 'lucide-react'
import { accountHeader, api, ApiError, type Asset, type Industry, type Candidate, type Project } from './api'
import './livesources.css'
import { ManualEvidenceDialog, type EvidenceAnchor } from './ManualEvidence'

type Props = {
  project: Project
  pack?: Industry
  sources: Asset[]
  candidates: Candidate[]
  refresh: () => Promise<Project>
  uploadType?: { kind: 'standard' | 'report' }
  initial?: { source_id: string; anchor_id?: string }
  onFact: (candidate: Candidate) => void
}
type Anchor = EvidenceAnchor & {
  sheet?: string
  row?: number
  header_anchor?: string
}
const kinds: Record<string, string> = { client: '项目资料', standard: '标准规范', report: '历史报告' }
const fields: Record<string, string> = {
  classes: '办学规模',
  size: '每班人数',
  area: '地上建筑面积',
  land: '总用地面积',
  price: '建安单价',
  total_floors: '建筑总层数',
  highest_teaching_floor: '主要教学用房最高所在层',
  buildings: '厂房数量',
  unit_area: '每栋建筑面积',
  occupancy: '出租率',
  unit_cost: '厂房建安单价',
}
const accepted = ['.txt', '.md', '.pdf', '.docx', '.xlsx', '.jpg', '.jpeg', '.png', '.webp', '.tif', '.tiff']
const limit = 25 * 1024 * 1024

function size(bytes: number) {
  if (bytes >= 1024 * 1024) return (bytes / (1024 * 1024)).toFixed(1) + ' MiB'
  if (bytes >= 1024) return Math.ceil(bytes / 1024) + ' KiB'
  return bytes + ' B'
}
function message(e: unknown) {
  return e instanceof ApiError ? e.message : '项目服务连接中断，请检查网络后重试。'
}
function writable(project: Project) {
  return !project.archived && (project.role === 'owner' || project.role === 'editor')
}
type Upload = {
  id: string
  file: File
  kind: string
  state: 'queued' | 'sending' | 'saved' | 'duplicate' | 'cancelled' | 'failed' | 'invalid'
  reason?: string
  revision?: number
  sourceId?: string
}
type UploadResult = { source_id: string; revision: number; duplicate: boolean }
function queueItem(file: File, kind: string): Upload {
  const reason = !file.size
    ? '文件为空'
    : file.size > limit
      ? '超过 25 MiB，请拆分后重传'
      : !accepted.some((ext) => file.name.toLowerCase().endsWith(ext))
        ? '不支持此文件格式'
        : ''
  return { id: crypto.randomUUID(), file, kind, state: reason ? 'invalid' : 'queued', reason }
}
async function upload(
  base: string,
  job: Upload,
  revision: number,
  signal: AbortSignal,
): Promise<UploadResult> {
  const response = await fetch(base, {
    method: 'POST',
    signal,
    credentials: 'same-origin',
    cache: 'no-store',
    headers: {
      ...accountHeader(),
      'X-Workbench': 'v2',
      'X-Command-Id': job.id,
      'X-Expected-Revision': String(revision),
      'X-File-Name': encodeURIComponent(job.file.name),
      'X-Source-Kind': job.kind,
      'Content-Type': 'application/octet-stream',
    },
    body: job.file,
  })
  const result = await response.json().catch(() => null)
  if (!response.ok || !result?.source_id || !Number.isSafeInteger(result.revision))
    throw new ApiError(response.status, result?.message ?? '未能确认上传结果，请重试。')
  return result
}

export function LiveSources(props: Props) {
  return (
    <SourceBrowser
      key={props.project.id + ':' + props.project.role + ':' + props.project.archived}
      {...props}
    />
  )
}
function SourceBrowser({ project, pack, sources, candidates, refresh, initial, uploadType, onFact }: Props) {
  const base = '/v2/projects/' + encodeURIComponent(project.id) + '/sources'
  const editable = writable(project)
  const [selected, select] = useState(initial?.source_id ?? '')
  const [target, locate] = useState(initial?.anchor_id)
  const [reading, read] = useState(!!initial?.source_id)
  const [query, search] = useState('')
  const [kind, setKind] = useState('client')
  const [jobs, setJobs] = useState<Upload[]>([])
  const [notice, notify] = useState('')
  const [drop, drag] = useState(false)
  const picker = useRef<HTMLInputElement>(null)
  const active = useRef<{ id: string; ctrl: AbortController } | null>(null)
  const revision = useRef(project.revision)
  const mounted = useRef(false)
  const dragCount = useRef(0)
  const current = sources.find((s) => s.source_id === selected) ?? (!selected ? sources[0] : undefined)
  const newest = sources.filter((s) => s.name === current?.name).sort((a, b) => b.version - a.version)[0]
  const historical = current && newest?.version > current.version
  const matches = sources.filter((s) =>
    (s.name + ' ' + kinds[s.kind]).toLowerCase().includes(query.trim().toLowerCase()),
  )
  const counts = new Map<string, number>()
  for (const c of candidates) counts.set(c.source_id, (counts.get(c.source_id) ?? 0) + 1)
  function inspect(source: string, anchor?: string) {
    select(source)
    locate(anchor)
    read(true)
  }
  useEffect(() => {
    setKind(uploadType?.kind ?? 'client')
  }, [uploadType])
  useEffect(() => {
    if (initial?.source_id) inspect(initial.source_id, initial.anchor_id)
  }, [initial])
  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
      active.current?.ctrl.abort()
    }
  }, [])
  useEffect(() => {
    revision.current = Math.max(revision.current, project.revision)
  }, [project.revision])

  function patch(id: string, changes: Partial<Upload>) {
    setJobs((prev) => prev.map((job) => (job.id === id ? { ...job, ...changes } : job)))
  }
  function enqueue(files: FileList | null) {
    if (!editable || !files?.length) return
    const batch = Array.from(files, (f) => queueItem(f, kind))
    setJobs((prev) => [...prev, ...batch])
    read(false)
  }
  async function reload() {
    try {
      const fresh = await refresh()
      if (!mounted.current || fresh.id !== project.id) return
      revision.current = Math.max(revision.current, fresh.revision)
      notify('')
    } catch (e) {
      if (mounted.current) notify('资料列表未刷新。' + message(e))
    }
  }
  // Serialize writes against the project revision. A lost response is retried with the
  // original command and revision. A confirmed conflict requires a new command.
  useEffect(() => {
    if (active.current || !editable) return
    const job = jobs.find((j) => j.state === 'queued')
    if (!job) return
    const ctrl = new AbortController()
    active.current = { id: job.id, ctrl }
    const rev = job.revision ?? revision.current
    patch(job.id, { state: 'sending', revision: rev })
    async function send(item: Upload) {
      let changes: Partial<Upload>
      try {
        const result = await upload(base, item, rev, ctrl.signal)
        if (!mounted.current) return
        revision.current = Math.max(revision.current, result.revision)
        changes = { state: result.duplicate ? 'duplicate' : 'saved', sourceId: result.source_id }
        await reload()
        if (
          mounted.current &&
          (!selected ||
            uploadType?.kind === item.kind ||
            (selected === current?.source_id && item.file.name === current?.name))
        ) {
          select((prev) => (prev === selected ? result.source_id : prev))
        }
      } catch (e) {
        if (!mounted.current) return
        if (ctrl.signal.aborted) {
          changes = { state: 'cancelled', reason: '已停止传输，请核对入库结果' }
          await reload()
        } else {
          changes = { state: 'failed', reason: message(e) }
          if (e instanceof ApiError && e.status === 409) {
            changes.revision = undefined
            await reload()
          }
        }
      } finally {
        active.current = null
      }
      if (mounted.current) patch(item.id, changes)
    }
    void send(job)
  }, [jobs, editable])

  const activeCount = jobs.filter((j) => j.state === 'queued' || j.state === 'sending').length
  const complete = jobs.length - activeCount
  const stateText = {
    queued: '排队中',
    sending: '正在上传与解析',
    duplicate: '已存在',
    saved: '已入库',
    cancelled: '已取消',
    failed: '上传失败',
    invalid: '未上传',
  }
  return (
    <section
      className={'ls-root' + (drop ? ' ls-drop' : '')}
      aria-label="项目材料"
      onDragOver={(e) => {
        if (e.dataTransfer.types.includes('Files')) {
          e.preventDefault()
          e.dataTransfer.dropEffect = editable ? 'copy' : 'none'
        }
      }}
      onDragEnter={(e) => {
        if (editable && e.dataTransfer.types.includes('Files')) {
          e.preventDefault()
          dragCount.current++
          drag(true)
        }
      }}
      onDragLeave={() => {
        if (--dragCount.current <= 0) {
          drag(false)
          dragCount.current = 0
        }
      }}
      onDrop={(e) => {
        e.preventDefault()
        drag(false)
        dragCount.current = 0
        enqueue(e.dataTransfer.files)
      }}
    >
      <div className="ls-head ls-flex">
        <h3>项目材料</h3>
        {editable && (
          <>
            <select value={kind} onChange={(e) => setKind(e.target.value)} aria-label="资料类型">
              {Object.entries(kinds).map(([key, label]) => (
                <option key={key} value={key}>
                  {label}
                </option>
              ))}
            </select>
            <button className="primary" onClick={() => picker.current?.click()}>
              <Upload />
              上传材料
            </button>
            <input
              hidden
              ref={picker}
              type="file"
              aria-label="选择文件"
              accept={accepted.join(',')}
              multiple
              onChange={(e) => {
                enqueue(e.target.files)
                e.target.value = ''
              }}
            />
          </>
        )}
      </div>
      {drop && <div className="ls-target">松开上传至「{kinds[kind]}」</div>}
      {notice && (
        <div role="alert" className="ls-notice">
          {notice}
          <button onClick={reload}>刷新列表</button>
        </div>
      )}
      {!!jobs.length && (
        <div className="ls-queue">
          <div className="ls-flex">
            <strong aria-live="polite">
              已处理 {complete} / {jobs.length}
            </strong>
            <progress value={complete} max={jobs.length} aria-label="文件进度" />
            <button
              disabled={!complete}
              onClick={() => setJobs((prev) => prev.filter((x) => ['queued', 'sending'].includes(x.state)))}
            >
              清理记录
            </button>
          </div>
          <div className="ls-jobs">
            {jobs.map((job) => (
              <div key={job.id} className="ls-flex ls-job">
                <span title={job.file.name}>{job.file.name}</span>
                <small>
                  {kinds[job.kind]} · {size(job.file.size)}
                </small>
                <span className={job.state === 'failed' || job.state === 'invalid' ? 'ls-warn' : ''}>
                  {job.reason || stateText[job.state]}
                </span>
                {job.state === 'sending' || job.state === 'queued' ? (
                  <button
                    onClick={() => {
                      if (active.current?.id === job.id) active.current.ctrl.abort()
                      else patch(job.id, { state: 'cancelled' })
                    }}
                  >
                    取消
                  </button>
                ) : job.state === 'cancelled' || job.state === 'failed' ? (
                  <button
                    onClick={() => {
                      const retry =
                        job.revision === undefined
                          ? queueItem(job.file, job.kind)
                          : { ...job, state: 'queued' as const, reason: '' }
                      patch(job.id, retry)
                    }}
                  >
                    重试
                  </button>
                ) : job.sourceId ? (
                  <button
                    onClick={() => {
                      search('')
                      inspect(job.sourceId!)
                    }}
                  >
                    查看
                  </button>
                ) : null}
              </div>
            ))}
          </div>
        </div>
      )}
      {!sources.length ? (
        <div className="ls-empty">
          <FolderOpen />
          <h3>还没有材料</h3>
          {editable ? (
            <>
              <p>可拖入多份任务书、规划条件或设计资料。</p>
              <small>TXT、MD、PDF、DOCX、XLSX 或静态图片，每份最多 25 MiB。</small>
            </>
          ) : (
            <p>项目编写人员上传后即可查阅。</p>
          )}
        </div>
      ) : (
        <div className="ls-browser" data-reader={reading}>
          <div className="ls-list">
            <div className="ls-search ls-flex">
              <Search />
              <input
                aria-label="搜索材料"
                type="search"
                placeholder="搜索资料名称"
                value={query}
                onChange={(e) => search(e.target.value)}
              />
            </div>
            {!matches.length && <button onClick={() => search('')}>没有匹配项，清空搜索</button>}
            {matches.map((s) => (
              <button
                key={s.source_id}
                className="ls-asset"
                aria-current={s.source_id === current?.source_id}
                onClick={() => inspect(s.source_id)}
              >
                <FileText />
                <span>
                  <strong>{s.name}</strong>
                  <small>
                    {kinds[s.kind] ?? s.kind} · v{s.version} · {counts.get(s.source_id) ?? 0} 项取值
                  </small>
                  {!!s.warnings?.length && (
                    <small className="ls-warn">有 {s.warnings.length} 条解析提示</small>
                  )}
                </span>
              </button>
            ))}
          </div>
          <div className="ls-document">
            <button className="ls-back" onClick={() => read(false)}>
              <ArrowLeft />
              材料列表
            </button>
            {historical && (
              <div className="ls-notice">
                此为历史版本，仅供查阅。
                <button onClick={() => inspect(newest.source_id)}>切换至 v{newest.version}</button>
              </div>
            )}
            {current ? (
              <SourceDocument
                key={current.source_id}
                source={current}
                project={project}
                pack={pack}
                refresh={refresh}
                url={base + '/' + encodeURIComponent(current.source_id)}
                target={target}
                onFact={onFact}
                candidates={candidates.filter((c) => c.source_id === current.source_id)}
                editable={editable && !historical}
              />
            ) : (
              <div className="ls-empty">
                <Archive />
                <p>未找到对应版本，请从列表重新选择。</p>
              </div>
            )}
          </div>
        </div>
      )}
    </section>
  )
}

function highlight(text: string, candidates: Candidate[]) {
  // Python returns Unicode character positions. JS string slices would count surrogate pairs twice.
  const chars = Array.from(text)
  const fragments: ReactNode[] = []
  const matched: Candidate[] = []
  let cursor = 0
  for (const c of candidates.slice().sort((a, b) => a.start - b.start)) {
    if (
      c.start < cursor ||
      c.end <= c.start ||
      c.end > chars.length ||
      chars.slice(c.start, c.end).join('') !== c.raw
    )
      continue
    matched.push(c)
    fragments.push(chars.slice(cursor, c.start).join(''), <mark key={c.candidate_id}>{c.raw}</mark>)
    cursor = c.end
  }
  fragments.push(chars.slice(cursor).join(''))
  return { fragments, matched }
}

function selectedText(anchor: Anchor, selection: Anchor | undefined, fallback: ReactNode) {
  if (
    selection?.parent_id !== anchor.id ||
    selection.origin_start === undefined ||
    selection.origin_end === undefined
  )
    return fallback
  const chars = Array.from(anchor.text)
  const { origin_start: start, origin_end: end } = selection
  if (chars.slice(start, end).join('') !== selection.text) return fallback
  return (
    <>
      {chars.slice(0, start).join('')}
      <mark data-manual>{selection.text}</mark>
      {chars.slice(end).join('')}
    </>
  )
}

function SourceDocument({
  project,
  pack,
  refresh,
  source,
  target,
  url,
  candidates,
  editable,
  onFact,
}: {
  project: Project
  pack?: Industry
  refresh: Props['refresh']
  source: Asset
  target?: string
  url: string
  candidates: Candidate[]
  editable: boolean
  onFact: Props['onFact']
}) {
  const [annotating, annotate] = useState<Anchor>()
  const [selection, selectText] = useState<Anchor>()
  const [anchors, setAnchors] = useState<Anchor[]>([])
  const [error, warn] = useState('')
  const [retry, attempt] = useState(0)
  const [loading, wait] = useState(true)
  const [query, search] = useState('')
  const [filter, show] = useState('all')
  const [offset, jump] = useState(0)
  const [downloadError, report] = useState('')
  const [saving, save] = useState(false)
  const download = useRef<AbortController | null>(null)
  const reader = useRef<HTMLDivElement>(null)
  const perPage = 8
  useEffect(() => {
    const request = new AbortController()
    wait(true)
    warn('')
    api<{ anchors: Anchor[] }>(url, undefined, 'GET', request.signal)
      .then((result) => {
        if (!request.signal.aborted) setAnchors(result.anchors)
      })
      .catch((e) => {
        if (!request.signal.aborted) warn(message(e))
      })
      .finally(() => {
        if (!request.signal.aborted) wait(false)
      })
    return () => {
      request.abort()
      download.current?.abort()
    }
  }, [url, retry])
  useEffect(() => {
    selectText(undefined)
    if (!target || !anchors.length) return
    show('all')
    search('')
    const index = anchors.findIndex((a) => a.id === target)
    jump(Math.max(0, index))
  }, [anchors, target])
  useEffect(() => {
    reader.current?.scrollTo(0, 0)
  }, [offset, query, filter])
  async function getFile() {
    if (download.current) return
    const ctrl = new AbortController()
    download.current = ctrl
    save(true)
    report('')
    try {
      const response = await fetch(url + '/file', {
        signal: ctrl.signal,
        credentials: 'same-origin',
        cache: 'no-store',
        headers: { ...accountHeader(), 'X-Workbench': 'v2' },
      })
      if (!response.ok) throw new ApiError(response.status, '原件下载失败，请检查项目权限后重试。')
      const file = await response.blob()
      if (ctrl.signal.aborted) return
      const href = URL.createObjectURL(file)
      const link = document.createElement('a')
      link.href = href
      link.download = source.name
      link.click()
      setTimeout(() => URL.revokeObjectURL(href), 30000)
    } catch (e) {
      if (!ctrl.signal.aborted) report(message(e))
    } finally {
      if (!ctrl.signal.aborted) save(false)
      download.current = null
    }
  }
  const byAnchor = new Map<string, Candidate[]>()
  for (const candidate of candidates) {
    if (!byAnchor.has(candidate.anchor_id)) byAnchor.set(candidate.anchor_id, [])
    byAnchor.get(candidate.anchor_id)!.push(candidate)
  }
  const term = query.trim().toLowerCase()
  const filtered = anchors.filter(
    (a) =>
      (filter === 'all' || (filter === 'manual' ? a.manual : byAnchor.has(a.id))) &&
      (!term || (a.label + ' ' + a.text).toLowerCase().includes(term)),
  )
  const page = filtered.slice(offset, offset + perPage)
  return (
    <>
      {annotating && (
        <ManualEvidenceDialog
          project={project}
          pack={pack}
          url={url}
          anchor={annotating}
          source={source}
          editable={editable && source.kind === 'client'}
          refresh={refresh}
          close={() => annotate(undefined)}
          saved={(anchor, candidate) => {
            annotate(undefined)
            setAnchors((prev) => (prev.some((a) => a.id === anchor.id) ? prev : [...prev, anchor]))
            onFact(candidate)
          }}
        />
      )}
      <div className="ls-flex ls-title">
        <div>
          <h4>{source.name}</h4>
          <small>
            {kinds[source.kind] ?? source.kind} · v{source.version} · {size(source.size)}
          </small>
        </div>
        <button className="secondary" onClick={getFile} disabled={saving}>
          <Download />
          {saving ? '下载中…' : '下载原件'}
        </button>
      </div>
      {downloadError && <p role="alert">{downloadError}</p>}
      {!!source.warnings?.length && (
        <details className="ls-notice" open={source.warnings.length === 1}>
          <summary>{source.warnings.length} 条解析提示</summary>
          {source.warnings.map((warning, i) => (
            <p key={i}>{warning}</p>
          ))}
        </details>
      )}
      {loading ? (
        <p role="status">正在读取原文…</p>
      ) : error ? (
        <p role="alert">
          {error}
          <button onClick={() => attempt((n) => n + 1)}>重新加载</button>
        </p>
      ) : (
        <>
          <div className="ls-flex ls-controls">
            <div className="ls-search ls-flex">
              <Search />
              <input
                type="search"
                aria-label="搜索原文"
                value={query}
                onChange={(e) => {
                  search(e.target.value)
                  jump(0)
                }}
                placeholder="查页码、表行或原文"
              />
            </div>
            <select
              value={filter}
              aria-label="筛选原文"
              onChange={(e) => {
                show(e.target.value)
                jump(0)
              }}
            >
              <option value="all">全部原文</option>
              <option value="values">有候选值</option>
              <option value="manual">待人工核对</option>
            </select>
            <div className="ls-flex ls-paging">
              <small>
                {filtered.length ? offset + 1 + '–' + (offset + page.length) : '0'} / {filtered.length}
              </small>
              <button
                aria-label="上一组"
                disabled={offset === 0}
                onClick={() => jump(Math.max(0, offset - perPage))}
              >
                <ChevronLeft />
              </button>
              <button
                aria-label="下一组"
                disabled={offset + perPage >= filtered.length}
                onClick={() => jump(offset + perPage)}
              >
                <ChevronRight />
              </button>
            </div>
          </div>
          {target && !anchors.some((a) => a.id === target) && (
            <p role="alert">对应位置已失效，请核对资料版本。</p>
          )}
          <div className="ls-pages" ref={reader}>
            {!page.length && (
              <div className="ls-empty">
                未找到对应内容
                <button
                  onClick={() => {
                    show('all')
                    search('')
                    jump(0)
                  }}
                >
                  <X />
                  清空筛选
                </button>
              </div>
            )}
            {page.map((anchor) => {
              const candidatesHere = byAnchor.get(anchor.id) ?? []
              const { fragments, matched: values } = highlight(anchor.text, candidatesHere)
              return (
                <section
                  className="ls-anchor"
                  key={anchor.id}
                  data-target={anchor.id === (selection?.parent_id ?? target)}
                >
                  <div className="ls-flex ls-label">
                    <b>{anchor.label}</b>
                    {anchor.manual && <span className="ls-warn">请对照原件手工核对</span>}
                    {anchor.manual_entry && !anchor.page && anchor.parent_id ? (
                      <button
                        className="lme-trigger"
                        onClick={() => {
                          show('all')
                          search('')
                          selectText(anchor)
                          jump(
                            Math.max(
                              0,
                              anchors.findIndex((a) => a.id === anchor.parent_id),
                            ),
                          )
                        }}
                      >
                        定位原文
                      </button>
                    ) : anchor.page ||
                      (editable && source.kind === 'client' && pack && !anchor.manual_entry) ? (
                      <button className="lme-trigger" onClick={() => annotate(anchor)}>
                        {anchor.manual_entry
                          ? '查看圈选'
                          : !editable || source.kind !== 'client' || !pack
                            ? '查看页图'
                            : anchor.page
                              ? '框选录入'
                              : '摘录取值'}
                      </button>
                    ) : null}
                    {anchor.header_anchor && (
                      <button
                        onClick={() => {
                          show('all')
                          search('')
                          jump(
                            Math.max(
                              0,
                              anchors.findIndex((a) => a.id === anchor.header_anchor),
                            ),
                          )
                        }}
                      >
                        查看表头
                      </button>
                    )}
                  </div>
                  <div className="ls-text">{selectedText(anchor, selection, fragments)}</div>
                  {values.length !== candidatesHere.length && (
                    <p className="ls-warn">部分取值无法定位，请下载原件核对。</p>
                  )}
                  {!anchor.manual && !!values.length && (
                    <div className="ls-candidates">
                      {values.map((c) => {
                        const field = fields[c.field] ?? c.field
                        const value =
                          c.value.toLocaleString('zh-CN', { maximumFractionDigits: 8 }) + ' ' + c.unit
                        const detail = c as Candidate & {
                          cell?: string
                          object?: string
                          assumed?: boolean
                          alternative?: boolean
                        }
                        const label = [
                          detail.object,
                          field + ' ' + value,
                          detail.cell,
                          detail.assumed ? '假设' : '',
                          detail.alternative ? '比选' : '',
                        ]
                          .filter(Boolean)
                          .join(' · ')
                        return editable && source.kind === 'client' ? (
                          <button key={c.candidate_id} onClick={() => onFact(c)} title={'核对' + label}>
                            {label}
                            <ArrowUpRight />
                          </button>
                        ) : (
                          <span key={c.candidate_id}>{label}</span>
                        )
                      })}
                    </div>
                  )}
                </section>
              )
            })}
          </div>
        </>
      )}
    </>
  )
}
