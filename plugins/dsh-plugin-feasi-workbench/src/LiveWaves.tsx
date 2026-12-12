import { useEffect, useRef, useState } from 'react'
import { api, ApiError, command, type Workspace, type Issue, type Job } from './api'
import { ChevronRight, ArrowUpRight, RefreshCcw } from 'lucide-react'
import type { JSONContent } from '@tiptap/core'
import { LiveDelivery } from './LiveDelivery'
import { LiveOpinion } from './LiveOpinion'
import './livewaves.css'
type Props = {
  data: Workspace
  refresh: () => Promise<Workspace>
  onMatrix: (field?: string) => void
  jump: (sid: string, block?: string, issue?: Issue) => void
  onSource: (id: string, anchor?: string) => void
  active: boolean
}
type Task = {
  section_id: string
  wave: number
  status: string
  attempts: number
  error: string
  candidate?: JSONContent
  review?: { outcome: string; reason: string }
  recalculated: boolean
}
type Tracked = Job & {
  tasks: Task[]
  events: { seq: number; message: string; section_id?: string }[]
  usage: { requests: number; input_tokens: number; output_tokens: number }
}
const states: Record<string, string> = {
  queued: '排队中',
  waiting: '等待前序',
  running: '进行中',
  completed: '已结束',
  checked: '已检查',
  candidate: '待采纳',
  accepted: '已采纳',
  reviewed: '已复核',
  manual: '待人工',
  blocked: '需处理',
  cancelled: '已取消',
  stale: '已过期',
}
const names = { check: '本地检查', write: '生成建议', blind: '独立复核' }
function running(job?: Tracked) {
  return !!job && ['queued', 'running'].includes(job.status)
}
function text(node: JSONContent, data: Workspace): string {
  if (node.type === 'text') return node.text ?? ''
  if (node.type === 'metric') {
    const key = node.attrs?.field,
      spec = data.pack.fields[key] ?? data.pack.metrics[key]
    return String(data.ledger?.calculation.values[key] ?? '待补') + spec.unit
  }
  if (node.type === 'source') return '〔' + node.attrs?.anchorId + '〕'
  return node.content?.map((n) => text(n, data)).join(node.type === 'doc' ? '\n' : '') ?? ''
}
function errorMessage(e: unknown) {
  return e instanceof ApiError ? e.message : '服务暂时不可用，请检查连接后重试'
}
function WorkQueue({ data, refresh, jump, onMatrix, active }: Props) {
  const [kind, setKind] = useState<Job['kind']>('check'),
    [scope, choose] = useState('full')
  const [job, record] = useState<Tracked>(),
    [id, select] = useState(data.jobs[0]?.id ?? '')
  const [attempt, retry] = useState(0),
    [busy, wait] = useState(false),
    [error, fail] = useState('')
  const project = data.project,
    path = '/v2/projects/' + project.id + '/jobs'
  const writable = ['owner', 'editor'].includes(project.role),
    review = writable || project.role === 'reviewer'
  const draft = data.draft
  const last = useRef('')
  useEffect(() => {
    if (!id || !active) return
    const ctrl = new AbortController()
    let timer = 0
    async function query() {
      try {
        const response = await api<Tracked>(path + '/' + id, undefined, 'GET', ctrl.signal)
        if (ctrl.signal.aborted) return
        record(response)
        if (running(response)) timer = window.setTimeout(() => void query(), 750)
        else if (last.current !== id + response.status) {
          last.current = id + response.status
          await refresh()
        }
      } catch (e) {
        if (!ctrl.signal.aborted) fail(errorMessage(e))
      }
    }
    void query()
    return () => {
      ctrl.abort()
      clearTimeout(timer)
    }
  }, [id, attempt, active, path])
  async function act(op: 'submit' | 'cancel' | 'accept', task?: Task) {
    if (busy || !draft) return
    const submit = op === 'submit'
    if (op === 'accept' && !window.confirm('将所示建议加入当前章节？原有内容将保留。')) return
    wait(true)
    fail('')
    try {
      const body = submit
        ? {
            ...command(project),
            scope: scope === 'pilot' ? 'pilot' : 'full',
            kind,
            section_id: !['full', 'pilot'].includes(scope) ? scope : undefined,
          }
        : { ...command(project), section_id: task?.section_id, draft_version: draft.version }
      const result = await api<{ job_id: string }>(submit ? path : path + '/' + id + '/' + op, body)
      await refresh()
      if (submit) {
        select(result.job_id)
        record(undefined)
      }
      retry((n) => n + 1)
    } catch (e) {
      fail(errorMessage(e))
    } finally {
      wait(false)
    }
  }
  const tasks = job?.id === id ? job.tasks : undefined
  const done = tasks?.filter((t) => !['queued', 'waiting', 'running'].includes(t.status)).length
  return (
    <>
      {!data.confirmed ? (
        <p className="lw-note">
          请先核对项目事实与章节分工。<button onClick={() => onMatrix()}>确认本版</button>
        </p>
      ) : (
        review && (
          <div className="lw-line lw-form">
            <select
              aria-label="任务类型"
              value={kind}
              onChange={(e) => setKind(e.target.value as Job['kind'])}
            >
              {Object.entries(names)
                .filter(([k]) => k !== 'write' || writable)
                .map(([k, n]) => (
                  <option key={k} value={k}>
                    {n}
                  </option>
                ))}
            </select>
            <select aria-label="任务范围" value={scope} onChange={(e) => choose(e.target.value)}>
              <option value="full">全书</option>
              {data.pack.id === 'edu-school' && <option value="pilot">试点章节</option>}
              {data.pack.sections.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.title}
                </option>
              ))}
            </select>
            <button className="primary" onClick={() => void act('submit')} disabled={busy || running(job)}>
              {kind === 'check' ? '开始检查' : kind === 'write' ? '生成建议' : '发起复核'}
            </button>
          </div>
        )
      )}
      {error && (
        <p role="alert">
          {error}
          <button
            onClick={() => {
              fail('')
              retry((x) => x + 1)
              void refresh().catch((e) => fail(errorMessage(e)))
            }}
          >
            重新载入
          </button>
        </p>
      )}
      {data.jobs.length > 0 && (
        <div className="lw-line lw-form">
          <select
            aria-label="历史任务"
            value={id}
            onChange={(e) => {
              record(undefined)
              select(e.target.value)
            }}
          >
            {data.jobs.map((j, i) => (
              <option value={j.id} key={j.id}>
                {data.jobs.length - i} · {names[j.kind]} · 底账 v{j.ledger_version} · {states[j.status]}
              </option>
            ))}
          </select>
          {tasks && job && (
            <strong role="status">
              {states[job.status]}　{done}/{tasks.length}
            </strong>
          )}
          {review && (running(job) || tasks?.some((t) => t.status === 'candidate')) && (
            <button className="secondary" disabled={busy} onClick={() => void act('cancel')}>
              取消任务
            </button>
          )}
        </div>
      )}
      {job && job.draft_sha256 !== draft?.sha256 && (
        <p className="lw-note">任务对应较早的稿件，请核对后重新检查。</p>
      )}
      {[1, 2, 3].map((w) => {
        const rows = data.pack.sections.filter(
          (s) => s.wave === w && (!tasks || tasks.some((t) => t.section_id === s.id)),
        )
        if (!rows.length) return null
        return (
          <section key={w}>
            <h4>第{w}波</h4>
            {rows.map((s) => {
              const task = tasks?.find((t) => t.section_id === s.id)
              const issues = data.audit?.issues.filter((i) => i.section === s.id)
              return (
                <div key={s.id}>
                  <button className="lw-row" onClick={() => jump(s.id)}>
                    {s.title}
                    <span>
                      {task ? states[task.status] : issues?.length ? issues.length + ' 项待核' : '查阅'}
                    </span>
                    <ChevronRight />
                  </button>
                  {task?.error && <p className="lw-problem">{task.error}</p>}
                  {task?.review && (
                    <p>
                      {task.review.outcome}　{task.review.reason}
                    </p>
                  )}
                  {task?.candidate && (
                    <details className="lw-candidate">
                      <summary>核对建议</summary>
                      <div className="lw-pair">
                        <p>
                          {draft?.sections
                            .find((o) => o.id === s.id)
                            ?.blocks.map((b) => b.rendered)
                            .join('\n')}
                        </p>
                        <p>{text(task.candidate, data)}</p>
                      </div>
                      {writable && (
                        <button
                          className="primary"
                          disabled={busy || running(job)}
                          onClick={() => void act('accept', task)}
                        >
                          采纳本节建议
                        </button>
                      )}
                    </details>
                  )}
                </div>
              )
            })}
          </section>
        )
      })}
      {job && (
        <details className="lw-log">
          <summary>任务记录 · {job.usage.requests} 次模型调用</summary>
          {job.events.map((e) => (
            <p key={e.seq}>
              {data.pack.sections.find((s) => s.id === e.section_id)?.title}　{e.message}
            </p>
          ))}
        </details>
      )}
    </>
  )
}
export function LiveWaves(props: Props) {
  const { data, refresh, onMatrix, onSource, jump, active } = props
  const [tab, change] = useState('审校问题'),
    [selected, filter] = useState(''),
    [error, fail] = useState('')
  const audit = data.audit
  const issues = (audit?.issues ?? []).filter((i) => !selected || i.section === selected)
  const links = data.pack.sections
  const grouped = issues.filter((i) => i.code === 'INCOMPLETE_SECTION')
  const detail = issues
    .filter((i) => i.code !== 'INCOMPLETE_SECTION')
    .sort((a, b) => Number(b.severity === 'block') - Number(a.severity === 'block'))
  function locate(i: Issue) {
    if (i.fields.length && ['MISSING_FACT', 'UNPUBLISHED_FACTS', 'ASSUMPTION', 'CONFLICT'].includes(i.code))
      onMatrix(i.fields[0])
    else if (i.section) jump(i.section, i.block ?? undefined, i)
    else if (i.code === 'COVERAGE_UNREVIEWED') change('交付与批注')
    else onMatrix()
  }
  if (!data.draft || !audit)
    return (
      <div className="lw-empty">
        <h3>三波次审校</h3>
        <p>发布首版底账后可核对各节。</p>
        <button className="primary" onClick={() => onMatrix()}>
          核对项目事实
        </button>
      </div>
    )
  return (
    <div className="lw-list lw-audit">
      <div className="lw-line lw-tabs">
        {['审校问题', '三波次任务', '交付与批注'].map((t) => (
          <button key={t} aria-pressed={tab === t} onClick={() => change(t)}>
            {t}
          </button>
        ))}
        <button
          title="刷新审校"
          onClick={() => {
            fail('')
            void refresh().catch((e) => fail(errorMessage(e)))
          }}
        >
          <RefreshCcw />
        </button>
      </div>
      {error && <p role="alert">{error}</p>}
      <div hidden={tab !== '审校问题'}>
        <div className="lw-line lw-form">
          <strong>{issues.length ? issues.length + ' 项待核' : '未检出待核问题'}</strong>
          <select aria-label="筛选审校章节" value={selected} onChange={(e) => filter(e.target.value)}>
            <option value="">全部章节</option>
            {links.map((s) => (
              <option key={s.id} value={s.id}>
                {s.title}
              </option>
            ))}
          </select>
        </div>
        {detail.map((i) => {
          const source = i.evidence.find((e) => data.sources.some((s) => s.source_id === e.source_id))
          return (
            <div className="lw-audit-row" key={i.id}>
              <button onClick={() => locate(i)}>
                <small>
                  {i.rule} · {links.find((s) => s.id === i.section)?.title ?? '全书'}
                </small>
                <strong>{i.message}</strong>
                <span>
                  {i.action}
                  <ChevronRight />
                </span>
              </button>
              {i.code === 'MANUAL_VALUE' && ['owner', 'editor'].includes(data.project.role) && (
                <LiveOpinion data={data} refresh={refresh} issue={i} locate={() => locate(i)} />
              )}
              {source && (
                <button className="lw-link" onClick={() => onSource(source.source_id, source.anchor_id)}>
                  查看原件
                  <ArrowUpRight />
                </button>
              )}
            </div>
          )
        })}
        {grouped.length > 0 && (
          <details className="lw-log">
            <summary>待提交复核的章节（{grouped.length}）</summary>
            {grouped.map((i) => (
              <button key={i.id} className="lw-row" onClick={() => locate(i)}>
                {links.find((s) => s.id === i.section)?.title}
                <span>查看</span>
              </button>
            ))}
          </details>
        )}
      </div>
      <div hidden={tab !== '三波次任务'}>
        <WorkQueue {...props} active={active && tab === '三波次任务'} />
      </div>
      <div hidden={tab !== '交付与批注'}>
        <LiveDelivery
          data={data}
          refresh={refresh}
          jump={jump}
          onSource={onSource}
          showIssues={() => change('审校问题')}
        />
      </div>
    </div>
  )
}
