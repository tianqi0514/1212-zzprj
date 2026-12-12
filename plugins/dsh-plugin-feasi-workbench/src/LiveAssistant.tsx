import { randomUUID } from './runtime.ts'
import { useState, useEffect, useRef } from 'react'
import { ArrowUp, ArrowRight, X } from 'lucide-react'
import { api, ApiError, command, type Workspace } from './api'
import { Changes, type Preview } from './LiveMatrix'
import { prepareRewrite, ReviewRewrite, type EditorRef, type Rewrite } from './LivePassage'
import { display } from './LiveEditor'

const failText = (e: unknown) => (e instanceof ApiError ? e.message : '服务未响应，请保留当前输入并重试')
const path = (d: Workspace) => '/v2/projects/' + d.project.id
type Trial = { field: string; value?: number; result?: Preview }
type Props = { data: Workspace; close: () => void; onMatrix: (key?: string) => void }
type Answer = {
  rewrite?: Rewrite
  text: string
  trial?: Trial
  sources?: { id: string; label: string }[]
  fields?: string[]
}
function proposal(data: Workspace, message: string) {
  if (/分校|多栋|各栋|分别|初中.*小学|小学.*初中|[甲乙丙AB]栋|[0-9一二三四五六七八九十]+号楼/.test(message))
    return
  message = message.normalize('NFKC')
  const names = Object.entries(data.pack.fields)
  const candidates: { field: string; value: number }[] = []
  // Prefer a named input. Ambiguous quantities are never assigned to a default object.
  for (const match of message.normalize('NFKC').matchAll(/(\d+(?:\.\d+)?)\s*([\p{L}%/²]+)/gu)) {
    const prefix = message.slice(0, match.index)
    const options = names.filter(([, s]) => match[2].startsWith(s.unit.normalize('NFKC')))
    const labeled = options.filter(([, s]) => prefix.includes(s.label))
    const selected = labeled.length ? labeled : options
    if (selected.length === 1) candidates.push({ field: selected[0][0], value: Number(match[1]) })
  }
  if (candidates.length === 1) return candidates[0]
  if (
    candidates.length === 2 &&
    candidates[0].field === candidates[1].field &&
    data.ledger?.calculation.values[candidates[0].field] === candidates[0].value &&
    /(?:调整|调|改|增|扩|变)(?:到|至|为|成)|从.+到/.test(message)
  )
    return candidates[1]
  const named = names.filter(([, s]) => message.includes(s.label))
  const values = Array.from(message.matchAll(/\d+(?:\.\d+)?/g))
  if (!candidates.length && named.length === 1 && values.length === 1)
    return { field: named[0][0], value: Number(values[0][0]) }
}
function simulate(data: Workspace, field: string, value: number) {
  return api<Preview>(path(data) + '/simulations', {
    expected_revision: data.project.revision,
    changes: [{ field, value, state: 'confirmed' }],
  })
}
export function LiveAssistant({
  editorRef,
  data,
  close,
  onMatrix,
  onSource,
  trial,
}: { editorRef: EditorRef; onSource: (id: string) => void; trial: (arg: Trial) => void } & Props) {
  const [history, append] = useState<{ q: string; a: Answer; revision: number }[]>([])
  const [query, change] = useState(''),
    [busy, wait] = useState(false)
  const bottom = useRef<HTMLDivElement>(null)
  useEffect(() => {
    bottom.current?.scrollIntoView({ block: 'nearest' })
  }, [history])
  async function ask(message: string) {
    const q = message.trim()
    if (!q || busy) return
    wait(true)
    change('')
    let a: Answer
    try {
      const proposed = proposal(data, q)
      if (/改写|润色|精简选段/.test(q)) {
        const rewrite = prepareRewrite(editorRef, data)
        a = !rewrite
          ? { text: '请在一个段落内选中同一格式的文字，避开数据、引文和待核段落。' }
          : {
              rewrite,
              text:
                rewrite.before === rewrite.after
                  ? '未发现可直接精简的措辞。可编辑下方文字再核对。'
                  : '本地精简建议，请核对原意。',
            }
      } else if (/待补|缺什么|还缺|缺失/.test(q)) {
        const fields = Object.keys(data.facts).filter((k) => data.facts[k].value == null)
        a = {
          text: fields.length
            ? '有 ' + fields.length + ' 项输入待核对。'
            : '本版输入已齐，可继续核对论证和适用条款。',
          fields,
        }
      } else if (/依据|来自|来源|材料|原件/.test(q) && !proposed) {
        const field = Object.entries(data.pack.fields).find(([, s]) => q.includes(s.label))?.[0]
        const f = field ? data.ledger?.facts[field] : undefined
        const sources = data.sources
          .filter((s) => !field || s.source_id === f?.source_id)
          .map((s) => ({ id: s.source_id, label: s.name + ' · v' + s.version }))
        a = {
          text: field
            ? display(data, field) + '。' + (f?.note ?? '请先核对来源。')
            : '已归档 ' + sources.length + ' 份材料。',
          sources,
        }
      } else if (proposed) {
        const result = await simulate(data, proposed.field, proposed.value)
        const labels = { ...data.pack.fields, ...data.pack.metrics }
        const changes = result.changed.map(
          (k) =>
            labels[k].label +
            ' ' +
            (result.after.values[k]?.toLocaleString('zh-CN') ?? '待补') +
            ' ' +
            labels[k].unit,
        )
        a = {
          text: '仅试算，未修改底账。' + (changes.join('，') || '取值无变化') + '。',
          trial: { ...proposed, result },
        }
      } else {
        const fields = Object.keys(data.pack.fields)
        a = { text: '请选定要核对的对象和指标。涉及多栋或不同学段时，请先在项目事实中确认口径。', fields }
      }
    } catch (e) {
      a = { text: failText(e) }
    }
    append((prev) => [...prev, { q, a, revision: data.project.revision }])
    wait(false)
  }
  return (
    <div className="lw-detail lw-assistant">
      <div className="lw-line">
        <strong>写作助手</strong>
        <button aria-label="关闭写作助手" onClick={close}>
          <X />
        </button>
      </div>
      <div className="lw-chat">
        {history.map(({ q, a, revision }, i) => (
          <div key={i}>
            <p className="lw-query">{q}</p>
            <div className="lw-answer">
              {a.text}
              {revision !== data.project.revision ? (
                <p>
                  项目已更新。<button onClick={() => void ask(q)}>重新查询</button>
                </p>
              ) : (
                <>
                  {a.rewrite && <ReviewRewrite draft={a.rewrite} />}
                  {a.trial && (
                    <button onClick={() => trial(a.trial!)}>
                      查看影响
                      <ArrowRight />
                    </button>
                  )}
                  {a.fields?.map((k) => (
                    <button key={k} onClick={() => onMatrix(k)}>
                      {data.pack.fields[k].label}
                    </button>
                  ))}
                  {a.sources?.map((s) => (
                    <button key={s.id} onClick={() => onSource(s.id)}>
                      {s.label}
                    </button>
                  ))}
                </>
              )}
            </div>
          </div>
        ))}
        {busy && <p>查询中…</p>}
        <div ref={bottom} />
      </div>
      <div className="lw-suggest">
        {[
          '还缺哪些资料？',
          '有哪些原件？',
          ...(['owner', 'editor'].includes(data.project.role) && !data.project.archived ? ['改写选段'] : []),
        ].map((m) => (
          <button key={m} onClick={() => void ask(m)} disabled={busy}>
            {m}
          </button>
        ))}
      </div>
      <form
        className="lw-line"
        onSubmit={(e) => {
          e.preventDefault()
          void ask(query)
        }}
      >
        <input
          aria-label="询问项目"
          placeholder="查询依据或试算…"
          value={query}
          onChange={(e) => change(e.target.value)}
          maxLength={500}
        />
        <button disabled={!query.trim() || busy} aria-label="发送" className="primary">
          <ArrowUp />
        </button>
      </form>
    </div>
  )
}
export function LiveTrial({
  data,
  initial,
  refresh,
  onMatrix,
  close,
}: { initial: Trial; refresh: () => Promise<Workspace> } & Props) {
  const { field } = initial,
    spec = data.pack.fields[field],
    editable = ['owner', 'editor'].includes(data.project.role)
  const [value, setValue] = useState(String(initial.value ?? data.ledger?.facts[field].value ?? ''))
  const [result, set] = useState(initial.result),
    [busy, wait] = useState(false),
    [err, fail] = useState(''),
    [note, explain] = useState('')
  const id = useRef(randomUUID())
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    ref.current?.showModal()
  }, [])
  const live = result?.revision === data.project.revision ? result : undefined
  async function run() {
    if (busy) return
    wait(true)
    fail('')
    try {
      const actual = Number(value)
      if (!live) {
        set(await simulate(data, field, actual))
        id.current = randomUUID()
      } else {
        await api(path(data) + '/ledgers', {
          ...command(data.project),
          command_id: id.current,
          changes: [{ field, value: actual, state: 'confirmed' }],
          note,
          expires: live.expires,
          preview: live.preview,
        })
        await refresh()
        close()
      }
    } catch (e) {
      fail(failText(e))
      if (e instanceof ApiError && [409, 410].includes(e.status)) set(undefined)
    } finally {
      wait(false)
    }
  }
  return (
    <dialog
      className="lw-trial"
      ref={ref}
      onCancel={(e) => {
        e.preventDefault()
        if (!busy) close()
      }}
    >
      <form
        onSubmit={(e) => {
          e.preventDefault()
          void run()
        }}
      >
        <div className="lw-line">
          <h3>调整{spec.label}</h3>
          <button aria-label="取消试算" type="button" disabled={busy} onClick={close}>
            <X />
          </button>
        </div>
        <div className="lw-line">
          <label>当前　{display(data, field)}</label>
          <ArrowRight />
          <input
            autoFocus
            aria-label="拟议取值"
            type="number"
            step={spec.integer ? 1 : 'any'}
            min={spec.min}
            max={spec.max}
            required
            disabled={busy || !!data.locks[field]}
            value={value}
            onChange={(e) => {
              set(undefined)
              setValue(e.target.value)
              fail('')
            }}
          />
          {spec.unit}
        </div>
        {data.locks[field] || !data.current ? (
          <p>
            请先核对锁定项或未发布的取值。
            <button
              type="button"
              onClick={() => {
                close()
                onMatrix(field)
              }}
            >
              查看项目事实
            </button>
          </p>
        ) : (
          live && (
            <>
              <Changes data={data} result={live} />
              {editable && (
                <label>
                  变更依据
                  <input
                    required
                    maxLength={800}
                    placeholder="填写本次调整原因，不沿用原出处"
                    value={note}
                    onChange={(e) => explain(e.target.value)}
                  />
                </label>
              )}
            </>
          )
        )}
        {err && <p role="alert">{err}</p>}
        <div className="lw-line lw-end">
          <button type="button" disabled={busy} onClick={close}>
            取消
          </button>
          <button
            className="primary"
            disabled={
              busy ||
              !data.current ||
              !!data.locks[field] ||
              (!!live && (!editable || !note.trim() || !live.changed.length))
            }
          >
            {busy ? '处理中…' : live ? '确认发布 v' + (live.base_ledger + 1) : '查看影响'}
          </button>
        </div>
      </form>
    </dialog>
  )
}
