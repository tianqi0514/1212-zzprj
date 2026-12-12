import { sha256 } from '@noble/hashes/sha2.js'
import { bytesToHex } from '@noble/hashes/utils.js'

// The only supported mounted entry is fixed. Neither URL parameters nor the parent frame can set a host.
export function isDSHMount(page = globalThis.location?.pathname ?? '/') {
  return page === '/writing-v2/' || page === '/writing-v2' || page === '/writing-v2/index.html'
}

export function workbenchPath(path: string, page?: string) {
  const route = path.split('?', 1)[0]
  if (
    !route.startsWith('/v2/') ||
    /[\\#\s]|%(?:2e|2f|5c)/i.test(route) ||
    route.split('/').some((segment) => segment === '.' || segment === '..')
  )
    throw new TypeError('工作台请求路径无效')
  return (isDSHMount(page) ? '/writing-v2' : '') + path
}

export function workbenchFetch(path: string, init?: RequestInit) {
  return fetch(workbenchPath(path), {
    ...init,
    credentials: 'same-origin',
    mode: 'same-origin',
    redirect: 'error',
    cache: 'no-store',
  })
}

export function draftStorageKey(user: string, project: string, page?: string) {
  return (isDSHMount(page) ? 'feasi-unsaved/writing-v2/' : 'feasi-unsaved/') + user + '/' + project
}

// Intranet HTTP can expose getRandomValues without exposing randomUUID or SubtleCrypto.
export function randomUUID(): string {
  const bytes = globalThis.crypto.getRandomValues(new Uint8Array(16))
  bytes[6] = (bytes[6] & 0x0f) | 0x40
  bytes[8] = (bytes[8] & 0x3f) | 0x80
  const hex = bytesToHex(bytes)
  return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join('-')
}

// Hash every byte, including the final partial chunk, without a second full file buffer.
export async function sha256Hex(file: Blob): Promise<string> {
  const hash = sha256.create()
  const reader = file.stream().getReader()
  try {
    for (;;) {
      const chunk = await reader.read()
      if (chunk.done) return bytesToHex(hash.digest())
      hash.update(chunk.value)
    }
  } finally {
    reader.releaseLock()
    hash.destroy()
  }
}
