import { draftStorageKey } from './runtime.ts'
import { useRef, useState, useEffect } from 'react'
import type { JSONContent } from '@tiptap/core'
import { api, ApiError, command, type Workspace, type Section } from './api'

type Pending = {
  sid: string
  content: JSONContent
  resolve_block_ids: string[]
  command_id: string
  expected_revision: number
  draft_version: number
}
type Refresh = () => Promise<Workspace>
export type Save = ReturnType<typeof useDraft>
export const pendingKey = (d: Workspace) => draftStorageKey(d.user, d.project.id)
export function recover(d: Workspace): Pending | undefined {
  try {
    const p = JSON.parse(sessionStorage.getItem(pendingKey(d)) ?? 'null')
    if (p?.content?.type === 'doc' && d.draft?.sections.some((s) => s.id === p.sid)) return p
  } catch {
    /* no durable storage in private mode */
  }
}
// Only one request is in flight. While it runs, coalesce newer edits from the same section.
export function useDraft(d: Workspace, refresh: Refresh) {
  const path = '/v2/projects/' + d.project.id + '/',
    key = pendingKey(d)
  const initial = useRef<Pending | null | undefined>(null)
  if (initial.current === null) initial.current = recover(d)
  const pending = useRef<Pending | undefined>(initial.current)
  const [status, set] = useState(initial.current ? '有未同步草稿' : '')
  const [failure, fail] = useState(initial.current ? '请核对未同步草稿。' : '')
  const [comparison, compare] = useState<Section>()
  const [reset, rebuild] = useState(0)
  const current = useRef(d)
  current.current = d
  const sending = useRef<Promise<boolean> | null>(null),
    timer = useRef<number>(0)
  const savedResponse = useRef<{ revision: number; draft_version: number; id: string } | undefined>(undefined)
  function store(value?: Pending) {
    pending.current = value
    try {
      if (value) sessionStorage.setItem(key, JSON.stringify(value))
      else sessionStorage.removeItem(key)
    } catch {
      if (value) set('草稿仅留在此页面')
    }
  }
  async function send() {
    while (pending.current) {
      const payload = pending.current
      set('正在保存…')
      fail('')
      compare(undefined)
      try {
        const resumedResponse = savedResponse.current
        const reply =
          savedResponse.current ??
          (await api<{ revision: number; draft_version: number }>(
            path + 'documents/main/sections/' + payload.sid,
            payload,
            'PATCH',
          ))
        savedResponse.current = { ...reply, id: resumedResponse?.id ?? payload.command_id }
        const fresh = await refresh()
        const justSent = payload.command_id === pending.current.command_id && !resumedResponse
        savedResponse.current = undefined
        current.current = fresh
        if (justSent || resumedResponse?.id === pending.current.command_id) {
          store()
          set('已保存')
          if (fresh.draft?.version !== reply.draft_version || payload.resolve_block_ids.length)
            rebuild((i) => i + 1)
        } else {
          store({ ...pending.current, expected_revision: reply.revision, draft_version: reply.draft_version })
        }
      } catch (e) {
        set('未同步')
        fail(e instanceof ApiError ? e.message : '连接中断，草稿已留在本页。')
        if (e instanceof ApiError && e.status === 409) {
          try {
            const remote = await api<Workspace>(path + 'workspace')
            if (remote.user === d.user) compare(remote.draft?.sections.find((s) => s.id === payload.sid))
          } catch {
            /* retry via UI */
          }
        }
        return false
      }
    }
    return true
  }
  function flush(): Promise<boolean> {
    window.clearTimeout(timer.current)
    if (sending.current) return sending.current
    if (!pending.current) return Promise.resolve(true)
    sending.current = send().finally(() => {
      sending.current = null
    })
    return sending.current
  }
  function change(sid: string, content: JSONContent, resolve_block_ids: string[] = []) {
    const data = current.current
    if (!data.draft) return
    const prev = pending.current
    if (prev && prev.sid !== sid) return
    store({
      sid,
      content,
      resolve_block_ids,
      ...command(data.project),
      draft_version: prev?.draft_version ?? data.draft.version,
      expected_revision: prev?.expected_revision ?? data.project.revision,
    })
    set('尚未保存')
    window.clearTimeout(timer.current)
    if (!failure) timer.current = window.setTimeout(() => void flush(), 280)
  }
  async function discard() {
    if (sending.current || !window.confirm('放弃此页未同步的编辑，载入服务器稿件？')) return
    try {
      await refresh()
      store()
      savedResponse.current = undefined
      set('')
      compare(undefined)
      fail('')
      rebuild((i) => i + 1)
    } catch {
      fail('未能取回服务器稿件，本页草稿已保留。')
    }
  }
  useEffect(() => {
    function warn(e: BeforeUnloadEvent) {
      if (pending.current) {
        e.preventDefault()
        e.returnValue = true
      }
    }
    function resumed() {
      if (pending.current && !comparison) void flush()
    }
    window.addEventListener('beforeunload', warn)
    window.addEventListener('online', resumed)
    return () => {
      window.removeEventListener('beforeunload', warn)
      window.removeEventListener('online', resumed)
    }
  })
  useEffect(() => () => window.clearTimeout(timer.current), [])
  return { flush, change, discard, status, failure, comparison, reset, pending: pending.current }
}
