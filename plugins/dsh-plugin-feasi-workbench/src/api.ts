import { randomUUID, workbenchFetch } from './runtime.ts'
export type Project = {
  id: string
  name: string
  region: string
  build_type: string
  stage: string
  pack_id: string
  baseline: string
  template: string
  role: 'owner' | 'editor' | 'reviewer' | 'approver' | 'reader'
  archived: boolean
  revision: number
}
export type Session = { user: string | null; setup: boolean; sso?: boolean }
export class ApiError extends Error {
  status: number
  details: unknown
  constructor(status: number, message: string, details?: unknown) {
    super(message)
    this.status = status
    this.details = details
  }
}
let observedAccount: string | null = null
export const accountHeader = (): Record<string, string> =>
  observedAccount ? { 'X-Expected-User': encodeURIComponent(observedAccount) } : {}
export async function api<T>(path: string, body?: object, method?: string, signal?: AbortSignal): Promise<T> {
  const response = await workbenchFetch(path, {
    method: method ?? (body ? 'POST' : 'GET'),
    cache: 'no-store',
    credentials: 'same-origin',
    headers: { ...accountHeader(), 'Content-Type': 'application/json', 'X-Workbench': 'v2' },
    signal,
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  const result = await response.json().catch(() => null)
  if (!response.ok || result === null)
    throw new ApiError(response.status, result?.message ?? '服务暂时不可用，请检查连接', result?.details)
  if (['/v2/login', '/v2/session', '/v2/logout', '/v2/setup'].includes(path) || path.endsWith('/workspace'))
    observedAccount = result.user
  return result
}
export const command = (project: Project) => ({
  command_id: randomUUID(),
  expected_revision: project.revision,
})
export type Asset = {
  source_id: string
  name: string
  version: number
  kind: string
  size: number
  warnings: string[]
  sha256: string
}
export type Candidate = {
  source_id: string
  field: string
  candidate_id: string
  value: number
  unit: string
  anchor_id: string
  raw: string
  start: number
  end: number
}

export type Fact = {
  state: 'confirmed' | 'assumed' | 'missing' | 'conflict'
  value: number | null
  unit: string
  note?: string
  candidate_id?: string
  source_id?: string
  anchor_id?: string
  quote_sha256?: string
}
type Measure = { label: string; unit: string }
export type Industry = {
  id: string
  version: number
  title: string
  template: { id: string; title: string }
  fields: Record<string, Measure & { min: number; max: number; integer: boolean; places?: number }>
  metrics: Record<string, Measure & { op: string; inputs: string[]; places: number }>
  sections: { id: string; title: string; fields: string[]; depends: string[]; wave: number }[]
}
export type Calculation = {
  values: Record<string, number | null>
  states: Record<string, string>
  blocked_by: Record<string, string[]>
  assumptions: string[]
  section_gaps: Record<string, string[]>
  applied: string
  formulas: Record<
    string,
    {
      rule: string
      inputs: string[]
      factor: string
      op: string
      offset: number
      unit: string
      places: number
    }
  >
}
export type Ledger = {
  version: number
  sha256: string
  actor: string
  note: string
  work_revision: number
  manifest_sha256: string
  facts: Record<string, Fact>
  calculation: Calculation
  pack: Industry
}
export type Section = {
  id: string
  title: string
  status: string
  maturity: string
  content: import('@tiptap/core').JSONContent
  blocks: {
    id: string
    version: number
    sha256: string
    rendered: string
    owner: string
    fields: string[]
    stale: boolean
    kind: string
  }[]
}
export type Draft = { version: number; sha256: string; ledger_version: number; sections: Section[] }
export type Issue = {
  id: string
  code: string
  rule: string
  message: string
  action: string
  severity: 'block' | 'warn' | 'info'
  stages: string[]
  section: string | null
  block: string | null
  fields: string[]
  evidence: { source_id: string; anchor_id: string }[]
  start?: number
  end?: number
  text?: string
  cell?: string
  item?: number
  paragraph?: number
  suggested_value?: number | null
}
export type Audit = {
  sha256: string
  issues: Issue[]
  pending: number
  review_blockers: string[]
  final_blockers: string[]
  review: { reviewer: string; reason: string; id: string; items: Record<string, string>[] } | null
  approval: { approver: string; reason: string; id: string } | null
}
export type Artifact = {
  export_id: string
  sha256: string
  draft_sha256: string
  work_revision: number
  draft_version: number
  ledger_version: number
  published_at: string
  kind: 'review' | 'request' | 'brief' | 'final'
}
export type Feedback = {
  id: string
  export_id: string
  fingerprint: string
  author: string
  text: string
  quote: string
  section: string | null
  block: string | null
  cell?: string | null
  offset?: number | null
  end?: number | null
  status: 'located' | 'manual'
  reason: string
  decision: 'resolved' | 'dismissed' | 'reopened' | null
  note: string | null
  decision_actor: string | null
  decision_draft: string | null
  decision_block: string | null
}
export type Job = {
  id: string
  kind: 'check' | 'write' | 'blind'
  scope: 'pilot' | 'full'
  status: string
  section_id?: string
  ledger_version: number
  draft_sha256: string
}
export type PatchDecision = {
  id: string
  issue_id: string
  block: string
  section: string
  note: string
  action: 'keep' | 'bind' | 'defer' | 'reject'
  before: number
  after: number
  actor: string
  issued_at: string
  ledger_version: number
}
export type Workspace = {
  pilot: string[]
  decisions: PatchDecision[]
  jobs: Job[]
  audit: Audit | null
  files: Artifact[]
  feedback: Feedback[]
  user: string
  project: Project
  pack: Industry
  facts: Record<string, Fact>
  working: Calculation
  ledger: Ledger | null
  current: boolean
  confirmed: boolean
  confirmed_digests?: { facts: string; outline: string } | null
  sources: Asset[]
  candidates: Candidate[]
  draft: Draft | null
  locks: Record<string, string>
  cursor: { section?: string; offset?: number; end?: number; scroll?: number }
}
