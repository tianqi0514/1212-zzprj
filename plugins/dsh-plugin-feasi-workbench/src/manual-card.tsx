import { useState, useEffect, useRef } from 'react'
import { CircleAlert, ChevronRight, X } from 'lucide-react'
import type { Editor } from '@tiptap/core'
import { closeHistory } from '@tiptap/pm/history'
import { manualFindings, recommendation, type ManualFinding } from './manual.ts'
import type { Book } from './domain.ts'
import './manual.css'

export type AuditProps = {
  book: Book
  chapterIndex: number
  keep: (item: ManualFinding, reason: string) => void
}
export function ManualCard({ book, chapterIndex: i, keep, editor }: { editor: Editor } & AuditProps) {
  const [active, open] = useState<ManualFinding | null>(null)
  const [keeping, setKeeping] = useState(false)
  const [reason, setReason] = useState('')
  const panel = useRef<HTMLDivElement>(null)
  const findings = manualFindings(book, i)
  const locked = !!book.chapters[i].lockedAt
  const index =
    active?.revision === book.revision
      ? findings.findIndex((f) => f.id === active.id && f.blockBase === active.blockBase)
      : -1
  const item = findings[index]
  function locate(f: ManualFinding) {
    const doc = editor.state.doc
    if (f.blockIndex >= doc.childCount || doc.child(f.blockIndex).attrs.blockId !== f.blockId) return
    let from = f.start + 1
    for (let idx = 0; idx < f.blockIndex; idx++) from += doc.child(idx).nodeSize
    const to = from + f.end - f.start
    if (to > doc.content.size || doc.textBetween(from, to, '', '\ufffc') !== f.text) return
    return { from, to }
  }
  function select(f: ManualFinding) {
    const range = locate(f)
    if (!range) return
    open(f)
    setKeeping(false)
    setReason('')
    editor.chain().focus().setTextSelection(range).scrollIntoView().run()
  }
  useEffect(() => {
    if (!active) return
    const id = requestAnimationFrame(() => panel.current?.scrollIntoView({ block: 'nearest' }))
    return () => cancelAnimationFrame(id)
  }, [active, keeping])
  if (!findings.length) return null
  if (!item)
    return (
      <button className="manual-hint" onClick={() => select(findings[0])}>
        <CircleAlert />
        核对手写值 · {findings.length} 处<ChevronRight />
      </button>
    )
  function accept() {
    const range = locate(item)
    if (!range || !item.metric || !item.value || locked) return
    const { state, view } = editor
    const replacement = state.schema.nodes.metric.create(
      { field: item.metric },
      undefined,
      state.doc.resolve(range.from).marks(),
    )
    const tr = closeHistory(state.tr).replaceWith(range.from, range.to, replacement)
    view.dispatch(tr.scrollIntoView())
    view.dispatch(closeHistory(view.state.tr))
    open(null)
  }
  const offset = item.sentenceStart
  return (
    <div ref={panel} className="manual-card">
      <div>
        <b>
          第 {item.blockIndex + 1} 段 · 手写值 {index + 1}/{findings.length}
        </b>
        <button onClick={() => open(null)} aria-label="稍后处理" title="稍后处理">
          <X />
        </button>
      </div>
      <p>
        {item.sentence.slice(0, offset)}
        <mark>{item.text}</mark>
        {item.sentence.slice(offset + item.text.length)}
      </p>
      <p>
        {recommendation(item)} {item.value && <strong>{item.value}</strong>}
      </p>
      {locked ? (
        <p>解锁本章后可处理</p>
      ) : keeping ? (
        <form
          onSubmit={(e) => {
            e.preventDefault()
            if (reason.trim()) {
              keep(item, reason)
              open(null)
            }
          }}
        >
          <input
            aria-label="保留依据"
            placeholder="请注明原方案出处或保留理由"
            autoFocus
            maxLength={240}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
          <div>
            <button type="button" onClick={() => setKeeping(false)}>
              返回
            </button>
            <button className="primary" disabled={!reason.trim()}>
              确认保留
            </button>
          </div>
        </form>
      ) : (
        <div>
          <button
            onClick={() => {
              select(item)
              open(null)
            }}
          >
            编辑原句
          </button>
          <button onClick={() => setKeeping(true)}>保留原文</button>
          {item.value && (
            <button className="primary" onClick={accept}>
              接受并绑定
            </button>
          )}
        </div>
      )}
      {findings.length > 1 && (
        <button onClick={() => select(findings[(index + 1) % findings.length])}>
          下一处
          <ChevronRight />
        </button>
      )}
    </div>
  )
}
