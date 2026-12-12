import { workbenchFetch } from './runtime.ts'
import { useEffect, useRef, useState, type PointerEvent } from 'react'
import { X } from 'lucide-react'
import {
  accountHeader,
  api,
  ApiError,
  command,
  type Asset,
  type Candidate,
  type Industry,
  type Project,
} from './api'
import './manual-evidence.css'

type Box = [number, number, number, number]
export type EvidenceAnchor = {
  id: string
  label: string
  text: string
  text_sha256: string
  manual?: boolean
  page?: number
  box?: Box
  manual_entry?: boolean
  parent_id?: string
  origin_start?: number
  origin_end?: number
  recorded_by?: string
}
type Args = {
  url: string
  source: Asset
  anchor: EvidenceAnchor
  project: Project
  pack?: Industry
  editable: boolean
  close: () => void
  refresh: () => Promise<Project>
  saved: (anchor: EvidenceAnchor, candidate: Candidate) => void
}
const round = (n: number) => Math.round(n * 10000) / 10000
const clamp = (n: number) => Math.min(1, Math.max(0, n))
const legal = ([x, y, w, h]: Box) => x >= 0 && y >= 0 && w > 0 && h > 0 && x + w <= 1 && y + h <= 1
const errorText = (e: unknown) => (e instanceof ApiError ? e.message : '连接中断，请重试。')
function Sheet({
  url,
  box,
  change,
  editable,
}: {
  url: string
  box: Box
  change: (box: Box) => void
  editable: boolean
}) {
  const [href, show] = useState('')
  const [error, warn] = useState('')
  const [zoom, scale] = useState(1)
  const [retry, attempt] = useState(0)
  const start = useRef<{ x: number; y: number; pointer: number } | undefined>(undefined)
  useEffect(() => {
    const ctrl = new AbortController()
    let href = ''
    warn('')
    show('')
    void workbenchFetch(url, {
      signal: ctrl.signal,
      cache: 'no-store',
      credentials: 'same-origin',
      headers: { ...accountHeader(), 'X-Workbench': 'v2' },
    })
      .then(async (response) => {
        if (!response.ok || !response.headers.get('content-type')?.startsWith('image/png'))
          throw new ApiError(response.status, '无法打开页图，请下载原件核对。')
        const blob = await response.blob()
        if (ctrl.signal.aborted) return
        href = URL.createObjectURL(blob)
        show(href)
      })
      .catch((e) => {
        if (!ctrl.signal.aborted) warn(errorText(e))
      })
    return () => {
      ctrl.abort()
      if (href) URL.revokeObjectURL(href)
    }
  }, [url, retry])
  function pointer(e: PointerEvent<HTMLDivElement>) {
    const rect = e.currentTarget.getBoundingClientRect()
    return {
      x: round(clamp((e.clientX - rect.left) / rect.width)),
      y: round(clamp((e.clientY - rect.top) / rect.height)),
    }
  }
  function move(e: PointerEvent<HTMLDivElement>) {
    const origin = start.current
    if (!origin || origin.pointer !== e.pointerId) return
    const to = pointer(e)
    change([
      Math.min(origin.x, to.x),
      Math.min(origin.y, to.y),
      round(Math.abs(origin.x - to.x)),
      round(Math.abs(origin.y - to.y)),
    ])
  }
  return (
    <div className="lme-sheet">
      <div className="lme-row">
        <span>{editable ? '拖动框选原文，包含数字与单位' : '人工摘录位置'}</span>
        <button type="button" onClick={() => scale(zoom === 1 ? 2 : 1)}>
          {zoom === 1 ? '放大' : '适应宽度'}
        </button>
        {editable && (
          <button type="button" onClick={() => change([0, 0, 0, 0])}>
            清除选框
          </button>
        )}
      </div>
      {error ? (
        <p role="alert">
          {error}{' '}
          <button type="button" onClick={() => attempt(retry + 1)}>
            重试
          </button>
        </p>
      ) : !href ? (
        <p role="status">正在读取页图…</p>
      ) : (
        <div className="lme-viewport">
          <div
            className="lme-canvas"
            style={{
              width: zoom * 100 + '%',
              cursor: editable ? 'crosshair' : 'auto',
              touchAction: editable ? 'none' : 'auto',
            }}
            onPointerDown={(e) => {
              if (!editable || !e.isPrimary || e.button !== 0) return
              e.currentTarget.setPointerCapture(e.pointerId)
              start.current = { ...pointer(e), pointer: e.pointerId }
            }}
            onPointerMove={move}
            onPointerUp={(e) => {
              move(e)
              start.current = undefined
            }}
            onPointerCancel={() => {
              start.current = undefined
            }}
          >
            <img src={href} alt="归档原件页图" draggable={false} />
            {legal(box) && (
              <div
                className="lme-box"
                style={{
                  left: box[0] * 100 + '%',
                  top: box[1] * 100 + '%',
                  width: box[2] * 100 + '%',
                  height: box[3] * 100 + '%',
                }}
              />
            )}
          </div>
        </div>
      )}
      <details open={!!error}>
        <summary>选框坐标（页面百分比）</summary>
        <div className="lme-coords">
          {['左边距', '上边距', '宽度', '高度'].map((caption, i) => (
            <label key={caption}>
              {caption}
              <input
                type="number"
                min={0}
                max={100}
                step="0.01"
                value={round(box[i] * 100)}
                readOnly={!editable}
                onChange={(e) => {
                  const copy = [...box] as Box
                  copy[i] = round(clamp(Number(e.target.value) / 100))
                  change(copy)
                }}
              />
            </label>
          ))}
        </div>
      </details>
    </div>
  )
}

export function ManualEvidenceDialog({
  url,
  source,
  anchor,
  pack,
  project,
  editable,
  refresh,
  close,
  saved,
}: Args) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [box, changeBox] = useState<Box>(anchor.box ?? [0, 0, 0, 0])
  const [field, choose] = useState('')
  const [amount, assign] = useState('')
  const [quote, transcribe] = useState(anchor.manual_entry || !editable ? anchor.text : '')
  const [start, locate] = useState<number>()
  const [busy, wait] = useState(false)
  const [error, warn] = useState('')
  const pending = useRef<{ key: string; id: string } | undefined>(undefined)
  const request = useRef<AbortController | undefined>(undefined)
  const spec = pack?.fields[field]
  const paged = typeof anchor.page === 'number'
  const exact = !paged && !!anchor.text.trim() && !anchor.manual_entry
  const canWrite = editable && !!pack && !anchor.manual_entry
  const allow = canWrite && !!spec && !!amount.trim() && !!quote.trim() && (!paged || legal(box))
  useEffect(() => {
    const el = dialog.current
    el?.showModal()
    return () => {
      request.current?.abort()
      el?.close()
    }
  }, [])
  async function submit() {
    if (!allow || busy || request.current) return
    warn('')
    const first = anchor.text.indexOf(quote)
    const offset =
      typeof start === 'number' && anchor.text.slice(start, start + quote.length) === quote ? start : first
    if (exact && offset < 0) {
      warn('请选择原文中的连续文字。')
      return
    }
    if (exact && start === undefined && first !== anchor.text.lastIndexOf(quote)) {
      warn('原文中有多处匹配，请直接在上方选取。')
      return
    }
    const payload = {
      source_id: source.source_id,
      source_sha256: source.sha256,
      anchor_id: anchor.id,
      anchor_sha256: anchor.text_sha256,
      field,
      value: Number(amount),
      quote,
      ...(paged
        ? { page: anchor.page, box }
        : exact
          ? { start: Array.from(anchor.text.slice(0, offset)).length }
          : {}),
    }
    const key = JSON.stringify([project.revision, payload])
    if (pending.current?.key !== key) pending.current = { key, id: command(project).command_id }
    const ctrl = new AbortController()
    request.current = ctrl
    wait(true)
    try {
      const result = await api<{ anchor: EvidenceAnchor; candidate: Candidate }>(
        '/v2/projects/' + project.id + '/manual-evidence',
        { ...payload, expected_revision: project.revision, command_id: pending.current.id },
        'POST',
        ctrl.signal,
      )
      if (ctrl.signal.aborted) return
      const current = await refresh()
      if (!ctrl.signal.aborted && current.id === project.id) saved(result.anchor, result.candidate)
    } catch (e) {
      if (!ctrl.signal.aborted) {
        warn(errorText(e))
        if (e instanceof ApiError && e.status === 409) await refresh().catch(() => {})
      }
    } finally {
      request.current = undefined
      if (!ctrl.signal.aborted) wait(false)
    }
  }
  return (
    <dialog
      className={'lme-modal' + (paged ? ' lme-wide' : '')}
      ref={dialog}
      aria-label={canWrite ? '人工摘录' : anchor.manual_entry ? '查看圈选' : '查看页图'}
      onCancel={(e) => {
        e.preventDefault()
        if (!busy) close()
      }}
    >
      <div className="lme-row lme-heading">
        <strong>
          {source.name} · v{source.version} · {anchor.label}
        </strong>
        <button type="button" aria-label="关闭摘录" disabled={busy} onClick={close}>
          <X />
        </button>
      </div>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          void submit()
        }}
      >
        <div className="lme-content">
          {paged ? (
            <Sheet
              url={url + '/pages/' + anchor.page}
              box={box}
              change={changeBox}
              editable={canWrite && !busy}
            />
          ) : (
            exact && (
              <label>
                选取原文
                <textarea
                  readOnly
                  value={anchor.text}
                  aria-label="选取原文"
                  rows={5}
                  onSelect={(e) => {
                    const el = e.currentTarget
                    const selected = el.value.slice(el.selectionStart, el.selectionEnd)
                    if (selected) {
                      locate(el.selectionStart)
                      transcribe(selected)
                    }
                  }}
                />
              </label>
            )
          )}
          <div className="lme-inputs">
            <label>
              {canWrite ? '原文摘录' : anchor.manual_entry ? '人工摘录' : '解析文本'}
              <textarea
                value={quote}
                readOnly={!canWrite || busy}
                rows={3}
                maxLength={600}
                placeholder={
                  !canWrite
                    ? '此页没有可用文本'
                    : exact
                      ? '从上方选取，或输入原文中的连续文字'
                      : '照录所选内容，含数值和单位'
                }
                onChange={(e) => {
                  transcribe(e.target.value)
                  locate(undefined)
                }}
              />
            </label>
            {canWrite ? (
              <>
                <label>
                  对应指标
                  <select
                    value={field}
                    onChange={(e) => {
                      choose(e.target.value)
                      assign('')
                    }}
                    disabled={busy}
                  >
                    <option value="">选择指标</option>
                    {Object.entries(pack.fields).map(([k, s]) => (
                      <option key={k} value={k}>
                        {s.label}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  取值{spec && '（' + spec.unit + '）'}
                  <input
                    type="number"
                    aria-label="摘录取值"
                    inputMode="decimal"
                    value={amount}
                    onChange={(e) => assign(e.target.value)}
                    disabled={busy || !spec}
                    min={spec?.min}
                    max={spec?.max}
                    step={spec?.integer ? 1 : 10 ** -(spec?.places ?? 2)}
                  />
                </label>
                <small>仅新增候选，取值需在项目事实中确认。</small>
              </>
            ) : (
              anchor.recorded_by && <small>录入人 · {anchor.recorded_by}</small>
            )}
            {error && <p role="alert">{error}</p>}
          </div>
        </div>
        <div className="lme-row lme-actions">
          <button type="button" disabled={busy} onClick={close}>
            {canWrite ? '取消' : '关闭'}
          </button>
          {canWrite && (
            <button type="submit" className="primary" disabled={busy || !allow}>
              {busy ? '保存中…' : '保存并核对'}
            </button>
          )}
        </div>
      </form>
    </dialog>
  )
}
