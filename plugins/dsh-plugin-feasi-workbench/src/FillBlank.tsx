import { useEffect, useState } from 'react'
import type { Editor } from '@tiptap/core'
import { api, type Workspace } from './api'

type Anchor = { id: string; label: string; text: string; manual?: boolean }

export function FillBlank({
  data,
  pos,
  editor,
  field,
  close,
  upload,
  onMatrix,
}: {
  data: Workspace
  editor: Editor
  pos: number
  field?: string
  close: () => void
  upload?: () => void
  onMatrix?: (key?: string) => void
}) {
  const [source, pickSource] = useState('')
  const [anchors, setAnchors] = useState<Anchor[]>([])
  const [anchor, pickAnchor] = useState('')
  const [text, change] = useState('')
  const [error, fail] = useState('')
  const [loading, wait] = useState(false)
  const options = data.sources.filter(
    (s) => s.kind === 'client' && !data.sources.some((v) => v.name === s.name && v.version > s.version),
  )
  const selected = anchors.find((a) => a.id === anchor)
  const key = field || ''
  const calc = data.ledger?.calculation
  const metric = data.pack.fields[key] ?? data.pack.metrics[key]
  const [initial] = useState(() => editor.state.doc.nodeAt(pos))
  useEffect(() => {
    if (!source) return
    const ctl = new AbortController()
    wait(true)
    api<{ anchors: Anchor[] }>(
      '/v2/projects/' + data.project.id + '/sources/' + source,
      undefined,
      'GET',
      ctl.signal,
    )
      .then((result) => {
        if (!ctl.signal.aborted) setAnchors(result.anchors.filter((a) => !a.manual && a.text.trim()))
      })
      .catch(() => {
        if (!ctl.signal.aborted) fail('读取原件失败，请重新选择。')
      })
      .finally(() => {
        if (!ctl.signal.aborted) wait(false)
      })
    return () => ctl.abort()
  }, [source, data.project.id])
  function replace(bound: boolean) {
    if (editor.isDestroyed || !editor.isEditable || !initial || editor.state.doc.nodeAt(pos) !== initial)
      return fail('留白位置已变化，请关闭后重新打开。')
    const { doc } = editor.state
    const model = editor.schema
    const nodes = bound
      ? [model.nodes.metric.create({ field })]
      : [
          model.text(text.trim()),
          ...(selected ? [model.nodes.source.create({ sourceId: source, anchorId: selected.id })] : []),
        ]
    editor.view.dispatch(editor.state.tr.replaceWith(pos, pos + initial.nodeSize, nodes).scrollIntoView())
    if (doc === editor.state.doc) return fail('请先核对这一段的保留意见。')
    close()
    editor.commands.focus()
  }
  return (
    <div className="lr-complete">
      {metric &&
        (calc?.states[key] === 'confirmed' || calc?.states[key] === 'derived') &&
        calc.values[key] != null && (
          <button type="button" className="lw-link" onClick={() => replace(true)}>
            用本版{metric.label}补入 · {calc.values[key]} {metric.unit}
          </button>
        )}
      {metric && onMatrix && (
        <button
          type="button"
          onClick={() => {
            close()
            onMatrix(key)
          }}
        >
          核对关联指标
        </button>
      )}
      <details>
        <summary>补写这处留白</summary>
        <label>
          已归档的项目资料
          <select
            value={source}
            onChange={(e) => {
              pickSource(e.target.value)
              pickAnchor('')
              setAnchors([])
              fail('')
              wait(false)
            }}
          >
            <option value="">手工补写</option>
            {options.map((s) => (
              <option key={s.source_id} value={s.source_id}>
                {s.name} · v{s.version}
              </option>
            ))}
          </select>
        </label>
        {source && (
          <label>
            原文位置
            <select value={anchor} onChange={(e) => pickAnchor(e.target.value)}>
              <option value="">
                {loading ? '读取中…' : anchors.length ? '请选择原文位置' : '请先到资料归档摘录原文'}
              </option>
              {anchors.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.label} · {a.text.slice(0, 55)}
                </option>
              ))}
            </select>
          </label>
        )}
        {selected && <p className="lw-excerpt">{selected.text}</p>}
        <label>
          补写内容
          <textarea value={text} rows={3} maxLength={4000} onChange={(e) => change(e.target.value)} />
        </label>
        <button
          type="button"
          className="primary"
          disabled={!text.trim() || (!!source && !selected)}
          onClick={() => replace(false)}
        >
          仅替换这处留白
        </button>
        {upload && (
          <button
            type="button"
            onClick={() => {
              close()
              upload()
            }}
          >
            上传或摘录资料
          </button>
        )}
      </details>
      {error && <p role="alert">{error}</p>}
    </div>
  )
}
