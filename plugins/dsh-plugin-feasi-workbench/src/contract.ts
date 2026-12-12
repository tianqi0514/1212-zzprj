import { latest, storageKey, type Book, type Key } from './domain.ts'

// Only the current browser session can attest to these demo decisions.
// A production adapter must recheck the signed snapshots on the server.
const scope = storageKey + '.contracts.v1'
type State = { facts?: string; sections?: string; locks: Partial<Record<Key, boolean>> }
let local: State = { locks: {} }
try {
  const saved = JSON.parse(sessionStorage.getItem(scope) || 'null')
  if (saved && typeof saved.locks === 'object' && saved.locks) local = saved
} catch {
  /* An offline browser can have session storage disabled. */
}
function save() {
  try {
    sessionStorage.setItem(scope, JSON.stringify(local))
  } catch {
    /* session only */
  }
}

function stamp(b: Book) {
  const entry = latest(b)
  // A new ledger or a change to the project-specific contract inputs invalidates the associated decisions.
  const facts = JSON.stringify(entry)
  const sections = JSON.stringify([entry, 'school-preview/1', b.chapters.map((c) => c.supplement ?? null)])
  return { facts, sections }
}
export function contractStatus(book: Book) {
  const s = stamp(book)
  const facts = local.facts === s.facts
  return { facts, sections: facts && local.sections === s.sections }
}
export function setContract(book: Book, kind: 'facts' | 'sections', frozen: boolean) {
  if (kind === 'sections' && frozen && !contractStatus(book).facts) throw Error('请先冻结项目事实')
  if (kind === 'facts' && (!frozen || !contractStatus(book).facts)) delete local.sections
  if (frozen) local[kind] = stamp(book)[kind]
  else delete local[kind]
  save()
}
export function isProtected(k: Key) {
  return local.locks[k] === true
}
export function setProtected(k: Key, locked: boolean) {
  local.locks[k] = locked
  save()
}
export function clearContracts() {
  local = { locks: {} }
  save()
  for (const k of [
    'feasi.archive.excerpts.v1',
    'feasi.standards.excerpts.v1',
    'feasi.standards.view.v1',
    'feasi.archive.view.v1',
    'feasi.gap.2',
    'feasi.gap.4',
    'feasi.gap.6',
  ]) {
    try {
      sessionStorage.removeItem(k)
    } catch {
      /* optional storage */
    }
  }
}
