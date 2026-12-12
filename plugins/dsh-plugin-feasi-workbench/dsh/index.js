export const name = 'feasi-workbench-v2'
export const inject = ['connection', 'webServer']

export function apply(ctx, config = {}) {
  const origin = config.previewOrigin === undefined ? 'http://127.0.0.1:4173' : config.previewOrigin
  // A literal IPv4 loopback origin only. Do not normalize an untrusted URL.
  if (typeof origin !== 'string' || !/^http:\/\/127\.0\.0\.1:[1-9]\d{3,4}$/.test(origin) ||
      Number(origin.split(':')[2]) < 1024 || Number(origin.split(':')[2]) > 65535) {
    throw new TypeError('previewOrigin 仅接受 http://127.0.0.1:端口，端口范围为 1024 至 65535')
  }
  // The DSH connection service owns channel registration and disposal.
  ctx.connection.rpc.handle('/feasi-workbench-v2', async (method, payload, signal, peer) => {
    if (signal?.aborted || peer?.signal?.aborted || peer?.principal?.kind !== 'owner') {
      return { ok: false, error: { code: 'preview/denied', message: '仅限本机所有者预览', details: {} } }
    }
    if (method !== 'preview' || !payload || typeof payload !== 'object' ||
        Array.isArray(payload) || Object.keys(payload).length) {
      return { ok: false, error: { code: 'preview/invalid', message: '不支持的预览请求', details: {} } }
    }
    return { ok: true, value: { origin } }
  })
}
