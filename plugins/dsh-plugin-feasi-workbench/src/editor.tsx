import { createContext, useContext } from 'react'
import {
  EditorContent,
  NodeViewWrapper,
  useEditor,
  ReactNodeViewRenderer,
  type NodeViewProps,
} from '@tiptap/react'
import { Node, type JSONContent } from '@tiptap/core'
import { Identity } from './identity'
import { ManualCard, type AuditProps } from './manual-card'
import StarterKit from '@tiptap/starter-kit'
import { Bold, Italic, Undo2, Redo2, LockKeyhole, LockKeyholeOpen } from 'lucide-react'
import { calc, fmt, info, metrics, clauses, type Input, type Metric } from './domain.ts'

type Tools = { facts: Input; inspect: (key: Metric) => void; cite: (n: number) => void }
const Context = createContext<Tools | null>(null)
function Value({ node }: NodeViewProps) {
  const ctx = useContext(Context)!,
    key = node.attrs.field as Metric
  return (
    <NodeViewWrapper as="span" className="inline">
      <button className="chip" title={info[key][0] + ' · 查看依据'} onClick={() => ctx.inspect(key)}>
        {fmt(calc(ctx.facts)[key], key)}
      </button>
    </NodeViewWrapper>
  )
}
function Cite({ node }: NodeViewProps) {
  const ctx = useContext(Context)!,
    n = node.attrs.ref as number
  return (
    <NodeViewWrapper as="span" className="inline">
      <button className="cite" title="查看引用" onClick={() => ctx.cite(n)}>
        {n}
      </button>
    </NodeViewWrapper>
  )
}
const MetricNode = Node.create({
  name: 'metric',
  group: 'inline',
  inline: true,
  atom: true,
  addAttributes: () => ({ field: { default: 'classes', parseHTML: (el) => el.dataset.field } }),
  parseHTML: () => [
    {
      tag: 'span[data-field]',
      getAttrs: (el) => (metrics.includes(el.dataset.field as Metric) ? {} : false),
    },
  ],
  renderHTML: ({ node }) => ['span', { 'data-field': node.attrs.field }, info[node.attrs.field as Metric][0]],
  addNodeView: () => ReactNodeViewRenderer(Value, { as: 'span' }),
})
const SourceNode = Node.create({
  name: 'source',
  group: 'inline',
  inline: true,
  atom: true,
  addAttributes: () => ({ ref: { default: 1, parseHTML: (el) => Number(el.dataset.ref) } }),
  parseHTML: () => [
    {
      tag: 'sup[data-ref]',
      getAttrs: (el) => (clauses[Number(el.dataset.ref) - 1] ? {} : false),
    },
  ],
  renderHTML: ({ node }) => ['sup', { 'data-ref': node.attrs.ref }, String(node.attrs.ref)],
  addNodeView: () => ReactNodeViewRenderer(Cite, { as: 'span' }),
})
export const BasicWriting = StarterKit.configure({
  heading: { levels: [2] },
  bulletList: false,
  orderedList: false,
  blockquote: false,
  codeBlock: false,
  code: false,
  horizontalRule: false,
  strike: false,
  link: false,
  underline: false,
})

export function FormatActions({ ed, locked }: { ed: import('@tiptap/core').Editor; locked: boolean }) {
  return (
    <>
      {' '}
      <button
        title="撤销"
        disabled={locked || !ed.can().undo()}
        onClick={() => ed.chain().focus().undo().run()}
      >
        <Undo2 />
      </button>
      <button
        title="重做"
        disabled={locked || !ed.can().redo()}
        onClick={() => ed.chain().focus().redo().run()}
      >
        <Redo2 />
      </button>
      <i />
      <button
        className={'txt ' + (ed.isActive('heading') ? 'picked' : '')}
        disabled={locked}
        onClick={() => ed.chain().focus().toggleHeading({ level: 2 }).run()}
        title="切换正文与二级标题"
      >
        {ed.isActive('heading') ? '二级标题' : '正文'}
      </button>
      <i />
      <button
        className={ed.isActive('bold') ? 'picked' : ''}
        disabled={locked}
        title="加粗"
        onClick={() => ed.chain().focus().toggleBold().run()}
      >
        <Bold />
      </button>
      <button
        className={ed.isActive('italic') ? 'picked' : ''}
        disabled={locked}
        title="斜体"
        onClick={() => ed.chain().focus().toggleItalic().run()}
      >
        <Italic />
      </button>
    </>
  )
}

const extensions = [Identity, BasicWriting, MetricNode, SourceNode]
export function Manuscript(
  props: Tools &
    AuditProps & {
      body: JSONContent
      locked: boolean
      needsMerge: boolean
      onLock: () => void
      onEdit: (body: JSONContent) => void
    },
) {
  const ed = useEditor({
    extensions,
    content: props.body,
    editable: !props.locked,
    shouldRerenderOnTransaction: true,
    editorProps: { attributes: { 'aria-label': '报告正文', role: 'textbox' } },
    onUpdate: ({ editor }) => props.onEdit(editor.getJSON()),
  })
  if (!ed) return null
  return (
    <Context.Provider value={props}>
      <div className="format">
        <FormatActions ed={ed} locked={props.locked} />
        <button
          className={'txt lock ' + (props.locked ? 'picked' : '')}
          title={props.locked ? '解除锁定或处理变更' : '固定本章当前取值'}
          onClick={props.onLock}
        >
          {props.locked ? <LockKeyhole /> : <LockKeyholeOpen />}
          {props.needsMerge ? '核对锁定值' : props.locked ? '解锁本章' : '锁定本章'}
        </button>
      </div>
      <EditorContent editor={ed} />
      <ManualCard editor={ed} book={props.book} chapterIndex={props.chapterIndex} keep={props.keep} />
    </Context.Provider>
  )
}
