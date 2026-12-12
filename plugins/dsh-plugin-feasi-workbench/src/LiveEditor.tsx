import { createContext, useContext, useEffect, useRef, useState } from 'react'
import {
  EditorContent,
  NodeViewWrapper,
  ReactNodeViewRenderer,
  useEditor,
  type NodeViewProps,
} from '@tiptap/react'
import { Extension, Node } from '@tiptap/core'
import { Plugin } from '@tiptap/pm/state'
import { Decoration, DecorationSet } from '@tiptap/pm/view'
import { ArrowUpRight, X, Hash, ListTree, LockKeyhole } from 'lucide-react'
import { InsertCitation, type EditorRef } from './LivePassage'
import type { StandardCitation } from './LiveStandards'
import { Identity } from './identity'
import { BasicWriting, FormatActions } from './editor'
import { api, type Workspace, type Section } from './api'
import type { Save } from './live-draft'
import {
  RichActions,
  RichContext,
  RichDialog,
  locate,
  richAtoms,
  type RichEdit,
  type RichTarget,
  type Reference,
} from './LiveRich'
import { richStructure } from './LiveRichTable'

export type Citation = (id: string, anchor?: string) => void
type Tools = { data: Workspace; onSource: Citation; inspect: (key: string) => void }
const Context = createContext<Tools | null>(null)
export function display(data: Workspace, key: string) {
  const c = data.ledger!.calculation,
    v = c.values[key],
    spec = data.pack.fields[key] || data.pack.metrics[key]
  if (!spec) return '需核对'
  if (v == null) return c.states[key] === 'conflict' ? '待裁定' : '待补'
  return (
    v.toLocaleString('zh-CN', { maximumFractionDigits: 8 }) +
    ' ' +
    spec.unit +
    (c.states[key] === 'assumed' ? '（假设）' : '')
  )
}
function Metric({ node }: NodeViewProps) {
  const { data, inspect } = useContext(Context)!,
    key = node.attrs.field
  const spec = data.pack.fields[key] ?? data.pack.metrics[key]
  return (
    <NodeViewWrapper as="span" className="inline" contentEditable={false}>
      <button
        title={spec?.label + ' · 查看依据与试算'}
        className={'chip' + (data.ledger?.calculation.values[key] == null ? ' lw-gap' : '')}
        onClick={() => inspect(key)}
      >
        {display(data, key)}
      </button>
    </NodeViewWrapper>
  )
}
function Evidence({ node }: NodeViewProps) {
  const { data, onSource } = useContext(Context)!,
    { sourceId, anchorId } = node.attrs
  const src = data.sources.find((s) => s.source_id === sourceId)
  return (
    <NodeViewWrapper as="span" contentEditable={false}>
      <button
        className="cite"
        title={'查看原件 · ' + (src?.name ?? '待核')}
        onClick={() => onSource(sourceId, anchorId)}
      >
        〔{anchorId}〕
      </button>
    </NodeViewWrapper>
  )
}
function bindings(data: Workspace) {
  const fields = new Set([...Object.keys(data.pack.fields), ...Object.keys(data.pack.metrics)])
  return [
    Node.create({
      name: 'metric',
      group: 'inline',
      inline: true,
      atom: true,
      marks: '',
      addAttributes: () => ({ field: { default: null, parseHTML: (e) => e.dataset.field } }),
      parseHTML: () => [
        { tag: 'span[data-field]', getAttrs: (el) => (fields.has(el.dataset.field ?? '') ? {} : false) },
      ],
      renderHTML: ({ node }) => ['span', { 'data-field': node.attrs.field }, display(data, node.attrs.field)],
      addNodeView: () => ReactNodeViewRenderer(Metric, { as: 'span' }),
    }),
    Node.create({
      name: 'source',
      group: 'inline',
      inline: true,
      atom: true,
      marks: '',
      addAttributes: () => ({
        sourceId: { default: null, parseHTML: (e) => e.dataset.source },
        anchorId: { default: null, parseHTML: (e) => e.dataset.anchor },
      }),
      parseHTML: () => [
        {
          tag: 'sup[data-source][data-anchor]',
          getAttrs: (el) => (data.sources.some((s) => s.source_id === el.dataset.source) ? {} : false),
        },
      ],
      renderHTML: ({ node }) => [
        'sup',
        { 'data-source': node.attrs.sourceId, 'data-anchor': node.attrs.anchorId },
        node.attrs.anchorId,
      ],
      addNodeView: () => ReactNodeViewRenderer(Evidence, { as: 'span' }),
    }),
  ]
}
function protect(section: Section) {
  const held = new Map(section.blocks.filter((b) => b.stale).map((b) => [b.id, b.rendered]))
  return Extension.create({
    name: 'protect',
    addProseMirrorPlugins: () => [
      new Plugin({
        filterTransaction(tr, state) {
          if (!tr.docChanged || !held.size) return true
          const remaining = new Set(held.keys())
          state.doc.forEach((n) => {
            if (held.has(n.attrs.blockId))
              tr.doc.forEach((m) => {
                if (n.eq(m)) remaining.delete(n.attrs.blockId)
              })
          })
          return !remaining.size
        },
        props: {
          decorations(state) {
            const rows: Decoration[] = []
            state.doc.forEach((n, pos) => {
              const old = held.get(n.attrs.blockId)
              if (old !== undefined)
                rows.push(
                  Decoration.node(pos, pos + n.nodeSize, {
                    class: 'lw-held',
                    contenteditable: 'false',
                    'data-held': old,
                    'aria-label': '保留原文 ' + old,
                  }),
                )
              else if (n.attrs.owner === 'human')
                rows.push(Decoration.node(pos, pos + n.nodeSize, { class: 'lw-human' }))
            })
            return DecorationSet.create(state.doc, rows)
          },
        },
      }),
    ],
  })
}
type Props = Tools & {
  editorRef: EditorRef
  citation?: StandardCitation
  clearCitation: () => void
  upload: () => void
  section: Section
  save: Save
  showNav: () => void
  active: boolean
  onMatrix: (key?: string) => void
  target?: RichTarget
  onReference?: Reference
}
export function LiveEditor({
  editorRef,
  citation,
  clearCitation,
  upload,
  data,
  section,
  save,
  inspect,
  onSource,
  showNav,
  active,
  onMatrix,
  target,
  onReference,
}: Props) {
  const canEdit = ['owner', 'editor'].includes(data.project.role) && !data.project.archived
  const old = data.cursor.section === section.id ? data.cursor : {}
  const page = useRef<HTMLDivElement>(null),
    timer = useRef<number>(0),
    ready = useRef(false)
  const [inserting, insert] = useState(false)
  const [entry, edit] = useState<RichEdit>()
  const reached = useRef<number | undefined>(undefined)
  const staged = save.pending?.sid === section.id ? save.pending.content : undefined
  const editor = useEditor({
    extensions: [
      Identity,
      BasicWriting.configure({ hardBreak: false, bulletList: {}, orderedList: {}, listItem: false }),
      ...bindings(data),
      ...richAtoms,
      ...richStructure,
      protect(section),
    ],
    content: staged ?? section.content,
    editable: canEdit,
    shouldRerenderOnTransaction: true,
    editorProps: { attributes: { role: 'textbox', 'aria-label': '报告正文' } },
    onUpdate: ({ editor }) => save.change(section.id, editor.getJSON()),
    onSelectionUpdate: () => cursor(),
  })
  useEffect(() => {
    editorRef.current = editor
    return () => {
      if (editorRef.current === editor) editorRef.current = null
    }
  }, [editorRef, editor])
  function cursor() {
    if (!editor || !active || !ready.current) return
    const { from: offset, to: end } = editor.state.selection
    const body = { section: section.id, offset, end, scroll: Math.round(page.current?.scrollTop ?? 0) }
    clearTimeout(timer.current)
    timer.current = window.setTimeout(
      () => api('/v2/projects/' + data.project.id + '/cursor', body).catch(() => {}),
      220,
    )
  }
  useEffect(() => {
    if (!editor) return
    editor.setEditable(canEdit, false)
  }, [canEdit, editor])
  useEffect(() => {
    if (!editor) return
    const frame = requestAnimationFrame(() => {
      if (old.offset !== undefined)
        editor.commands.setTextSelection({ from: old.offset, to: old.end ?? old.offset })
      if (page.current) page.current.scrollTop = old.scroll ?? 0
      ready.current = true
    })
    return () => {
      cancelAnimationFrame(frame)
      clearTimeout(timer.current)
    }
  }, [editor])
  useEffect(() => {
    if (!editor || !active || !target || reached.current === target.seq) return
    const frame = requestAnimationFrame(() => {
      if (editor.isDestroyed) return
      locate(editor, target)
      reached.current = target.seq
    })
    return () => cancelAnimationFrame(frame)
  }, [editor, active, target])
  if (!editor) return null
  const stale = section.blocks.filter((b) => b.stale)
  return (
    <Context.Provider value={{ data, inspect, onSource }}>
      <RichContext.Provider value={{ data, edit, onSource, onReference, canEdit, upload, onMatrix }}>
        <div className="lw-paper" ref={page} onScroll={cursor}>
          <div className="lw-inner">
            <div className="lw-line lw-heading">
              <button className="lw-mobile" title="目录" onClick={showNav}>
                <ListTree />
              </button>
              <h3>{section.title}</h3>
              <small role="status">{canEdit ? save.status || '稿件 v' + data.draft?.version : '只读'}</small>
            </div>
            {save.failure && (
              <div className="lw-note" role="alert">
                {save.failure}
                {save.comparison && (
                  <details open>
                    <summary>对照服务器稿件</summary>
                    {save.comparison.blocks.map((b) => (
                      <p key={b.id}>{b.rendered}</p>
                    ))}
                  </details>
                )}
                <button onClick={() => void save.flush()}>重试保存</button>
                <button onClick={() => void save.discard()}>放弃本页编辑</button>
              </div>
            )}
            {canEdit && (
              <div className="format">
                <FormatActions ed={editor} locked={false} />
                <i />
                <button aria-expanded={inserting} onClick={() => insert(!inserting)}>
                  <Hash />
                  插入数据
                </button>
                <RichActions editor={editor} />
              </div>
            )}
            {citation && canEdit && (
              <InsertCitation editor={editor} data={data} citation={citation} clear={clearCitation} />
            )}
            {entry && <RichDialog entry={entry} editor={editor} />}
            {inserting && (
              <div className="lw-bind">
                {Object.entries({ ...data.pack.fields, ...data.pack.metrics }).map(([k, s]) => (
                  <button
                    key={k}
                    onClick={() => {
                      editor
                        .chain()
                        .focus()
                        .unsetAllMarks()
                        .insertContent({ type: 'metric', attrs: { field: k } })
                        .run()
                      insert(false)
                    }}
                  >
                    {s.label} · {display(data, k)}
                  </button>
                ))}
                <button aria-label="收起数据" onClick={() => insert(false)}>
                  <X />
                </button>
              </div>
            )}
            {!data.current && (
              <p className="lw-note">
                材料或取值已变更，正文仍使用底账 v{data.ledger?.version}。
                <button onClick={() => onMatrix()}>核对变更</button>
              </p>
            )}
            {stale.map((b) => (
              <div className="lw-note" key={b.id}>
                <LockKeyhole />
                保留原文　{b.rendered}
                {b.fields.length > 0 && <p>本版取值　{b.fields.map((k) => display(data, k)).join('、')}</p>}
                {canEdit && (
                  <button
                    disabled={!!save.pending}
                    onClick={() => {
                      save.change(section.id, section.content, [b.id])
                      void save.flush()
                    }}
                  >
                    {b.fields.length ? '沿用文字并更新绑定值' : '核对后保留原文'}
                  </button>
                )}
              </div>
            ))}
            <EditorContent editor={editor} />
          </div>
        </div>
      </RichContext.Provider>
    </Context.Provider>
  )
}

export function FactDetail({
  data,
  field,
  inspect,
  onSource,
  onMatrix,
  onTrial,
  close,
}: Tools & {
  field: string
  onMatrix: (k: string) => void
  onTrial?: (key: string) => void
  close: () => void
}) {
  const ledger = data.ledger!,
    fact = ledger.facts[field],
    calc = ledger.calculation,
    formula = calc.formulas[field]
  const labels = { ...data.pack.fields, ...data.pack.metrics }
  const source = fact?.source_id && data.sources.find((s) => s.source_id === fact.source_id)
  return (
    <div className="lw-detail">
      <div className="lw-line">
        <strong>{labels[field].label}</strong>
        <button aria-label="收起依据" onClick={close}>
          <X />
        </button>
      </div>
      <h3>{display(data, field)}</h3>
      {formula ? (
        <>
          <p>
            {formula.inputs.map((k) => labels[k].label).join(formula.op === 'divide' ? ' ÷ ' : ' × ')}
            {Number(formula.factor) !== 1 ? ' × ' + formula.factor : ''}
            {formula.offset ? ' + ' + formula.offset : ''}
          </p>
          {formula.inputs.map((k) => (
            <button className="lw-row" key={k} onClick={() => inspect(k)}>
              {labels[k].label}
              <span>{display(data, k)}</span>
            </button>
          ))}
          <small>
            四舍五入至 {formula.places} 位小数 · {formula.rule}
          </small>
        </>
      ) : (
        <>
          {fact.note && <p>{fact.note}</p>}
          {source && (
            <button className="lw-link" onClick={() => onSource(source.source_id, fact.anchor_id)}>
              {source.name} · v{source.version}
              <ArrowUpRight />
            </button>
          )}
          {onTrial && (
            <button className="secondary" onClick={() => onTrial(field)}>
              调整取值
            </button>
          )}
          <button className={onTrial ? 'lw-link' : 'secondary'} onClick={() => onMatrix(field)}>
            {onTrial ? '项目事实' : fact.value == null ? '补充取值' : '核对与试算'}
          </button>
        </>
      )}
    </div>
  )
}
