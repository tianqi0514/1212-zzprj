import type { JSONContent } from '@tiptap/core'
import {
  type Book,
  type Metric,
  chapterNames,
  clauses,
  latest,
  metrics,
  pending,
  pinned,
  project,
  storageKey,
  tables,
} from './domain.ts'
import { manualFindings } from './manual.ts'
import { supplementStatus } from './supplement.ts'

type Rule =
  | 'empty-body'
  | 'invalid-source'
  | 'manual-value'
  | 'locked-difference'
  | 'ledger-mismatch'
  | 'evidence-gap'
  | 'professional-review'
type Location = { blockIndex: number; blockId: string | null; start?: number; end?: number }
export type ReviewIssue = {
  id: string
  rule: Rule
  severity: 'integrity' | 'error' | 'warning'
  /** Stages that must stop. Review exports disclose all issues, including warnings. */
  stages: ('wave' | 'review' | 'final')[]
  projectId: string
  ledgerVersion: number
  draftStamp: string
  chapterIndex: number | null
  locations: Location[]
  facts: Metric[]
  evidence: string[]
  title: string
  action: 'open-chapter' | 'merge' | 'review-values' | 'supply-evidence' | 'review-evidence' | 'open-review'
}

// Synchronous local change detector for the preview. Never an authorization or signing token.
// Include the full AST (marks, bindings, locks), ledger history and the rendered reference catalogue.
export function reviewStamp(book: Book): string {
  const input = JSON.stringify(['review/1', storageKey, project, chapterNames, clauses, tables, book])
  let low = 0x811c9dc5,
    high = 0x9e3779b9
  for (let n = 0; n < input.length; n++) {
    low = Math.imul(low ^ input.charCodeAt(n), 0x01000193)
    high = Math.imul(high ^ input.charCodeAt(n), 0x85ebca6b)
  }
  return [low, high].map((part) => (part >>> 0).toString(16).padStart(8, '0')).join('')
}

// A citation is not prose. Punctuation, formatting characters and line breaks around it do not change that.
function hasBody(block: JSONContent) {
  if (block.type !== 'paragraph') return false
  const inline = block.content ?? []
  if (inline.some((node) => node.type === 'metric' && metrics.includes(node.attrs?.field))) return true
  const text = inline.map((node) => (node.type === 'text' ? node.text : '')).join('')
  return /[\p{L}\p{N}]/u.test(text.replace(/〔\s*\d+\s*〕/gu, ''))
}

function locate(blocks: JSONContent[], index: number): Location[] {
  if (!blocks[index]) return []
  const id = blocks[index].attrs?.blockId
  return [{ blockIndex: index, blockId: typeof id === 'string' ? id : null }]
}

const gaps = [
  [2, '尚需核实区域学位缺口', '已补录需求材料，尚需核实区域学位缺口'],
  [4, '待补主要教学用房最高所在层', '已补录主要教学用房最高所在层，待核层位与依据'],
  [6, '缺少正式估算表与资金来源证明', '已补录测算说明，待核正式估算表与资金来源证明'],
] as const

export function reviewIssues(book: Book): ReviewIssue[] {
  const issues: ReviewIssue[] = []
  const draftStamp = reviewStamp(book)
  const ledgerVersion = latest(book).version
  function add(
    chapterIndex: number | null,
    rule: Rule,
    title: string,
    action: ReviewIssue['action'],
    details: Partial<Pick<ReviewIssue, 'locations' | 'facts' | 'evidence'>> = {},
  ) {
    const severity =
      rule === 'locked-difference' || rule === 'ledger-mismatch'
        ? 'integrity'
        : rule === 'evidence-gap' || rule === 'professional-review'
          ? 'warning'
          : 'error'
    issues.push({
      id: [storageKey, draftStamp, chapterIndex ?? 'all', rule].join('/'),
      projectId: storageKey,
      ledgerVersion,
      draftStamp,
      chapterIndex,
      rule,
      severity,
      stages:
        severity === 'integrity'
          ? ['wave', 'review', 'final']
          : severity === 'error'
            ? ['wave', 'final']
            : ['final'],
      title,
      action,
      locations: [],
      facts: [],
      evidence: [],
      ...details,
    })
  }

  book.chapters.forEach((chapter, i) => {
    const label = '第 ' + (i + 1) + ' 章'
    const blocks = chapter.body.content ?? []
    const held = pending(book, i)
    const basis = pinned(book, i)
    if (held.length) add(i, 'locked-difference', label + '有待合并的锁定数据', 'merge', { facts: held })
    else if (
      basis.version !== ledgerVersion ||
      (chapter.lockedAt != null && chapter.lockedAt !== basis.version)
    )
      add(i, 'ledger-mismatch', label + '取值版本异常，请核对底账', 'open-chapter')

    if (!blocks.some(hasBody)) {
      const first = blocks.findIndex((b) => b.type === 'paragraph')
      add(i, 'empty-body', label + '缺正文', 'open-chapter', {
        locations: locate(blocks, Math.max(0, first)),
      })
    }
    const evidence = new Set<string>()
    const locations: Location[] = []
    blocks.forEach((block, index) => {
      let broken = false
      for (const node of block.content ?? []) {
        if (node.type !== 'source') continue
        const ref = node.attrs?.ref
        if (!Number.isInteger(ref) || !clauses[ref - 1]) {
          evidence.add(String(ref ?? '缺失'))
          broken = true
        }
      }
      if (broken) locations.push(...locate(blocks, index))
    })
    if (locations.length)
      add(i, 'invalid-source', label + '资料编号无对应条目', 'open-chapter', {
        locations,
        evidence: [...evidence],
      })

    const manual = manualFindings(book, i)
    if (manual.length)
      add(i, 'manual-value', label + '有未绑定的手写数值，变更后请人工核对', 'review-values', {
        locations: manual.map(({ blockIndex, blockId, start, end }) => ({ blockIndex, blockId, start, end })),
        facts: [...new Set(manual.flatMap(({ metric }) => (metric ? [metric] : [])))],
      })
  })
  for (const [i, missing, recorded] of gaps) {
    const chapter = book.chapters[i]
    if (!chapter) continue
    const status = supplementStatus(book, i)
    const source = chapter.supplement?.evidence.trim()
    const bound = source && status.bound
    add(i, 'evidence-gap', bound ? recorded : missing, bound ? 'review-evidence' : 'supply-evidence', {
      locations: locate(chapter.body.content ?? [], status.index),
      evidence: source ? [source] : [],
    })
  }
  add(null, 'professional-review', '演示项目未接入专业审核，仅供审阅', 'open-review')
  return issues
}
