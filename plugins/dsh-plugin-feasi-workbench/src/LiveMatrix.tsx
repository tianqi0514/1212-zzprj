import { randomUUID } from './runtime.ts'
import { useEffect, useRef, useState } from 'react'
import { ArrowRight, ArrowUpRight, Check, LockKeyhole, LockKeyholeOpen, RotateCcw, X } from 'lucide-react'
import {
  api,
  ApiError,
  type Candidate,
  type Calculation,
  type Fact,
  type Industry,
  type Project,
  type Workspace,
} from './api'
import './livematrix.css'

type Props = {
  data: Workspace
  focus?: Candidate
  focusField?: string
  refresh: () => Promise<Project>
  onSource: (source_id: string, anchor_id?: string) => void
  onWrite?: () => void
}
type Entry = { amount: string; state: Fact['state']; candidate?: string }
type Change = { field: string; state: Fact['state']; candidate_id?: string; value?: number }
export type Preview = {
  revision: number
  base_ledger: number
  before: Calculation
  after: Calculation
  changed: string[]
  effects: {
    fields: string[]
    sections: string[]
    direct: string[]
    review: string[]
    bindings: {
      section: string
      field: string
      block: string
      position: number
      protected: boolean
      cell?: string
    }[]
  }
  expires: number
  preview: string
}
type Action =
  | { type: 'preview'; result: Preview; changes: Change[] }
  | { type: 'contract'; ledger: string; revoke: boolean }
  | { type: 'lock'; field: string; locked: boolean }
const states: Record<string, string> = {
  conflict: '待裁定',
  missing: '待补',
  confirmed: '已采用',
  assumed: '假设',
  derived: '计算值',
}
const digits = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 8 })
const amount = (value: number | null, unit: string) =>
  value == null ? '—' : digits.format(value) + ' ' + unit
function fromFact(fact: Fact): Entry {
  return { amount: String(fact.value ?? ''), state: fact.state, candidate: fact.candidate_id }
}
type Evidence = Candidate & {
  assumed?: boolean
  alternative?: boolean
  object?: string
  date_hint?: string
  cell?: string
}
function fromCandidate(candidate: Evidence): Entry {
  return {
    amount: String(candidate.value),
    state: candidate.assumed ? 'assumed' : 'confirmed',
    candidate: candidate.candidate_id,
  }
}
function valueError(entry: Entry, spec: Industry['fields'][string]) {
  if (entry.state === 'missing') return ''
  const n = Number(entry.amount)
  if (!entry.amount.trim() || !Number.isFinite(n)) return '请输入取值或标为待补'
  if (n < spec.min || n > spec.max) return '范围 ' + spec.min + ' 至 ' + spec.max
  if (spec.integer && !Number.isInteger(n)) return '请填写整数'
  if (!spec.integer && spec.places !== undefined && Number(n.toFixed(spec.places)) !== n)
    return '最多 ' + spec.places + ' 位小数'
  return ''
}
function describeError(e: unknown) {
  return e instanceof ApiError ? e.message : '连接中断，请检查网络后重试。'
}
export function Changes({ data, result }: { data: Workspace; result: Preview }) {
  const { pack, draft } = data
  const { before, after, effects, base_ledger } = result
  const items = { ...pack.fields, ...pack.metrics }
  const sections = (ids: string[]) =>
    ids.map((id) => pack.sections.find((s) => s.id === id)?.title ?? id).join('、')
  const human = draft?.sections.filter(
    (s) => effects.sections.includes(s.id) && s.blocks.some((b) => b.owner === 'human'),
  )
  function value(calc: Calculation, k: string) {
    const state = calc.states[k]
    const v = calc.values[k]
    return v == null
      ? (states[state] ?? '待补')
      : amount(v, items[k].unit) + (state === 'assumed' ? ' · 假设' : '')
  }
  return (
    <>
      <div className="lm-delta lm-caption">
        <span>项目</span>
        <span>{base_ledger ? '底账 v' + base_ledger : '首版前'}</span>
        <span>试算值</span>
      </div>
      {Object.keys(items).map((k) => (
        <div key={k} className={'lm-delta' + (result.changed.includes(k) ? ' lm-changed' : '')}>
          <span>{items[k].label}</span>
          <span>{value(before, k)}</span>
          <b>{value(after, k)}</b>
        </div>
      ))}
      {effects.sections.length > 0 && (
        <details>
          <summary>涉及 {effects.sections.length} 节，查看影响</summary>
          {!!effects.direct.length && <p>直接引用 · {sections(effects.direct)}</p>}
          {!!effects.review.length && <p>关联论证需复核 · {sections(effects.review)}</p>}
          {!!human?.length && <p>保留人工段落 · {human.map((s) => s.title).join('、')}</p>}
          {!!effects.bindings.length && (
            <details>
              <summary>{effects.bindings.length} 处实际引用</summary>
              {effects.bindings.map((b, i) => (
                <p key={i}>
                  {items[b.field].label} · {sections([b.section])} 第 {b.position} 块{b.cell && '（表格）'} ·{' '}
                  {b.protected ? '保留原文，需核对' : '按新值更新'}
                </p>
              ))}
            </details>
          )}
        </details>
      )}
      {Object.keys(after.section_gaps).length > 0 && (
        <p className="lm-warning">{Object.keys(after.section_gaps).length} 节仍缺依据，未取值项保留待补。</p>
      )}
    </>
  )
}

export function LiveMatrix(props: Props) {
  const { project, user } = props.data
  return <MatrixBody key={JSON.stringify([project.id, user, project.role, project.archived])} {...props} />
}

function MatrixBody({ data, focus, focusField, onSource, onWrite, refresh }: Props) {
  const { project, pack, facts, ledger, working, locks, current, confirmed } = data
  const editable = !project.archived && ['owner', 'editor'].includes(project.role)
  const base = '/v2/projects/' + encodeURIComponent(project.id)
  const [entries, replace] = useState<Record<string, Entry>>({})
  const [active, setActive] = useState('')
  const [notice, notify] = useState('')
  const [error, fail] = useState('')
  const [obsolete, flag] = useState(false)
  const [busy, wait] = useState(false)
  const [note, explain] = useState('')
  const [action, ask] = useState<Action | null>(null)
  const root = useRef<HTMLDivElement>(null)
  const dialog = useRef<HTMLDialogElement>(null)
  const rows = useRef(new Map<string, HTMLElement>())
  const request = useRef<AbortController | null>(null)
  const revision = useRef(project.revision)
  const retry = useRef<{ body: string; id: string } | null>(null)
  const keys = Object.keys(pack.fields)
  const staged = Object.keys(entries)
  const candidates = new Map(data.candidates.map((c) => [c.candidate_id, c]))
  const sources = new Map(data.sources.map((a) => [a.source_id, a]))
  const latest = new Map<string, number>()
  for (const source of data.sources)
    latest.set(source.name, Math.max(latest.get(source.name) ?? 0, source.version))
  function usable(candidate: Candidate) {
    const source = sources.get(candidate.source_id)
    return !!source && source.kind === 'client' && latest.get(source.name) === source.version
  }
  const options: Record<string, Evidence[]> = {}
  for (const k of keys) options[k] = []
  for (const candidate of data.candidates) if (usable(candidate)) options[candidate.field]?.push(candidate)
  function caption(c: Evidence) {
    const source = sources.get(c.source_id)
    return [
      amount(c.value, c.unit),
      c.object,
      source ? source.name + ' v' + source.version : '人工决定',
      c.cell || c.anchor_id,
      c.assumed ? '假设' : '',
      c.alternative ? '比选' : '',
    ]
      .filter(Boolean)
      .join(' · ')
  }
  function problem(k: string) {
    if (locks[k]) return '已锁定，请还原本次修改或解锁'
    const entry = entries[k]
    if (
      entry.candidate &&
      !options[k].some((c) => c.candidate_id === entry.candidate) &&
      facts[k].candidate_id !== entry.candidate
    )
      return '原件已更新，请重新选择'
    return valueError(entry, pack.fields[k])
  }
  const errors = staged.filter((k) => problem(k))
  const clearable = keys.filter((k) => {
    const [only] = options[k]
    return (
      !entries[k] &&
      !locks[k] &&
      facts[k].state === 'missing' &&
      options[k].length === 1 &&
      !only.alternative &&
      !only.assumed &&
      only.unit === pack.fields[k].unit &&
      !valueError(fromCandidate(only), pack.fields[k])
    )
  })
  function stage(k: string, entry?: Entry) {
    if (!editable || busy) return
    const previous = fromFact(facts[k])
    replace((prev) => {
      const next = { ...prev }
      if (
        !entry ||
        (entry.amount === previous.amount &&
          entry.candidate === previous.candidate &&
          entry.state === previous.state)
      )
        delete next[k]
      else next[k] = entry
      return next
    })
    notify('')
    fail('')
  }
  function locate(k: string) {
    setActive(k)
    requestAnimationFrame(() => {
      const el = rows.current.get(k)
      if (!el || !el.getClientRects().length) return
      el.scrollIntoView({ block: 'nearest' })
      const input = el.querySelector('input')
      input?.focus({ preventScroll: true })
      input?.select()
    })
  }
  useEffect(() => {
    if (!focus || !pack.fields[focus.field]) return
    const k = focus.field
    const candidate = options[k].find((c) => c.candidate_id === focus.candidate_id)
    if (candidate && editable && !locks[k]) stage(k, fromCandidate(candidate))
    else if (!candidate) fail('原件已更新，请选择当前版本。')
    locate(k)
  }, [focus?.candidate_id])
  useEffect(() => {
    if (focusField) locate(focusField)
  }, [focusField])
  useEffect(
    () => () => {
      request.current?.abort()
    },
    [],
  )
  useEffect(() => {
    if (revision.current !== project.revision) {
      revision.current = project.revision
      if (!request.current) {
        ask(null)
        if (staged.length) notify('项目已更新，请核对暂存值后重新预览。')
      }
    }
  }, [project.revision])
  useEffect(() => {
    const el = dialog.current
    if (!el || !action) return
    if (!root.current?.getClientRects().length) {
      ask(null)
      return
    }
    el.showModal()
    const observer = new ResizeObserver(() => {
      if (!root.current?.getClientRects().length) ask(null)
    })
    observer.observe(root.current)
    return () => {
      observer.disconnect()
      el.close()
    }
  }, [action])
  function dismiss() {
    if (busy) return
    ask(null)
    explain('')
    fail('')
    flag(false)
  }
  function prepare(value: Action) {
    ask(value)
    explain('')
    flag(false)
    fail('')
    notify('')
  }
  async function run(route: string, payload: object, success: string) {
    if (request.current || !editable) return
    const ctrl = new AbortController()
    request.current = ctrl
    wait(true)
    fail('')
    flag(false)
    notify('')
    let committed = false
    try {
      const body = { ...payload, expected_revision: project.revision }
      if (route === 'simulations') {
        const result = await api<Preview>(base + '/simulations', body, 'POST', ctrl.signal)
        if (!ctrl.signal.aborted) {
          if (result.revision !== revision.current) throw new ApiError(409, '项目已更新，请重新预览。')
          prepare({ type: 'preview', result, changes: (payload as { changes: Change[] }).changes })
        }
        return
      }
      const signature = JSON.stringify([route, body])
      if (retry.current?.body !== signature) retry.current = { body: signature, id: randomUUID() }
      await api(base + '/' + route, { ...body, command_id: retry.current.id }, 'POST', ctrl.signal)
      if (ctrl.signal.aborted) return
      committed = true
      retry.current = null
      ask(null)
      explain('')
      if (route === 'decisions' || route === 'ledgers') replace({})
      await refresh()
      if (!ctrl.signal.aborted) notify(success)
    } catch (e) {
      if (ctrl.signal.aborted) return
      flag(committed || (e instanceof ApiError && [403, 409, 410].includes(e.status)))
      fail((committed ? '已提交，重新读取失败。' : '') + describeError(e))
    } finally {
      if (!ctrl.signal.aborted) {
        wait(false)
        request.current = null
      }
    }
  }
  async function reload() {
    if (request.current) return
    dismiss()
    wait(true)
    try {
      await refresh()
      notify('已刷新。请核对取值后重新预览。')
    } catch (e) {
      fail(describeError(e))
      flag(true)
    } finally {
      wait(false)
    }
  }
  function simulate() {
    if (errors.length) {
      locate(errors[0])
      fail('请先核对' + pack.fields[errors[0]].label + '。')
      return
    }
    const changes: Change[] = staged.map((field) => {
      const { state, candidate, amount } = entries[field]
      return state === 'missing'
        ? { field, state }
        : candidate
          ? { field, state, candidate_id: candidate }
          : { field, state, value: Number(amount) }
    })
    void run('simulations', { changes }, '')
  }
  function commit(publish: boolean) {
    if (action?.type !== 'preview' || !note.trim()) return
    const { result, changes } = action
    if (project.revision !== result.revision || result.expires * 1000 <= Date.now()) {
      flag(true)
      fail('预览已过期，请重新试算。')
      return
    }
    void run(
      publish ? 'ledgers' : 'decisions',
      { changes, expires: result.expires, preview: result.preview, note: note.trim() },
      publish ? '已发布底账 v' + (result.base_ledger + 1) : '已采纳取值，发布后更新正文。',
    )
  }
  const warning = error && (
    <div className="lm-warning" role="alert">
      {error}
      {obsolete && (
        <button onClick={reload} disabled={busy}>
          刷新项目
        </button>
      )}
    </div>
  )
  const canPreview = staged.length > 0 || (!current && keys.some((k) => facts[k].value != null))
  const status = ledger
    ? '底账 v' + ledger.version + (current ? (confirmed ? ' · 已确认' : ' · 待确认') : ' · 资料或取值有变化')
    : '尚未发布底账'
  const all = { ...pack.fields, ...pack.metrics }
  return (
    <div className="lm-root" ref={root}>
      <div className="lm-bar lm-flex">
        <div>
          <h3>项目事实</h3>
          <small>{status}</small>
        </div>
        {onWrite && ledger && (
          <button className="secondary" onClick={onWrite}>
            报告共编
            <ArrowRight />
          </button>
        )}
        {editable && ledger && current && (
          <button
            className={confirmed ? 'secondary' : 'primary'}
            disabled={busy || !!staged.length}
            onClick={() => prepare({ type: 'contract', ledger: ledger.sha256, revoke: confirmed })}
          >
            <Check />
            {confirmed ? '本版已确认' : '确认本版'}
          </button>
        )}
        {editable && (
          <button
            className={canPreview ? 'primary' : 'secondary'}
            disabled={busy || !canPreview}
            onClick={simulate}
          >
            预览变更
          </button>
        )}
      </div>
      <div className="lm-scroll">
        {notice && <p role="status">{notice}</p>}
        {!action && warning}
        {editable && (
          <div className="lm-flex lm-tools">
            <span>{staged.length ? '待预览 ' + staged.length + ' 项' : '选择来源或输入数值'}</span>
            {!!clearable.length && (
              <button
                onClick={() => {
                  for (const k of clearable) stage(k, fromCandidate(options[k][0]))
                }}
                disabled={busy}
              >
                选入无冲突值（{clearable.length}）
              </button>
            )}
            {!!staged.length && (
              <button
                disabled={busy}
                onClick={() => {
                  replace({})
                  fail('')
                  notify('')
                }}
              >
                全部还原
              </button>
            )}
          </div>
        )}
        <div className="lm-grid">
          <div className="lm-line lm-label">
            <span>指标与当前值</span>
            <span>试算值</span>
            <span>状态</span>
            <span>取值依据</span>
            <span>保护</span>
          </div>
          {keys.map((k) => {
            const spec = pack.fields[k]
            const fact = facts[k],
              entry = entries[k] ?? fromFact(fact)
            const candidate = entry.candidate ? candidates.get(entry.candidate) : undefined
            const source = candidate && sources.get(candidate.source_id)
            const locked = locks[k]
            const disabled = !editable || !!locked || busy
            const changed = !!entries[k]
            const error = changed ? problem(k) : ''
            return (
              <div
                className={
                  'lm-line lm-field' + (active === k ? ' lm-active' : '') + (changed ? ' lm-dirty' : '')
                }
                key={k}
                ref={(el) => {
                  if (el) rows.current.set(k, el)
                  else rows.current.delete(k)
                }}
                onFocus={() => setActive(k)}
              >
                <div className="lm-name">
                  <b>{spec.label}</b>
                  <small>
                    {fact.value == null
                      ? states[fact.state]
                      : amount(fact.value, spec.unit) + (fact.state === 'assumed' ? ' · 假设' : '')}
                  </small>
                </div>
                <label className="lm-input">
                  <input
                    type="number"
                    inputMode={spec.integer ? 'numeric' : 'decimal'}
                    aria-label={spec.label}
                    aria-invalid={!!error}
                    min={spec.min}
                    max={spec.max}
                    step={spec.integer ? '1' : 'any'}
                    disabled={disabled}
                    value={entry.amount}
                    placeholder="待补"
                    onFocus={(e) => e.target.select()}
                    onChange={(e) =>
                      stage(k, {
                        amount: e.target.value,
                        state: entry.state === 'assumed' ? 'assumed' : 'confirmed',
                      })
                    }
                  />
                  <small>{spec.unit}</small>
                </label>
                <select
                  className="lm-state"
                  aria-label={spec.label + '状态'}
                  disabled={disabled}
                  value={entry.state}
                  onChange={(e) => {
                    const state = e.target.value as Entry['state']
                    stage(
                      k,
                      state === 'missing'
                        ? { state, amount: '' }
                        : source?.kind === 'standard' && state === 'assumed'
                          ? { state, amount: entry.amount }
                          : { ...entry, state },
                    )
                  }}
                >
                  {fact.state === 'conflict' && (
                    <option value="conflict" disabled>
                      待裁定
                    </option>
                  )}
                  <option value="missing">待补</option>
                  <option value="assumed">假设</option>
                  <option value="confirmed">{changed ? '拟采用' : '采用'}</option>
                </select>
                <div className="lm-basis">
                  <select
                    aria-label={spec.label + '依据'}
                    disabled={disabled || !options[k].length}
                    value={source ? entry.candidate : ''}
                    onChange={(e) => {
                      const chosen = candidates.get(e.target.value)
                      stage(k, chosen ? fromCandidate(chosen) : { amount: '', state: 'confirmed' })
                    }}
                  >
                    <option value="">
                      {entry.candidate && !source
                        ? '人工决定'
                        : options[k].length
                          ? '手动填写 · ' + options[k].length + ' 个候选'
                          : '手动填写'}
                    </option>
                    {candidate && source?.kind === 'standard' && (
                      <option disabled value={candidate.candidate_id}>
                        定额 · {caption(candidate)}
                      </option>
                    )}
                    {options[k].map((c) => (
                      <option key={c.candidate_id} value={c.candidate_id}>
                        {caption(c)}
                      </option>
                    ))}
                  </select>
                  {candidate && source && (
                    <button
                      className="lm-link"
                      onClick={() => onSource(candidate.source_id, candidate.anchor_id)}
                    >
                      查看原文
                      <ArrowUpRight />
                    </button>
                  )}
                  {!source && fact.note && !changed && <small title={fact.note}>{fact.note}</small>}
                </div>
                <div className="lm-actions">
                  {changed && (
                    <button aria-label={'还原' + spec.label} onClick={() => stage(k)} disabled={busy}>
                      <RotateCcw />
                    </button>
                  )}
                  {(editable || locked) && (
                    <button
                      disabled={
                        !editable || busy || (!!locked && project.role !== 'owner' && locked !== data.user)
                      }
                      aria-label={(locked ? '解锁' : '锁定') + spec.label}
                      title={locked ? '锁定人 · ' + locked : '锁定' + spec.label}
                      onClick={() => prepare({ type: 'lock', field: k, locked: !locked })}
                    >
                      {locked ? <LockKeyhole /> : <LockKeyholeOpen />}
                    </button>
                  )}
                </div>
                {error && <small className="lm-err">{error}</small>}
              </div>
            )
          })}
        </div>
        <h4>当前计算结果</h4>
        <div className="lm-grid">
          {Object.entries(pack.metrics).map(([k, spec]) => {
            const f = working.formulas[k],
              blocked = working.blocked_by[k] ?? []
            return (
              <div
                className={'lm-result' + (active === k ? ' lm-active' : '')}
                key={k}
                ref={(el) => {
                  if (el) rows.current.set(k, el)
                  else rows.current.delete(k)
                }}
              >
                <span>{spec.label}</span>
                <b>
                  {working.values[k] == null
                    ? states[working.states[k]]
                    : amount(working.values[k], spec.unit) +
                      (working.states[k] === 'assumed' ? ' · 假设' : '')}
                </b>
                <small>
                  {blocked.length
                    ? '待核 ' + blocked.map((key) => all[key]?.label ?? key).join('、')
                    : f &&
                      f.inputs.map((key) => all[key].label).join(f.op === 'divide' ? ' ÷ ' : ' × ') +
                        (Number(f.factor) !== 1 ? ' × ' + f.factor : '')}
                </small>
              </div>
            )
          })}
        </div>
      </div>
      {action && (
        <dialog
          className="lm-dialog"
          ref={dialog}
          aria-label="底账核对"
          onCancel={(e) => {
            e.preventDefault()
            dismiss()
          }}
        >
          <div className="lm-flex lm-heading">
            <h3>
              {action.type === 'preview'
                ? '预览变更'
                : action.type === 'contract'
                  ? action.revoke
                    ? '解除本版确认'
                    : '确认本版'
                  : action.locked
                    ? '锁定取值'
                    : '解除锁定'}
            </h3>
            <button aria-label="关闭" disabled={busy} onClick={dismiss}>
              <X />
            </button>
          </div>
          {action.type === 'preview' ? (
            <>
              <Changes data={data} result={action.result} />
              <label>
                决策依据
                <textarea
                  autoFocus
                  maxLength={800}
                  rows={2}
                  value={note}
                  onChange={(e) => explain(e.target.value)}
                  placeholder="请输入取值依据或变更原因"
                />
              </label>
            </>
          ) : action.type === 'contract' ? (
            <>
              <p>
                {action.revoke
                  ? '解除后，需重新确认才能继续检查。'
                  : '确认使用底账 v' +
                    ledger?.version +
                    ' 的项目数据和 ' +
                    pack.sections.length +
                    ' 节分工。待补资料和假设仍需专业复核。'}
              </p>
              <details>
                <summary>查看确认明细</summary>
                {data.confirmed_digests && (
                  <div style={{ overflowWrap: 'anywhere' }}>
                    <p>项目数据摘要　{data.confirmed_digests.facts}</p>
                    <p>章节分工摘要　{data.confirmed_digests.outline}</p>
                  </div>
                )}
                {keys.map((k) => (
                  <p key={k}>
                    {all[k].label} · {amount(facts[k].value, all[k].unit)} · {states[facts[k].state]}
                  </p>
                ))}
                {pack.sections.map((s) => (
                  <p key={s.id}>
                    {s.title} · 第 {s.wave} 波
                  </p>
                ))}
              </details>
            </>
          ) : (
            <p>
              {pack.fields[action.field].label} ·{' '}
              {action.locked ? '锁定后需先解锁才能调整此项。' : '解锁后，编写人员可以调整这项取值。'}
            </p>
          )}
          {warning}
          <div className="lm-flex lm-footer">
            <button className="secondary" disabled={busy} onClick={dismiss}>
              取消
            </button>
            {action.type === 'preview' ? (
              <>
                {!!action.changes.length && (
                  <button
                    disabled={busy || obsolete || !note.trim()}
                    className="secondary"
                    onClick={() => commit(false)}
                  >
                    仅采纳取值
                  </button>
                )}
                <button
                  className="primary"
                  disabled={busy || obsolete || !note.trim()}
                  onClick={() => commit(true)}
                >
                  确认发布 v{action.result.base_ledger + 1}
                </button>
              </>
            ) : action.type === 'contract' ? (
              <button
                className="primary"
                disabled={busy || obsolete}
                onClick={() =>
                  run(
                    'contracts',
                    { ledger_sha256: action.ledger, revoke: action.revoke },
                    action.revoke ? '已解除确认' : '本版已确认',
                  )
                }
              >
                {action.revoke ? '确认解除' : '确认使用本版'}
              </button>
            ) : (
              <button
                className="primary"
                disabled={busy || obsolete}
                onClick={() =>
                  run(
                    'locks/' + encodeURIComponent(action.field),
                    { locked: action.locked },
                    action.locked ? '已锁定' : '已解锁',
                  )
                }
              >
                {action.locked ? '确认锁定' : '确认解锁'}
              </button>
            )}
          </div>
        </dialog>
      )}
    </div>
  )
}
