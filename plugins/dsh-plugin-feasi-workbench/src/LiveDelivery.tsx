import { useEffect, useRef, useState, type FormEvent } from 'react'
import type { JSONContent } from '@tiptap/core'
import { ArrowUpRight, Download, FileText, Upload, X } from 'lucide-react'
import { accountHeader, api, ApiError, type Artifact, type Feedback, type Workspace } from './api'
import './livedelivery.css'

type Props = {
  data: Workspace
  refresh: () => Promise<Workspace>
  jump: (sid: string, block?: string) => void
  showIssues: () => void
  onSource?: (source: string, anchor?: string) => void
}
type Kind = Artifact['kind']
type Decision = NonNullable<Feedback['decision']>
const names = { review: '审阅稿', request: '提资单', brief: '审校简报', final: '正式稿' }
const signs = {
  complete: '提交全书复核',
  review: '专业复核',
  'withdraw-review': '撤回复核',
  approve: '批准正式稿',
  revoke: '撤销批准',
}
const decisions = { resolved: '已处理', dismissed: '不采纳', reopened: '重新打开' }
type Sign = keyof typeof signs
type Panel =
  | { type: 'export'; kind: Kind }
  | { type: 'sign'; action: Sign }
  | { type: 'receive'; file: Artifact }
  | { type: 'decide'; comment: Feedback }
type ReturnResult = {
  added: number
  duplicates: number
  manual: number
  body_changed: boolean
  tracked_changes: boolean
}
type Publication = Pick<Artifact, 'kind' | 'sha256' | 'export_id'>
type Coverage = {
  id: string
  source_id: string
  anchor_id: string
  section: string
  object: string
  outcome: string
}
type Request = { route: string; body: Record<string, unknown>; upload?: File; notice: string }
type Current = Workspace &
  Required<{ draft: NonNullable<Workspace['draft']>; audit: NonNullable<Workspace['audit']> }>
const errorText = (e: unknown) => (e instanceof ApiError ? e.message : '连接中断，请核对最新记录后重试。')
const closed = (comment: Feedback) => comment.decision === 'resolved' || comment.decision === 'dismissed'
const report = (file: Artifact) => file.kind === 'review' || file.kind === 'final'
const fileLabel = (file: Artifact) =>
  names[file.kind] + ' · 稿件 v' + file.draft_version + ' · ' + file.published_at
const itemText = (v: Feedback) => v.text || '无可读取的批注文字'
const feedbackLabel = (v: Feedback) =>
  v.decision ? decisions[v.decision] : v.status === 'manual' ? '待人工定位' : '待处理'
const uploadLimit = 25 * 1024 * 1024

async function hash(blob: Blob) {
  const sha = await crypto.subtle.digest('SHA-256', await blob.arrayBuffer())
  return Array.from(new Uint8Array(sha), (v) => v.toString(16).padStart(2, '0')).join('')
}

async function saveFile(base: string, file: Publication, version: number, signal: AbortSignal) {
  const response = await fetch(base + 'exports/' + encodeURIComponent(file.export_id) + '/file', {
    signal,
    cache: 'no-store',
    credentials: 'same-origin',
    headers: { ...accountHeader(), 'X-Workbench': 'v2' },
  })
  if (!response.ok)
    throw new ApiError(
      response.status,
      (await response.json().catch(() => null))?.message || '文件暂不可用。',
    )
  const blob = await response.blob()
  if (!blob.size || (await hash(blob)) !== file.sha256)
    throw new ApiError(409, '文件校验未通过，请重新导出。')
  if (signal.aborted) return
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = names[file.kind] + '-v' + version + '.docx'
  document.body.append(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(url), 30000)
}

function LayoutPreview({ base, file, close }: { base: string; file: Artifact; close: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [status, report] = useState('正在生成版式预览…'),
    [pdf, view] = useState('')
  useEffect(() => {
    dialog.current?.showModal()
    const ctrl = new AbortController()
    let src = ''
    async function open() {
      try {
        const res = await fetch(base + 'exports/' + file.export_id + '/preview', {
          cache: 'no-store',
          headers: accountHeader(),
          signal: ctrl.signal,
        })
        if (!res.ok) throw new Error((await res.json()).message)
        const meta = JSON.parse(decodeURIComponent(res.headers.get('X-Layout') ?? ''))
        const blob = await res.blob()
        if (meta.docx_sha256 !== file.sha256 || (await hash(blob)) !== meta.pdf_sha256)
          throw new Error('文件已变化，请重新出件。')
        if (ctrl.signal.aborted) return
        src = URL.createObjectURL(blob)
        view(src)
        report(
          meta.pages +
            ' 页 · ' +
            meta.renderer.split(' ').slice(0, 2).join(' ') +
            ' · ' +
            meta.fonts.join('、') +
            ' ' +
            meta.warnings.join('，'),
        )
      } catch (e) {
        if (!ctrl.signal.aborted) report(e instanceof Error ? e.message : '预览失败，请重试')
      }
    }
    void open()
    return () => {
      ctrl.abort()
      if (src) URL.revokeObjectURL(src)
    }
  }, [file.export_id, base])
  return (
    <dialog ref={dialog} className="ld-preview" onCancel={close}>
      <div className="ld-row">
        <b>{names[file.kind]} · 版式预览</b>
        {pdf && (
          <a href={pdf} download={names[file.kind] + '-v' + file.draft_version + '.pdf'}>
            保存 PDF
          </a>
        )}
        <button aria-label="关闭版式预览" onClick={close}>
          <X />
        </button>
      </div>
      <p role="status">{status}</p>
      {pdf && <iframe title="PDF 版式" src={pdf} />}
    </dialog>
  )
}
function originalLinks(data: Current) {
  const options = new Map<string, { title: string; source_id: string; anchor_id: string; section: string }>()
  for (const section of data.draft.sections) {
    function visit(node: JSONContent) {
      if (node.type === 'source' && node.attrs?.sourceId && node.attrs.anchorId) {
        const { sourceId, anchorId } = node.attrs
        const asset = data.sources.find((s) => s.source_id === sourceId && s.kind === 'standard')
        if (asset && !data.sources.some((s) => s.name === asset.name && s.version > asset.version)) {
          const title = section.title + ' · ' + asset.name + ' v' + asset.version + ' · ' + anchorId
          options.set(JSON.stringify([section.id, sourceId, anchorId]), {
            title,
            source_id: sourceId,
            anchor_id: anchorId,
            section: section.id,
          })
        }
      }
      node.content?.forEach(visit)
    }
    visit(section.content)
  }
  return [...options.values()]
}

function location(data: Current, comment: Feedback) {
  const target = comment.decision_block || comment.block
  const section = data.draft.sections.find((s) => s.blocks.some((b) => b.id === target))
  return section && target ? { section: section.id, block: target, title: section.title } : undefined
}

function blocked(data: Current, panel: Panel) {
  const { audit, draft, confirmed, current } = data
  if (panel.type === 'export') {
    const final = panel.kind === 'final'
    const reasons = final ? audit.final_blockers : audit.review_blockers
    if (!reasons.length) return ''
    const causes = audit.issues.filter((i) => i.stages.includes(final ? 'final' : 'review'))
    if (causes.length) return causes[0].message
    if (!current) return '项目数据有变化，请先更新底账。'
    if (!final) return '请核对稿件与底账版本。'
    if (!confirmed) return '请先在项目事实确认本版。'
    if (audit.pending) return '请先处理未结事项。'
    if (!audit.review) return '请先完成专业复核。'
    if (!audit.approval) return '请先由批准人签署。'
    return '本稿尚未通过正式稿检查。'
  }
  if (panel.type !== 'sign' || panel.action === 'revoke' || panel.action === 'withdraw-review') return ''
  if (!confirmed || !current) return '请先在项目事实确认本版。'
  if (audit.review_blockers.length) return '请先处理稿件或底账版本问题。'
  if (audit.pending) return '还有 ' + audit.pending + ' 项待处理。'
  if (panel.action === 'complete') {
    const problem = audit.issues.find((i) => !['INCOMPLETE_SECTION', 'COVERAGE_UNREVIEWED'].includes(i.code))
    return problem ? problem.message : ''
  }
  if (draft.sections.some((s) => s.maturity !== 'FULL' || s.status !== 'ready')) return '编写人尚未提交全书。'
  if (
    panel.action === 'approve' &&
    (!audit.review || audit.final_blockers.some((c) => c !== 'SIGNOFF_REQUIRED'))
  )
    return '请先完成专业复核，处理正式稿阻断项。'
  return ''
}

function Confirm({
  data,
  panel,
  busy,
  message,
  close,
  submit,
  showIssues,
  onSource,
}: {
  data: Current
  panel: Panel
  busy: boolean
  message: string
  close: () => void
  submit: (payload: Request) => void
  showIssues: Props['showIssues']
  onSource: Props['onSource']
}) {
  const { draft, audit, files, user } = data
  const [reason, explain] = useState('')
  const [items, change] = useState<Coverage[]>([])
  const [none, exempt] = useState(false)
  const [target, choose] = useState(panel.type === 'receive' ? panel.file.export_id : '')
  const [upload, attach] = useState<File>()
  const comment = panel.type === 'decide' ? panel.comment : undefined
  const linked = comment && location(data, comment)
  const [decision, decide] = useState<Decision>(comment && closed(comment) ? 'reopened' : 'resolved')
  const [section, setSection] = useState(linked?.section ?? '')
  const [block, setBlock] = useState(linked?.block ?? '')
  const dialog = useRef<HTMLDialogElement>(null)
  const anchor = useRef<HTMLSpanElement>(null)
  const heading =
    panel.type === 'export'
      ? '导出' + names[panel.kind]
      : panel.type === 'sign'
        ? signs[panel.action]
        : panel.type === 'receive'
          ? '导入批注'
          : '处理批注'
  const reviewing = panel.type === 'sign' && panel.action === 'review'
  const denied = blocked(data, panel)
  const sources = reviewing ? originalLinks(data) : []
  const stamped = { draft_sha256: draft.sha256, audit_sha256: audit.sha256 }
  const invalidFile = upload && (!/\.docx$/i.test(upload.name) || !upload.size || upload.size > uploadLimit)
  const disabled =
    busy ||
    !!denied ||
    ((panel.type === 'decide' || panel.type === 'sign') && !reason.trim()) ||
    (reviewing &&
      !none &&
      (!items.length ||
        items.some(
          (r) => !r.id.trim() || !r.object.trim() || !r.source_id || !['符合', '不适用'].includes(r.outcome),
        ))) ||
    (panel.type === 'receive' && (!target || !upload || invalidFile)) ||
    (panel.type === 'decide' && decision === 'resolved' && !block)
  function patch(i: number, fields: Partial<Coverage>) {
    change((prev) => prev.map((r, n) => (i === n ? { ...r, ...fields } : r)))
  }
  useEffect(() => {
    const el = dialog.current
    const spot = anchor.current
    if (!el || !spot) return
    el.showModal()
    const observer = new ResizeObserver(() => {
      if (!spot.getClientRects().length) close()
    })
    observer.observe(spot)
    return () => {
      observer.disconnect()
      el.close()
    }
  }, [])
  function send(e: FormEvent) {
    e.preventDefault()
    if (disabled) return
    if (panel.type === 'export')
      submit({
        route: 'exports',
        body: { ...stamped, kind: panel.kind },
        notice: names[panel.kind] + '已生成。',
      })
    if (panel.type === 'sign')
      submit({
        route: 'audit',
        body: {
          ...stamped,
          action: panel.action,
          reason: reason.trim(),
          ...(reviewing ? { items: none ? [] : items, no_applicable: none } : {}),
        },
        notice: signs[panel.action] + '已登记。',
      })
    if (panel.type === 'receive' && upload)
      submit({ route: 'exports/' + encodeURIComponent(target) + '/feedback', body: {}, upload, notice: '' })
    if (panel.type === 'decide')
      submit({
        route: 'feedback',
        body: {
          fingerprint: panel.comment.fingerprint,
          draft_sha256: draft.sha256,
          decision,
          note: reason.trim(),
          ...(block && decision === 'resolved' ? { block_id: block } : {}),
        },
        notice: '批注处理已记录。',
      })
  }
  return (
    <>
      <span ref={anchor} className="ld-anchor" />
      <dialog
        className="ld-dialog"
        aria-label={heading}
        ref={dialog}
        onCancel={(e) => {
          e.preventDefault()
          if (!busy) close()
        }}
      >
        <form onSubmit={send}>
          <div className="ld-row ld-head">
            <h3>{heading}</h3>
            <button type="button" aria-label="关闭" onClick={close} disabled={busy}>
              <X />
            </button>
          </div>
          <small>
            {data.project.name} · 底账 v{draft.ledger_version} · 稿件 v{draft.version}
          </small>
          {denied ? (
            <div className="ld-warning">
              {denied}{' '}
              <button
                type="button"
                onClick={() => {
                  close()
                  showIssues()
                }}
              >
                查看检查结果
              </button>
            </div>
          ) : (
            <>
              {panel.type === 'export' && (
                <p>
                  {panel.kind === 'review'
                    ? '审阅稿含审阅标记和待核问题，仅供沟通。'
                    : panel.kind === 'brief'
                      ? '汇总本版审校结果与待核问题。'
                      : panel.kind === 'request'
                        ? '按本版缺口生成提资单。'
                        : '采用本版已批准的正文，下载时再次核验批准状态。'}
                  {panel.kind !== 'final' && audit.issues.length
                    ? '本稿有 ' + audit.issues.length + ' 项检查提示。'
                    : ''}
                </p>
              )}
              {panel.type === 'sign' && (
                <p>
                  当前签署人 · {user}。
                  {panel.action === 'approve'
                    ? '批准后可生成本版正式稿。'
                    : panel.action === 'revoke'
                      ? '撤销后，原正式稿将不可再次下载。'
                      : panel.action === 'withdraw-review'
                        ? '撤回后，本稿需重新复核和批准。'
                        : panel.action === 'complete'
                          ? '提交后生成新的稿件版本，交由独立人员复核。'
                          : '请逐条核定适用性与正文依据。'}
                </p>
              )}
              {reviewing && (
                <div className="ld-coverage">
                  {!none &&
                    items.map((r, i) => (
                      <fieldset key={i}>
                        <legend>条款 {i + 1}</legend>
                        <label>
                          正文中的标准引文
                          <select
                            value={sources.findIndex(
                              (v) =>
                                v.source_id === r.source_id &&
                                v.anchor_id === r.anchor_id &&
                                v.section === r.section,
                            )}
                            onChange={(e) => {
                              const source = sources[Number(e.target.value)]
                              if (source)
                                patch(i, {
                                  source_id: source.source_id,
                                  anchor_id: source.anchor_id,
                                  section: source.section,
                                  outcome: '',
                                })
                            }}
                          >
                            <option value={-1} disabled>
                              请选择引文
                            </option>
                            {sources.map((s, n) => (
                              <option key={n} value={n}>
                                {s.title}
                              </option>
                            ))}
                          </select>
                        </label>
                        {onSource && r.source_id && (
                          <button
                            type="button"
                            className="ld-link"
                            onClick={() => {
                              close()
                              onSource(r.source_id, r.anchor_id)
                            }}
                          >
                            查看原件
                            <ArrowUpRight />
                          </button>
                        )}
                        <label>
                          标准号与条号
                          <input
                            maxLength={200}
                            value={r.id}
                            onChange={(e) => patch(i, { id: e.target.value })}
                          />
                        </label>
                        <label>
                          核对对象
                          <input
                            maxLength={200}
                            value={r.object}
                            onChange={(e) => patch(i, { object: e.target.value })}
                          />
                        </label>
                        <div className="ld-row">
                          <select
                            aria-label={'条款 ' + (i + 1) + ' 核对结果'}
                            value={r.outcome}
                            onChange={(e) => patch(i, { outcome: e.target.value })}
                          >
                            <option value="">选择核对结果</option>
                            <option>符合</option>
                            <option>不适用</option>
                            <option>不符合</option>
                          </select>
                          <button type="button" onClick={() => change(items.filter((_, n) => n !== i))}>
                            移除
                          </button>
                        </div>
                        {r.outcome === '不符合' && <p className="ld-warning">请先处理不符合项。</p>}
                      </fieldset>
                    ))}
                  {!none &&
                    (sources.length ? (
                      <button
                        className="secondary"
                        type="button"
                        onClick={() =>
                          change([
                            ...items,
                            { source_id: '', anchor_id: '', id: '', section: '', outcome: '', object: '' },
                          ])
                        }
                      >
                        添加适用条款
                      </button>
                    ) : (
                      <p>正文尚无本项目当前版标准引文。如有适用条款，请先在正文补引。</p>
                    ))}
                  {!items.length && (
                    <label>
                      <input type="checkbox" checked={none} onChange={(e) => exempt(e.target.checked)} />{' '}
                      已核对，本项目无适用强条。请在意见中说明理由。
                    </label>
                  )}
                </div>
              )}
              {panel.type === 'receive' && (
                <>
                  <label>
                    客户收到的原稿
                    <select value={target} onChange={(e) => choose(e.target.value)}>
                      {files.filter(report).map((f) => (
                        <option key={f.export_id} value={f.export_id}>
                          {fileLabel(f)}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    选择批注文件
                    <input type="file" accept=".docx" onChange={(e) => attach(e.target.files?.[0])} />
                  </label>
                  {invalidFile ? (
                    <p className="ld-warning">请选择不超过 25 MiB 的非空 DOCX 文件。</p>
                  ) : (
                    <p>批注转为待办，正文与修订不会自动合入。导入后需重新核对签署状态。</p>
                  )}
                </>
              )}
              {comment && (
                <>
                  <p>
                    {comment.author} · {itemText(comment)}
                  </p>
                  {comment.quote && <blockquote>{comment.quote}</blockquote>}
                  {comment.reason && <p className="ld-warning">{comment.reason}</p>}
                  <label>
                    处理方式
                    <select value={decision} onChange={(e) => decide(e.target.value as Decision)}>
                      {(closed(comment) ? ['reopened'] : ['resolved', 'dismissed']).map((v) => (
                        <option key={v} value={v}>
                          {decisions[v as Decision]}
                        </option>
                      ))}
                    </select>
                  </label>
                  {decision === 'resolved' && (
                    <>
                      <label>
                        对应章节
                        <select
                          value={section}
                          onChange={(e) => {
                            setSection(e.target.value)
                            setBlock('')
                          }}
                        >
                          <option value="">选择章节</option>
                          {draft.sections.map((s) => (
                            <option key={s.id} value={s.id}>
                              {s.title}
                            </option>
                          ))}
                        </select>
                      </label>
                      <label>
                        对应段落
                        <select value={block} disabled={!section} onChange={(e) => setBlock(e.target.value)}>
                          <option value="">选择当前稿段落</option>
                          {draft.sections
                            .find((s) => s.id === section)
                            ?.blocks.map((b, n) => (
                              <option key={b.id} value={b.id}>
                                {n + 1} · {b.rendered.slice(0, 95) || '空段落'}
                              </option>
                            ))}
                        </select>
                      </label>
                    </>
                  )}
                </>
              )}
              {(panel.type === 'sign' || comment) && (
                <label>
                  {comment ? '处理说明' : '核对意见'}
                  <textarea
                    required
                    rows={3}
                    maxLength={1200}
                    value={reason}
                    onChange={(e) => explain(e.target.value)}
                  />
                </label>
              )}
            </>
          )}
          {message && <p role="alert">{message}</p>}
          <div className="ld-row ld-end">
            <button className="secondary" type="button" disabled={busy} onClick={close}>
              取消
            </button>
            {!denied && (
              <button className="primary" disabled={disabled}>
                {busy
                  ? '处理中…'
                  : panel.type === 'export'
                    ? '确认导出'
                    : panel.type === 'receive'
                      ? '确认导入'
                      : panel.type === 'sign'
                        ? '确认' + signs[panel.action]
                        : '确认处理'}
              </button>
            )}
          </div>
        </form>
      </dialog>
    </>
  )
}

export function LiveDelivery(props: Props) {
  const { data } = props
  const { draft, audit, project, user } = data
  if (!draft || !audit)
    return (
      <div className="ld-root">
        <h4>报告交付</h4>
        <p>请先发布项目底账，生成稿件后再导出。</p>
      </div>
    )
  return (
    <Delivery
      key={JSON.stringify([project.id, user, project.role, project.archived])}
      {...props}
      data={{ ...data, draft, audit }}
    />
  )
}

function Delivery({ data, refresh, jump, showIssues, onSource }: Props & { data: Current }) {
  const { draft, project, audit, user, files, feedback } = data
  const { role, archived } = project
  const edit = !archived && (role === 'editor' || role === 'owner')
  const exportable = !archived && role !== 'reader'
  const official =
    (edit || (!archived && role === 'approver')) && !!audit.approval && audit.final_blockers.length === 0
  const base = '/v2/projects/' + encodeURIComponent(project.id) + '/'
  const [pdf, preview] = useState<Artifact>()
  const [panel, show] = useState<Panel>()
  const [busy, wait] = useState(false)
  const [notice, notify] = useState(''),
    [error, fail] = useState('')
  const [outdated, flag] = useState(false)
  const [display, setDisplay] = useState('open')
  const active = useRef<AbortController | null>(null)
  const retry = useRef<{ signature: string; id: string } | undefined>(undefined)
  const original = useRef(project.revision)
  const complete = draft.sections.every((s) => s.status === 'ready' && s.maturity === 'FULL')
  const pending = feedback.filter((f) => !closed(f))
  const action: Sign | undefined = archived
    ? undefined
    : edit && !complete
      ? 'complete'
      : role === 'reviewer'
        ? audit.review
          ? audit.review.reviewer === user
            ? 'withdraw-review'
            : undefined
          : 'review'
        : role === 'approver'
          ? audit.approval
            ? audit.approval.approver === user
              ? 'revoke'
              : undefined
            : 'approve'
          : undefined
  function open(value: Panel) {
    original.current = project.revision
    fail('')
    flag(false)
    notify('')
    show(value)
  }
  useEffect(() => () => active.current?.abort(), [])
  useEffect(() => {
    if (panel && !busy && project.revision !== original.current) {
      show(undefined)
      fail('项目已更新，请核对最新版本后重新确认。')
    }
  }, [project.revision, panel, busy])
  async function run(task: (signal: AbortSignal) => Promise<void>) {
    if (active.current) return
    const ctrl = new AbortController()
    active.current = ctrl
    wait(true)
    fail('')
    notify('')
    flag(false)
    try {
      await task(ctrl.signal)
    } catch (e) {
      if (!ctrl.signal.aborted) {
        fail(errorText(e))
        flag(!(e instanceof ApiError) || [401, 403, 409, 410].includes(e.status))
      }
    } finally {
      if (!ctrl.signal.aborted) {
        active.current = null
        wait(false)
      }
    }
  }
  function send({ route, body, upload, notice }: Request) {
    if (!panel || original.current !== project.revision) return
    void run(async (signal) => {
      const signature = JSON.stringify([project.revision, route, body, upload ? await hash(upload) : null])
      if (signal.aborted) return
      if (retry.current?.signature !== signature) retry.current = { signature, id: crypto.randomUUID() }
      const command_id = retry.current.id,
        expected_revision = project.revision
      let result = notice
      let file: Publication | undefined
      if (upload) {
        const resp = await fetch(base + route, {
          method: 'POST',
          signal,
          body: upload,
          credentials: 'same-origin',
          cache: 'no-store',
          headers: {
            ...accountHeader(),
            'X-Workbench': 'v2',
            'X-Command-Id': command_id,
            'X-Expected-Revision': String(expected_revision),
            'Content-Type': 'application/octet-stream',
          },
        })
        const info = await resp.json().catch(() => null)
        if (!resp.ok || !info) throw new ApiError(resp.status, info?.message ?? '未能读取批注文件。')
        const { added, duplicates, manual, body_changed, tracked_changes } = info as ReturnResult
        result =
          '新增 ' +
          added +
          ' 条批注，重复 ' +
          duplicates +
          ' 条，文件中 ' +
          manual +
          ' 条需人工定位。' +
          (body_changed ? '返回稿正文有变化。' : '') +
          (tracked_changes ? '含修订记录。' : '') +
          '未自动改动正文。'
        setDisplay('open')
      } else {
        const response = await api<Publication>(
          base + route,
          { ...body, command_id, expected_revision },
          'POST',
          signal,
        )
        if (route === 'exports') file = response
      }
      if (signal.aborted) return
      show(undefined)
      retry.current = undefined
      notify(result)
      try {
        await refresh()
      } catch {
        throw new ApiError(409, '操作已保存，请刷新查看最新记录。')
      }
      if (file && !signal.aborted) await saveFile(base, file, draft.version, signal)
    })
  }
  const last = files.find(report)
  const summary = archived
    ? '项目已归档'
    : !data.current
      ? '底账待更新'
      : !data.confirmed
        ? '底账待确认'
        : !complete
          ? '待提交全书'
          : !audit.review
            ? '待专业复核'
            : !audit.approval
              ? '待批准'
              : audit.final_blockers.length
                ? '批准状态待复查'
                : '已批准'
  const choose = feedback.filter((f) => display === 'all' || (display === 'open' ? !closed(f) : closed(f)))
  return (
    <div className="ld-root">
      <div className="ld-row ld-title">
        <h4>报告交付</h4>
        <small>
          底账 v{draft.ledger_version} · 稿件 v{draft.version}
        </small>
      </div>
      <div className="ld-row ld-exports">
        {(Object.keys(names) as Kind[]).map((kind) => (
          <button
            key={kind}
            className={kind === 'review' ? 'primary' : 'secondary'}
            title={kind === 'final' && !official ? '正式稿需同版检查通过、专业复核和批准' : undefined}
            disabled={busy || !exportable || (kind === 'final' && !official)}
            onClick={() => open({ type: 'export', kind })}
          >
            <Download />
            导出{names[kind]}
          </button>
        ))}
      </div>
      <div className="ld-row ld-state">
        <strong>{summary}</strong>
        <button className="ld-link" onClick={showIssues}>
          {audit.issues.length ? '查看 ' + audit.issues.length + ' 项检查结果' : '查看检查结果'}
        </button>
        {audit.pending > 0 && <small>{audit.pending} 项待处理</small>}
        {action && (
          <button
            className="secondary ld-action"
            disabled={busy}
            onClick={() => open({ type: 'sign', action })}
          >
            {signs[action]}
          </button>
        )}
      </div>
      {(audit.review || audit.approval) && (
        <details className="ld-summary">
          <summary>本版签署记录</summary>
          {audit.review && (
            <>
              <p>
                专业复核 · {audit.review.reviewer}　{audit.review.reason}
              </p>
              {audit.review.items.map((r, i) => (
                <div className="ld-row" key={i}>
                  <span>
                    {r.object} · {r.id} · {r.outcome}
                  </span>
                  <button className="ld-link" onClick={() => jump(r.section)}>
                    正文
                  </button>
                  {onSource && (
                    <button className="ld-link" onClick={() => onSource(r.source_id, r.anchor_id)}>
                      标准原件
                      <ArrowUpRight />
                    </button>
                  )}
                </div>
              ))}
            </>
          )}
          {audit.approval && (
            <p>
              批准 · {audit.approval.approver}　{audit.approval.reason}
            </p>
          )}
        </details>
      )}
      {notice && <p role="status">{notice}</p>}
      {!panel && error && (
        <div role="alert">
          {error}
          {outdated && (
            <button
              disabled={busy}
              onClick={() =>
                run(async () => {
                  await refresh()
                  notify('项目已刷新。')
                })
              }
            >
              刷新项目
            </button>
          )}
        </div>
      )}
      {!!files.length && (
        <details className="ld-summary" open={files.length < 4}>
          <summary>导出记录 · {files.length}</summary>
          {files.map((file) => {
            const current = file.draft_sha256 === draft.sha256
            const disabled =
              busy ||
              archived ||
              !current ||
              !!(file.kind === 'final' ? audit.final_blockers.length : audit.review_blockers.length)
            return (
              <div className="ld-row ld-file" key={file.export_id}>
                <FileText />
                <div>
                  <b>{names[file.kind]}</b> · 稿件 v{file.draft_version} · 底账 v{file.ledger_version}
                  {!current && <small> · 旧稿</small>}
                  <small title={file.sha256}>
                    {file.published_at} · {file.sha256.slice(0, 10)}
                  </small>
                </div>
                {edit && report(file) && (
                  <button className="ld-link" disabled={busy} onClick={() => open({ type: 'receive', file })}>
                    回收此版批注
                  </button>
                )}
                <button className="ld-link" disabled={disabled} onClick={() => preview(file)}>
                  版式预览
                </button>
                <button
                  className="ld-link"
                  disabled={disabled}
                  onClick={() => run((signal) => saveFile(base, file, file.draft_version, signal))}
                >
                  <Download />
                  下载
                </button>
              </div>
            )
          })}
        </details>
      )}
      {(last || feedback.length > 0) && (
        <div className="ld-feedback">
          <div className="ld-row ld-title">
            <h4>客户批注</h4>
            <small>{pending.length} 条待处理</small>
            {edit && last && (
              <button
                className="secondary ld-action"
                disabled={busy}
                onClick={() => open({ type: 'receive', file: last })}
              >
                <Upload />
                导入批注
              </button>
            )}
          </div>
          {!!feedback.length && (
            <div className="ld-row ld-filter">
              {Object.entries({ open: '待处理', done: '已结', all: '全部' }).map(([k, text]) => (
                <button key={k} aria-pressed={display === k} onClick={() => setDisplay(k)}>
                  {text}
                </button>
              ))}
            </div>
          )}
          {choose.map((comment) => {
            const loc = location(data, comment)
            const file = files.find((f) => f.export_id === comment.export_id)
            return (
              <div className="ld-comment" key={comment.fingerprint}>
                <div className="ld-row">
                  <b>{comment.author}</b>
                  <small>
                    {file && '稿件 v' + file.draft_version + ' · '}
                    {feedbackLabel(comment)}
                  </small>
                  {loc && (
                    <button className="ld-link" onClick={() => jump(loc.section, loc.block)}>
                      {loc.title}
                      {comment.cell ? ' · ' + comment.cell : ''}
                      <ArrowUpRight />
                    </button>
                  )}
                  {edit && (
                    <button
                      className="secondary ld-action"
                      disabled={busy}
                      onClick={() => open({ type: 'decide', comment })}
                    >
                      {closed(comment) ? '重新打开' : '处理批注'}
                    </button>
                  )}
                </div>
                <div>{itemText(comment)}</div>
                {comment.quote && <blockquote>{comment.quote}</blockquote>}
                {comment.reason && <small>{comment.reason}</small>}
                {comment.note && (
                  <p>
                    {comment.decision_actor} · {comment.note}
                  </p>
                )}
              </div>
            )
          })}
        </div>
      )}
      {pdf && <LayoutPreview base={base} file={pdf} close={() => preview(undefined)} />}
      {panel && (
        <Confirm
          data={data}
          panel={panel}
          busy={busy}
          message={error}
          close={() => {
            show(undefined)
            fail('')
          }}
          submit={send}
          showIssues={showIssues}
          onSource={onSource}
        />
      )}
    </div>
  )
}
