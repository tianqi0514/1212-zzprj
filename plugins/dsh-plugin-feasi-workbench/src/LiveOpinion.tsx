import { useEffect, useRef, useState } from 'react'
import { X } from 'lucide-react'
import { api, ApiError, command, type Fact, type Issue, type Workspace, type PatchDecision } from './api'
type Card = {
  held: boolean
  id: string
  text: string
  proposed: string | null
  from_text: string
  reason: string
  sha256: string
  evidence?: Fact
  ledger_version: number
  field?: string
}
const labels = { keep: '保留原文', bind: '采纳绑定', defer: '稍后处理', reject: '拒绝建议' }
export function LiveOpinion({
  data,
  issue,
  refresh,
  locate,
}: {
  data: Workspace
  issue: Issue
  refresh: () => Promise<Workspace>
  locate: () => void
}) {
  const [confirmed, ack] = useState(false)
  const [card, load] = useState<Card>(),
    [busy, wait] = useState(false),
    [error, fail] = useState(''),
    [note, explain] = useState('')
  const base = '/v2/projects/' + data.project.id + '/patches/' + issue.id
  const dialog = useRef<HTMLDialogElement>(null)
  const last = data.decisions.find((d) => d.issue_id === issue.id)
  useEffect(() => {
    if (card) dialog.current?.showModal()
  }, [card])
  async function read() {
    wait(true)
    fail('')
    try {
      ack(false)
      load(await api<Card>(base))
    } catch (e) {
      fail(e instanceof ApiError ? e.message : '读取失败，请重试')
    } finally {
      wait(false)
    }
  }
  async function choose(decision: PatchDecision['action']) {
    if (!card || busy) return
    wait(true)
    fail('')
    try {
      await api(base + '/decisions', {
        ...command(data.project),
        confirm_bindings: confirmed,
        proposal_sha256: card.sha256,
        decision,
        note,
      })
      await refresh()
      load(undefined)
      explain('')
    } catch (e) {
      fail(e instanceof ApiError ? e.message : '提交失败，请重新读取建议')
    } finally {
      wait(false)
    }
  }
  return (
    <div className="lw-opinion">
      <button className="lw-link" disabled={busy} onClick={() => void read()}>
        {last ? labels[last.action] + ' · 复查' : '对照原句'}
      </button>
      {!card && error && <span role="alert">{error}</span>}
      {card && (
        <dialog className="lw-trial" ref={dialog} onCancel={() => load(undefined)}>
          <div className="lw-line">
            <h3>核对“{card.text}”</h3>
            <button title="关闭建议" onClick={() => load(undefined)}>
              <X />
            </button>
          </div>
          <h4>原文</h4>
          <p>{card.from_text}</p>
          <h4>建议</h4>
          <p>{card.proposed ?? '请回正文核对历史口径、出处或未更新的绑定。'}</p>
          <p>
            底账 v{card.ledger_version} · {card.reason}
          </p>
          {last && (
            <p>
              上次处理　{last.actor} · {labels[last.action]}　{last.note}
            </p>
          )}
          <button
            className="lw-link"
            onClick={() => {
              load(undefined)
              locate()
            }}
          >
            查看所在段落
          </button>
          <button className="lw-link" disabled={busy} onClick={() => void read()}>
            重新生成
          </button>
          <label>
            保留或拒绝的理由
            <input maxLength={800} value={note} onChange={(e) => explain(e.target.value)} />
          </label>
          {card.held && card.proposed && (
            <label>
              <input
                style={{ flex: 'none' }}
                type="checkbox"
                checked={confirmed}
                onChange={(e) => ack(e.target.checked)}
              />
              同时更新本段原有的绑定值
            </label>
          )}
          <small>原值与当前底账不一致时，仍需核实后才能正式出件。</small>
          {error && <p role="alert">{error}</p>}
          <div className="lw-line lw-end">
            {(['defer', 'reject', 'keep', 'bind'] as const).map((k) => (
              <button
                key={k}
                disabled={
                  busy ||
                  ((k === 'keep' || k === 'reject') && !note.trim()) ||
                  (k === 'bind' && (!card.proposed || (card.held && !confirmed)))
                }
                className={k === 'bind' ? 'primary' : 'secondary'}
                onClick={() => void choose(k)}
              >
                {labels[k]}
              </button>
            ))}
          </div>
        </dialog>
      )}
    </div>
  )
}
