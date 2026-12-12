import { workbenchFetch } from './runtime.ts'
import { createContext, useContext, useEffect, useRef, useState, type FormEvent } from 'react'
import { Node, type Editor } from '@tiptap/core'
import { NodeViewWrapper, ReactNodeViewRenderer, type NodeViewProps } from '@tiptap/react'
import { ArrowUpRight, BookOpenText, Image as Picture, Link2, Pencil, SquareDashed, X } from 'lucide-react'
import { accountHeader, type Workspace } from './api'
import { insertGrid, ListActions, TableActions } from './LiveRichTable'
import { FillBlank } from './FillBlank'
import './LiveRich.css'

const names = {
  footnote: '脚注',
  crossReference: '交叉引用',
  blank: '资料留白',
  image: '图片',
  table: '表格',
}
type Kind = keyof typeof names
export type RichEdit = { kind: Kind; pos?: number }
export type RichTarget = {
  block: string
  start?: number
  end?: number
  seq: number
  cell?: string
  item?: number
  paragraph?: number
}
export type Reference = (sid: string, block?: string) => void
type Controls = {
  data: Workspace
  edit: (value?: RichEdit) => void
  onSource: (id: string) => void
  onReference?: Reference
  canEdit: boolean
  onMatrix?: (key?: string) => void
  upload?: () => void
}
export const RichContext = createContext<Controls | null>(null)
function useTools() {
  return useContext(RichContext)!
}

function Inline({ node, getPos }: NodeViewProps) {
  const { data, edit } = useTools()
  const kind = node.type.name as Kind
  const a = node.attrs
  const section = data.draft?.sections.find((s) => s.id === a.sectionId)
  const target = section?.blocks.find((b) => b.id === a.blockId)
  const title =
    kind === 'footnote'
      ? a.text
      : kind === 'blank'
        ? [a.label, a.owner, a.reason].filter(Boolean).join(' · ')
        : target?.rendered || section?.title
  const label =
    kind === 'footnote'
      ? '注'
      : kind === 'blank'
        ? '待补 · ' + a.label
        : '见' + (section?.title || '待核章节')
  return (
    <NodeViewWrapper as="span" contentEditable={false}>
      <button
        className={'lr-' + kind}
        title={title}
        aria-label={names[kind] + ' · ' + title}
        onClick={() => edit({ kind, pos: getPos() })}
      >
        {label}
      </button>
    </NodeViewWrapper>
  )
}

const raster = /\.(?:jpe?g|png|webp)$/i
function Figure({ node, getPos }: NodeViewProps) {
  const { data, onSource, edit, canEdit } = useTools()
  const { sourceId, caption, alt } = node.attrs
  const asset = data.sources.find((s) => s.source_id === sourceId && raster.test(s.name))
  const pid = data.project.id
  const [image, show] = useState<{ id: string; url: string }>()
  useEffect(() => {
    if (!asset) return
    const ctl = new AbortController()
    let url = ''
    async function load() {
      const res = await workbenchFetch('/v2/projects/' + pid + '/sources/' + encodeURIComponent(sourceId) + '/file', {
        credentials: 'same-origin',
        cache: 'no-store',
        signal: ctl.signal,
        headers: { ...accountHeader(), 'X-Workbench': 'v2' },
      })
      if (!res.ok) throw new Error('图片原件不可用')
      const bytes = await res.arrayBuffer()
      if (ctl.signal.aborted) return
      const format = asset!.name.split('.').pop()!.toLowerCase()
      url = URL.createObjectURL(new Blob([bytes], { type: 'image/' + (format === 'jpg' ? 'jpeg' : format) }))
      show({ id: sourceId, url })
    }
    void load().catch(() => {
      if (!ctl.signal.aborted) show({ id: sourceId, url: '' })
    })
    return () => {
      ctl.abort()
      if (url) URL.revokeObjectURL(url)
    }
  }, [pid, sourceId, asset?.name])
  const pending = asset && image?.id !== sourceId
  return (
    <NodeViewWrapper
      as="figure"
      contentEditable={false}
      className="lr-figure"
      data-block-id={node.attrs.blockId}
    >
      <button className="lr-preview" title="查看图片原件" onClick={() => onSource(sourceId)}>
        {pending ? (
          '正在读取插图…'
        ) : asset && image?.url ? (
          <img src={image.url} alt={alt || caption} onError={() => show({ id: sourceId, url: '' })} />
        ) : (
          '无法预览，请查看归档原件'
        )}
      </button>
      <figcaption>
        {caption}
        {canEdit && (
          <button title="编辑图片与题注" onClick={() => edit({ kind: 'image', pos: getPos() })}>
            <Pencil />
          </button>
        )}
      </figcaption>
      {asset && (
        <button className="lr-file" onClick={() => onSource(sourceId)}>
          {asset.name} · v{asset.version}
          <ArrowUpRight />
        </button>
      )}
    </NodeViewWrapper>
  )
}

function atom(name: Kind, keys: string[]) {
  const inline = name !== 'image'
  return Node.create({
    name,
    inline,
    group: inline ? 'inline' : 'block',
    atom: true,
    marks: '',
    addAttributes: () => Object.fromEntries(keys.map((k) => [k, { default: null, renderHTML: () => ({}) }])),
    renderHTML: ({ node }) => [
      inline ? 'span' : 'figure',
      {},
      node.attrs.text || node.attrs.label || node.attrs.caption || node.attrs.sectionId || '',
    ],
    addNodeView: () => ReactNodeViewRenderer(inline ? Inline : Figure, { as: inline ? 'span' : 'div' }),
  })
}
export const richAtoms = [
  atom('footnote', ['text']),
  atom('blank', ['label', 'field', 'owner', 'reason']),
  atom('crossReference', ['sectionId', 'blockId']),
  atom('image', ['sourceId', 'caption', 'alt']),
]

export function RichActions({ editor }: { editor: Editor }) {
  const { edit } = useTools()
  return (
    <>
      <ListActions editor={editor} />
      <i />
      <button title="插入脚注" onClick={() => edit({ kind: 'footnote' })}>
        <BookOpenText />
      </button>
      <button title="插入交叉引用" onClick={() => edit({ kind: 'crossReference' })}>
        <Link2 />
      </button>
      <button title="插入资料留白" onClick={() => edit({ kind: 'blank' })}>
        <SquareDashed />
      </button>
      <button
        title="插入图片"
        disabled={editor.isActive('table') || editor.isActive('listItem')}
        onClick={() => edit({ kind: 'image' })}
      >
        <Picture />
      </button>
      <TableActions editor={editor} edit={(pos) => edit({ kind: 'table', pos })} />
    </>
  )
}

export function RichDialog({ editor, entry }: { editor: Editor; entry: RichEdit }) {
  const { kind, pos } = entry
  const { data, edit, onReference, canEdit, upload, onMatrix } = useTools()
  const dialog = useRef<HTMLDialogElement>(null)
  const existing = pos === undefined ? null : editor.state.doc.nodeAt(pos)
  const values = existing?.attrs || {}
  const sections = data.draft?.sections ?? []
  const [sid, setSid] = useState<string>(values.sectionId || sections[0]?.id || '')
  const [bid, setBid] = useState<string>(values.blockId ?? '')
  const images = data.sources.filter(
    (s) =>
      raster.test(s.name) &&
      (s.source_id === values.sourceId ||
        !data.sources.some((other) => other.name === s.name && other.version > s.version)),
  )
  const [failure, fail] = useState('')
  const targets = sections.find((s) => s.id === sid)?.blocks ?? []
  const $here = pos !== undefined ? editor.state.doc.resolve(pos) : editor.state.selection.$from
  const thisBlock = $here.depth ? $here.node(1).attrs.blockId : null
  const close = () => edit()
  useEffect(() => {
    const el = dialog.current!
    el.showModal()
    return () => el.close()
  }, [])
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!canEdit) return
    const fields = new FormData(event.currentTarget)
    const value = (key: string) => String(fields.get(key) ?? '').trim()
    const attrs: Record<string, string | null> = {}
    for (const [key] of fields.entries()) if (!['rows', 'cols'].includes(key)) attrs[key] = value(key) || null
    if (kind === 'crossReference') {
      attrs.sectionId = sid
      attrs.blockId = bid || null
    }
    if (
      (kind === 'footnote' && !attrs.text) ||
      (kind === 'image' && (!attrs.caption || !attrs.sourceId)) ||
      (kind === 'blank' && !attrs.label)
    ) {
      fail('请填写完整内容。')
      return
    }
    let ok = false
    if (pos !== undefined && existing && existing.type.name === kind) {
      const tr = editor.state.tr.setNodeMarkup(pos, undefined, { ...values, ...attrs })
      editor.view.dispatch(tr)
      ok = true
    } else if (kind === 'table') {
      ok = insertGrid(editor, value('caption'), Number(value('rows')), Number(value('cols')))
    } else {
      ok = editor.chain().focus().unsetAllMarks().insertContent({ type: kind, attrs }).run()
    }
    if (!ok) return fail('当前位置不支持这个操作。')
    close()
    editor.commands.focus()
  }
  return (
    <dialog ref={dialog} className="lr-dialog" aria-label={names[kind]} onCancel={close}>
      <form onSubmit={submit}>
        <header>
          <strong>{kind === 'table' && existing ? '表题' : names[kind]}</strong>
          <button type="button" aria-label="关闭" onClick={close}>
            <X />
          </button>
        </header>
        {kind === 'blank' && existing && pos !== undefined && canEdit && (
          <FillBlank {...{ data, editor, pos, close, upload, onMatrix }} field={values.field} />
        )}
        <fieldset disabled={!canEdit}>
          {kind === 'footnote' && (
            <label>
              脚注内容
              <textarea required name="text" rows={4} maxLength={4000} defaultValue={values.text} />
            </label>
          )}
          {kind === 'blank' && (
            <>
              <label>
                待补资料
                <input required name="label" defaultValue={values.label} maxLength={240} />
              </label>
              <label>
                关联指标
                <select name="field" defaultValue={values.field ?? ''}>
                  <option value="">无需绑定指标</option>
                  {Object.entries({ ...data.pack.fields, ...data.pack.metrics }).map(([k, m]) => (
                    <option key={k} value={k}>
                      {m.label}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                责任人
                <input name="owner" defaultValue={values.owner} maxLength={500} />
              </label>
              <label>
                内部说明
                <textarea name="reason" rows={2} defaultValue={values.reason} maxLength={500} />
              </label>
            </>
          )}
          {kind === 'crossReference' && (
            <>
              <label>
                目标章节
                <select
                  value={sid}
                  onChange={(e) => {
                    setSid(e.target.value)
                    setBid('')
                  }}
                >
                  {sections.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.title}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                目标段落
                <select value={bid} onChange={(e) => setBid(e.target.value)}>
                  <option value="">章节开头</option>
                  {targets
                    .filter((b) => b.id !== thisBlock && b.rendered.trim())
                    .map((b) => (
                      <option key={b.id} value={b.id}>
                        {b.rendered.slice(0, 65)}
                      </option>
                    ))}
                </select>
              </label>
            </>
          )}
          {kind === 'image' &&
            (images.length ? (
              <>
                <label>
                  归档原图
                  <select name="sourceId" required defaultValue={values.sourceId}>
                    {images.map((s) => (
                      <option value={s.source_id} key={s.source_id}>
                        {s.name} · v{s.version}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  题注
                  <input name="caption" required maxLength={500} defaultValue={values.caption} />
                </label>
                <label>
                  替代文字
                  <input name="alt" maxLength={500} defaultValue={values.alt} />
                </label>
              </>
            ) : (
              <p>请先在资料归档中上传 PNG、JPG 或 WebP 图片。</p>
            ))}
          {kind === 'table' && (
            <>
              <label>
                表题
                <input name="caption" maxLength={500} defaultValue={values.caption} />
              </label>
              {!existing && (
                <div className="lr-dimensions">
                  <label>
                    行数（含表头）
                    <input type="number" name="rows" min={1} max={100} defaultValue={3} required />
                  </label>
                  <label>
                    列数
                    <input type="number" name="cols" min={1} max={16} defaultValue={3} required />
                  </label>
                </div>
              )}
            </>
          )}
        </fieldset>
        {failure && <p role="alert">{failure}</p>}
        <div className="lr-actions">
          {canEdit && existing && kind !== 'table' && pos !== undefined && (
            <button
              type="button"
              className="danger"
              onClick={() => {
                editor
                  .chain()
                  .focus()
                  .deleteRange({ from: pos, to: pos + existing.nodeSize })
                  .run()
                close()
              }}
            >
              移除
            </button>
          )}
          {kind === 'crossReference' && onReference && existing && (
            <button
              type="button"
              onClick={() => {
                close()
                onReference(sid, bid || undefined)
              }}
            >
              前往引用
              <ArrowUpRight />
            </button>
          )}
          <span />
          <button type="button" onClick={close}>
            {canEdit ? '取消' : '关闭窗口'}
          </button>
          {canEdit && (kind !== 'image' || images.length > 0) && (
            <button type="submit" className="primary">
              {existing ? '保存' : '插入'}
            </button>
          )}
        </div>
      </form>
    </dialog>
  )
}

// Editor offsets are UTF-16 units within a paragraph, even inside an identified cell.
export function locate(editor: Editor, target: RichTarget) {
  let position = -1
  let first = -1
  let size = 0
  editor.state.doc.forEach((block, offset) => {
    if (block.attrs.blockId !== target.block) return
    position = offset
    if (block.isTextblock) {
      first = offset + 1
      size = block.content.size
      return
    }
    let container: import('@tiptap/pm/model').Node | undefined
    block.descendants((child, pos, parent, index) => {
      if (
        (child.attrs.cellId && child.attrs.cellId === target.cell) ||
        (child.type.name === 'listItem' && index === target.item)
      )
        container = child
      if (!child.isTextblock || first !== -1) return
      if (
        (target.cell || target.item !== undefined) &&
        (parent !== container || index !== (target.paragraph ?? 0))
      )
        return
      first = offset + pos + 2
      size = child.content.size
    })
  })
  if (position < 0) return
  if (first >= 0) {
    const start = Math.min(size, Math.max(0, target.start ?? 0))
    const end = Math.min(size, Math.max(start, target.end ?? start))
    editor.commands.setTextSelection({ from: first + start, to: first + end })
  } else editor.commands.setNodeSelection(position)
  const el = editor.view.nodeDOM(position)
  const selected = first >= 0 ? editor.view.domAtPos(first).node : null
  const dest = selected instanceof HTMLElement ? selected : el
  if (dest instanceof HTMLElement) {
    dest.scrollIntoView({ block: 'center' })
    dest.animate([{ backgroundColor: '#dfeafd' }, { backgroundColor: 'transparent' }], { duration: 1550 })
  }
}
