import { randomUUID } from './runtime.ts'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { ArrowUpRight, Table2 } from 'lucide-react'
import { ApiError, api, type Calculation, type Project, type Workspace } from './api'
import './livequota.css'

type Props = {
  data: Workspace
  refresh: () => Promise<Project>
  onSource: (source: string, anchor?: string) => void
}
type Table = {
  source_id: string
  name: string
  version: number
  edition: string
  reason: string
  approved_by: string | null
  sheets: { sheet: string; issue: string; count: number }[]
}
type Row = {
  candidate_id: string
  revision_id: string
  name: string
  version: number
  sheet: string
  cell: string
  input_cell: string
  anchor_id: string
  input_value: number
  input_unit: string
  unit: string
  value: number
  edition: string
  approved_by: string
  effective_from: string
  effective_to: string
}
type Result = {
  revision: number
  input_key: string
  output_key: string
  files: Table[]
  versions: number[]
  result: { found: boolean; state: string; items: Row[]; total: number }
}
type Trial = {
  preview: string
  revision: number
  base_ledger: number
  expires: number
  before: Calculation
  after: Calculation
  effects: { sections: string[] }
}
const message = (e: unknown) => (e instanceof ApiError ? e.message : '暂时无法连接，请刷新后重试。')
const value = (n: number | null, unit: string) =>
  n == null ? '待补' : n.toLocaleString('zh-CN', { maximumFractionDigits: 8 }) + ' ' + unit

function TableReview({
  table,
  data,
  busy,
  send,
  onSource,
}: {
  table: Table
  data: Workspace
  busy: boolean
  send: (body: object) => void
  onSource: Props['onSource']
}) {
  const [sheet, choose] = useState(table.sheets[0]?.sheet ?? '')
  const [start, from] = useState(''),
    [end, until] = useState(''),
    [reason, explain] = useState('')
  const [checked, check] = useState(false)
  const selected = table.sheets.find((s) => s.sheet === sheet)
  const revoke = !!table.approved_by
  const blocked = !revoke && (!start || !selected || !!selected.issue)
  function submit(e: FormEvent) {
    e.preventDefault()
    if (!checked || !reason.trim() || blocked || busy) return
    send({
      action: revoke ? 'revoke' : 'approve',
      source_id: table.source_id,
      reason: reason.trim(),
      ...(revoke ? {} : { sheet, effective_from: start, effective_to: end, nature: data.project.build_type }),
    })
  }
  return (
    <details className="lq-grant">
      <summary>
        {table.name} · v{table.version} · {table.edition || '版次待填'} ·{' '}
        {revoke ? '核定人 ' + table.approved_by : '待核定'}
      </summary>
      <button className="lq-link" onClick={() => onSource(table.source_id)}>
        查看工作簿
        <ArrowUpRight />
      </button>
      {table.reason ? (
        <p>{table.reason}。请负责人在标准原文的「检索设置」中核对。</p>
      ) : !data.project.archived && data.project.role === 'reviewer' ? (
        <form onSubmit={submit}>
          {!revoke && (
            <>
              <div className="lq-row">
                <label>
                  工作表
                  <select
                    value={sheet}
                    onChange={(e) => {
                      check(false)
                      choose(e.target.value)
                    }}
                  >
                    {table.sheets.map((s) => (
                      <option key={s.sheet} value={s.sheet}>
                        {s.sheet} · {s.count} 行
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  生效日期
                  <input
                    type="date"
                    value={start}
                    max={data.project.baseline}
                    required
                    onChange={(e) => from(e.target.value)}
                  />
                </label>
                <label>
                  截止日期（可选）
                  <input
                    type="date"
                    value={end}
                    min={data.project.baseline}
                    onChange={(e) => until(e.target.value)}
                  />
                </label>
              </div>
              {selected?.issue && <p className="lq-warn">{selected.issue}</p>}
            </>
          )}
          <label>
            {revoke ? '撤销理由' : '核定依据'}
            <textarea
              rows={2}
              required
              maxLength={800}
              value={reason}
              onChange={(e) => explain(e.target.value)}
            />
          </label>
          <div className="lq-row">
            <label>
              <input type="checkbox" checked={checked} onChange={(e) => check(e.target.checked)} />{' '}
              {revoke
                ? '撤销后，使用此表的底账需要重新核对。'
                : '已核对原表、档位、单位和有效期，适用于本项目的' + data.project.build_type + '方案。'}
            </label>
            <button disabled={busy || blocked || !checked || !reason.trim()} className="primary">
              {revoke ? '撤销核定' : '核定此表'}
            </button>
          </div>
        </form>
      ) : (
        !revoke && <small>由专业复核人核对项目适用条件和有效期。</small>
      )}
    </details>
  )
}

function Evidence({ row, onSource }: { row: Row; onSource: Props['onSource'] }) {
  return (
    <div className="lq-row lq-proof">
      <button className="lq-link" onClick={() => onSource(row.revision_id, row.anchor_id)}>
        {row.name} v{row.version} · {row.edition} · {row.sheet} {row.input_cell} → {row.cell}
        <ArrowUpRight />
      </button>
      <b>
        {value(row.input_value, row.input_unit)} → {value(row.value, row.unit)}
      </b>
      <small>
        {row.approved_by} 核定 · {row.effective_from} 起{row.effective_to ? '至 ' + row.effective_to : ''}
      </small>
    </div>
  )
}

export function LiveQuota({ data, refresh, onSource }: Props) {
  const [open, toggle] = useState(false)
  const [notice, notify] = useState('')
  const { project, user } = data
  return (
    <details className="lq-root" onToggle={(e) => toggle(e.currentTarget.open)}>
      <summary>
        <Table2 />
        定额查表 <small>按项目条件核对原表</small>
      </summary>
      {open && (
        <div className="lq-scroll">
          {notice && <p role="status">{notice}</p>}
          <Lookup
            key={JSON.stringify([project.id, user, project.role, project.archived, project.revision])}
            {...{ data, refresh, onSource, notify }}
          />
        </div>
      )}
    </details>
  )
}

function Lookup({ data, refresh, onSource, notify }: Props & { notify: (message: string) => void }) {
  const { project, pack, facts, locks } = data
  const base = '/v2/projects/' + encodeURIComponent(project.id) + '/'
  const [info, show] = useState<Result>()
  const [trial, preview] = useState<Trial>()
  const [chosen, choose] = useState('')
  const [note, explain] = useState('')
  const [version, select] = useState(0)
  const [prior, read] = useState<Row>()
  const [error, fail] = useState('')
  const [busy, wait] = useState(false)
  const [attempt, retry] = useState(0)
  const controller = useRef<AbortController | null>(null)
  const id = useRef<{ signature: string; id: string } | null>(null)
  const canUse = !project.archived && ['editor', 'owner'].includes(project.role)
  useEffect(() => {
    const ctrl = new AbortController()
    api<Result>(base + 'quota', {}, 'POST', ctrl.signal)
      .then((result) => {
        if (ctrl.signal.aborted) return
        if (result.revision !== project.revision) throw new ApiError(409, '项目有变化，请刷新后再查表。')
        show(result)
        choose(result.result.items[0]?.candidate_id ?? '')
        select(result.versions[0] ?? 0)
      })
      .catch((e) => {
        if (!ctrl.signal.aborted) fail(message(e))
      })
    return () => {
      ctrl.abort()
      controller.current?.abort()
    }
  }, [attempt])
  async function request(route: string, payload: object, operation: 'trial' | 'replay' | 'grant' | 'commit') {
    if (controller.current) return
    const ctrl = new AbortController()
    controller.current = ctrl
    wait(true)
    fail('')
    notify('')
    try {
      const body = { ...payload, expected_revision: project.revision }
      if (operation === 'trial') {
        const result = await api<Trial>(base + route, body, 'POST', ctrl.signal)
        if (!ctrl.signal.aborted) preview(result)
      } else if (operation === 'replay') {
        const result = await api<Row>(base + route, body, 'POST', ctrl.signal)
        if (!ctrl.signal.aborted) read(result)
      } else {
        const signature = JSON.stringify([route, body])
        if (id.current?.signature !== signature) id.current = { signature, id: randomUUID() }
        const result = await api<{ version?: number; approval_id?: string }>(
          base + route,
          { ...body, command_id: id.current.id },
          'POST',
          ctrl.signal,
        )
        if (ctrl.signal.aborted) return
        notify(
          operation === 'commit'
            ? '已采用定额并发布底账 v' + result.version + '。请在项目事实确认本版。'
            : result.approval_id
              ? '已核定此表。'
              : '已撤销此表核定。',
        )
        await refresh()
      }
    } catch (e) {
      if (!ctrl.signal.aborted) fail(message(e))
    } finally {
      controller.current = null
      if (!ctrl.signal.aborted) wait(false)
    }
  }
  const warning = error && (
    <p role="alert">
      {error}{' '}
      <button
        disabled={busy}
        className="lq-link"
        onClick={async () => {
          try {
            await refresh()
            fail('')
            preview(undefined)
            retry(attempt + 1)
          } catch (e) {
            fail(message(e))
          }
        }}
      >
        刷新项目
      </button>
    </p>
  )
  if (!info) return warning || <p>正在核对原表…</p>
  const { input_key: k, output_key: out, files, result, versions } = info
  const input = pack.fields[k],
    output = pack.fields[out]
  const selected = result.items.find((r) => r.candidate_id === chosen)
  const changes = [{ field: out, candidate_id: chosen, state: 'confirmed' }]
  const products = { ...pack.fields, ...pack.metrics }
  return (
    <>
      <div className="lq-row">
        <b>
          {input.label} · {value(facts[k]?.value, input.unit)}
        </b>
        <small>
          {[project.region, project.stage, project.build_type, project.baseline]
            .map((v) => v || '待填')
            .join(' · ')}
        </small>
      </div>
      <p>
        {!files.length
          ? '请将 XLSX 以「标准规范」归档。表头示例为 ' +
            input.label +
            '（' +
            input.unit +
            '）、' +
            output.label +
            '（' +
            output.unit +
            '）。'
          : facts[k]?.state !== 'confirmed'
            ? '请先在项目事实确认' + input.label + '。'
            : result.state === 'conflict'
              ? '不同核定值有冲突。请专业复核人核对适用表，撤销不适用的核定。'
              : !result.found
                ? '未找到已核定的对应档位。请核对项目条件、版次与适用范围。'
                : locks[out]
                  ? '此项已锁定，请先在项目事实解锁。'
                  : '按已核定的对应档位精确取值。'}
      </p>
      {result.items.map((row) => (
        <div key={row.candidate_id} className="lq-row">
          {result.found && result.total > 1 && (
            <input
              type="radio"
              name={'quota-' + project.id}
              aria-label={'选用' + row.name + row.cell}
              checked={row.candidate_id === chosen}
              disabled={busy || !!trial}
              onChange={() => choose(row.candidate_id)}
            />
          )}
          <Evidence row={row} onSource={onSource} />
        </div>
      ))}
      {result.found &&
        canUse &&
        selected &&
        !locks[out] &&
        (trial ? (
          <div className="lq-trial">
            <b>
              底账 v{trial.base_ledger || '—'} → v{trial.base_ledger + 1} · 涉及{' '}
              {trial.effects.sections.length} 节
            </b>
            {Object.entries(products)
              .filter(([key]) => key === out || trial.before.values[key] !== trial.after.values[key])
              .map(([key, s]) => (
                <div className="lq-row" key={key}>
                  <span>{s.label}</span>
                  <small>{value(trial.before.values[key], s.unit)}</small>
                  <b>
                    → {value(trial.after.values[key], s.unit)}
                    {trial.after.states[key] === 'assumed' ? ' · 假设' : ''}
                  </b>
                </div>
              ))}
            <label>
              采用依据
              <textarea value={note} rows={2} maxLength={800} onChange={(e) => explain(e.target.value)} />
            </label>
            <div className="lq-row">
              <button
                disabled={busy}
                className="secondary"
                onClick={() => {
                  preview(undefined)
                  fail('')
                }}
              >
                取消试算
              </button>
              <button
                disabled={busy || !note.trim()}
                className="primary"
                onClick={() =>
                  request(
                    'ledgers',
                    { changes, note: note.trim(), preview: trial.preview, expires: trial.expires },
                    'commit',
                  )
                }
              >
                确认采用并发布
              </button>
            </div>
          </div>
        ) : (
          <button
            className="secondary"
            disabled={busy || !!(data.current && facts[out]?.candidate_id === chosen)}
            onClick={() => request('simulations', { changes }, 'trial')}
          >
            {data.current && facts[out]?.candidate_id === chosen ? '本版已采用' : '按定额试算'}
          </button>
        ))}
      {warning}
      {!trial &&
        files.map((table) => (
          <TableReview
            key={table.source_id}
            table={table}
            data={data}
            busy={busy}
            send={(body) => request('quota', body, 'grant')}
            onSource={onSource}
          />
        ))}
      {!!versions.length && (
        <div className="lq-history">
          <div className="lq-row">
            <label>
              历史底账{' '}
              <select
                aria-label="历史底账"
                disabled={busy}
                value={version}
                onChange={(e) => {
                  read(undefined)
                  select(Number(e.target.value))
                }}
              >
                {versions.map((v) => (
                  <option key={v} value={v}>
                    v{v}
                  </option>
                ))}
              </select>
            </label>
            <button
              className="lq-link"
              disabled={busy}
              onClick={() => request('quota', { action: 'replay', version }, 'replay')}
            >
              复算此版
            </button>
          </div>
          {prior && (
            <>
              <small>已核对当时的原表、档位和计算结果</small>
              <Evidence row={prior} onSource={onSource} />
            </>
          )}
        </div>
      )}
    </>
  )
}
