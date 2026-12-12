import { useState, type RefObject } from 'react'
import { type Editor } from '@tiptap/core'
import type { Workspace } from './api'
import type { StandardCitation } from './LiveStandards'

export type EditorRef = RefObject<Editor | null>

export function prepareRewrite(ref: EditorRef, data: Workspace) {
  const ed = ref.current
  if (!ed?.isEditable || ed.isDestroyed || ed.view.composing) return
  const { doc, selection } = ed.state
  const { from, to, $from, $to } = selection
  if (selection.empty || !$from.sameParent($to) || !$from.parent.isTextblock || to - from > 1500) return
  const slice = doc.slice(from, to).content
  const original = slice.firstChild
  if (!original?.isText || !original.text || slice.childCount !== 1 || !original.text.trim()) return
  const block = $from.node(1).attrs.blockId
  const record = data.draft?.sections.flatMap((s) => s.blocks).find((b) => b.id === block)
  if (record?.stale || /[0-9０-９“”「」]/.test(original.text)) return
  const left = $from.parent.textBetween(0, $from.parentOffset, '', '\ufffc')
  if (left.lastIndexOf('“') > left.lastIndexOf('”') || left.lastIndexOf('「') > left.lastIndexOf('」')) return
  const before = original.text
  const after = before
    .replace(/在目前阶段|在现阶段/g, '目前')
    .replace(/有必要对(.{1,32}?)进行复核/g, '需复核$1')
    .replace(/进行(分析|复核|测算|核实|校核|论证|研究)/g, '$1')
    .replace(/进一步加强对(.{1,24}?)的管理/g, '加强$1管理')
    .replace(/综合考虑到/g, '综合考虑')
    .replace(/以及其他相关/g, '及相关')
    .replace(/需要进一步/g, '还需')
    .replace(/，因此，/g, '，因此')
    .replace(/。{2,}/g, '。')
  return {
    before,
    after,
    apply(next: string) {
      if (ed.isDestroyed || !ed.isEditable || ref.current !== ed || ed.view.composing || ed.state.doc !== doc)
        return '原稿或选区所在章节已变化，请重新选段。'
      const text = next.trim()
      if (!text || text === before || /[\r\n0-9０-９“”「」]/.test(text))
        return '请核对文字。数字请用插入数据，引文请从技术标准插入。'
      ed.view.dispatch(
        ed.state.tr.replaceWith(from, to, ed.schema.text(text, original.marks)).scrollIntoView(),
      )
      if (ed.state.doc === doc) return '该处受保护，请先核对旧值。'
      ed.commands.focus()
      return ''
    },
  }
}
export type Rewrite = NonNullable<ReturnType<typeof prepareRewrite>>
export function ReviewRewrite({ draft }: { draft: Rewrite }) {
  const [value, change] = useState(draft.after)
  const [error, fail] = useState('')
  const [result, finish] = useState('')
  if (result) return <p>{result}</p>
  return (
    <div>
      <p>原文　{draft.before}</p>
      <textarea
        aria-label="改写建议"
        rows={4}
        maxLength={1500}
        value={value}
        onChange={(e) => {
          change(e.target.value)
          fail('')
        }}
      />
      {error && <p role="alert">{error}</p>}
      <button
        disabled={!value.trim() || value === draft.before}
        onClick={() => {
          const msg = draft.apply(value)
          if (msg) fail(msg)
          else finish('已替换选段，可在正文撤销。')
        }}
      >
        替换选段
      </button>
      <button onClick={() => finish('已保留原文。')}>保留原文</button>
    </div>
  )
}

export function InsertCitation({
  citation: c,
  editor,
  data,
  clear,
}: {
  citation: StandardCitation
  editor: Editor
  data: Workspace
  clear: () => void
}) {
  const [err, fail] = useState('')
  const valid =
    c.revision === data.project.revision &&
    data.sources.some((s) => s.source_id === c.source_id && s.sha256 === c.source_sha256)
  const openQuote = c.text.includes('”') ? '「' : '“'
  const closeQuote = openQuote === '「' ? '」' : '”'
  function add(includeText: boolean) {
    if (!editor.isEditable || editor.isDestroyed || !valid || editor.view.composing) return
    const { doc, selection } = editor.state
    const end = selection.to
    if (!selection.$to.parent.isTextblock) return fail('请先在正文段落内点选插入位置。')
    const nodes = [
      ...(includeText ? [editor.schema.text(openQuote + c.text + closeQuote)] : []),
      editor.schema.nodes.source.create({ sourceId: c.source_id, anchorId: c.anchor_id }),
    ]
    editor.view.dispatch(editor.state.tr.insert(end, nodes).scrollIntoView())
    if (editor.state.doc === doc) return fail('这段文字正在等待核对，请先选其他位置。')
    editor.commands.focus()
    clear()
  }
  return (
    <div className="lw-note" aria-label="插入标准">
      <strong>
        {c.name}　{c.edition || c.label}
      </strong>
      <p className="lw-excerpt">{c.text}</p>
      {valid ? (
        <>
          <span>在光标或选区后插入　</span>
          <button onClick={() => add(true)} disabled={c.text.includes(closeQuote) || c.text.length > 4000}>
            插入原文与出处
          </button>
          <button onClick={() => add(false)}>仅插入出处</button>
        </>
      ) : (
        <span>项目已变化，请回技术标准重新选择原文。</span>
      )}
      <button onClick={clear}>取消引用</button>
      {err && <p role="alert">{err}</p>}
    </div>
  )
}
