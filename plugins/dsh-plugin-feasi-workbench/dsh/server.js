import { request } from 'node:http'

const mount = '/writing-v2/'
const socketPath = '/run/feasi-workbench-v2/service.sock'
const requestFields = [
  'content-type', 'content-length', 'x-expected-user', 'x-expected-revision', 'x-command-id',
  'x-source-kind', 'x-file-name', 'x-workbench'
]
const responseFields = [
  'content-type', 'content-length', 'content-disposition', 'x-request-id', 'x-layout'
]

// DSH owns the login. The workbench owns project membership, evidence and approval.
export function permitted(auth, user) {
  return user?.enabled !== false && typeof user?.username === 'string' &&
    /^[\p{L}\p{N}_.@+\-]{1,40}$/u.test(user.username) &&
    auth?.hasPermission?.(user, 'module.write') === true
}

function deny(res, status, message) {
  if (res.destroyed || res.writableEnded) return
  if (res.headersSent) return res.destroy()
  res.writeHead(status, {
    'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store',
    'x-content-type-options': 'nosniff', 'cross-origin-resource-policy': 'same-origin'
  })
  res.end(JSON.stringify({ message }))
}

function select(headers, keys) {
  const pairs = keys.filter(k => typeof headers[k] === 'string').map(k => [k, headers[k]])
  return Object.fromEntries(pairs)
}

function forward(req, res, path, actor, socket) {
  // Only this process and the service account can access the private Unix socket.
  // Never pass client-supplied identities, cookies or forwarded authority.
  const headers = {
    ...select(req.headers, requestFields), host: 'localhost',
    'x-feasi-actor': encodeURIComponent(actor)
  }
  if (req.method !== 'GET') headers.origin = 'http://localhost'
  return new Promise(resolve => {
    const upstream = request({ socketPath: socket, method: req.method, path, headers, agent: false })
    const failed = () => {
      deny(res, 503, '项目服务暂时不可用，请稍后重试。')
      resolve()
    }
    upstream.on('error', failed)
    upstream.setTimeout(120_000, () => upstream.destroy(new Error('timeout')))
    res.once('finish', resolve)
    res.once('close', () => { upstream.destroy(); resolve() })
    req.once('aborted', () => upstream.destroy())
    req.once('error', () => upstream.destroy())
    upstream.on('response', reply => {
      reply.on('error', failed)
      if (res.destroyed) return reply.destroy()
      const page = path === '/'
      const out = {
        ...select(reply.headers, responseFields),
        'cache-control': 'no-store', 'x-content-type-options': 'nosniff',
        'cross-origin-resource-policy': 'same-origin', 'referrer-policy': 'no-referrer',
        'x-frame-options': page ? 'SAMEORIGIN' : 'DENY',
        'content-security-policy': page
          ? "frame-ancestors 'self'; base-uri 'none'; connect-src 'self'; form-action 'self'"
          : "frame-ancestors 'none'; default-src 'none'; sandbox"
      }
      res.writeHead(reply.statusCode, out)
      reply.pipe(res)
    })
    req.pipe(upstream)
  })
}

export function serverRoutes(publicOrigin, socket = socketPath) {
  const target = new URL(publicOrigin)
  if (target.origin !== publicOrigin || !['http:', 'https:'].includes(target.protocol)) {
    throw new TypeError('需要 DSH 的完整来源地址，不含路径')
  }
  return async (req, res, next) => {
    const raw = req.url || '/'
    if (!raw.startsWith(mount) && raw !== '/writing-v2') return next()
    if (req.headers.host !== target.host ||
        (req.headers.origin && req.headers.origin !== target.origin) ||
        ['cross-site', 'same-site'].includes(req.headers['sec-fetch-site'])) {
      return deny(res, 403, '请从当前 DSH 工作台打开')
    }
    const auth = globalThis.__DSH_FEASI_AUTH__
    if (typeof auth?.authenticateRequest !== 'function' || typeof auth.hasPermission !== 'function') {
      return deny(res, 503, '请检查 DSH 身份服务')
    }
    try {
      const user = auth.authenticateRequest(req, target.protocol === 'https:')
      if (!user) return deny(res, 401, '请重新登录 DSH')
      if (!permitted(auth, user)) return deny(res, 403, '当前账号未开通报告写作权限')
      if (req.method === 'GET' && raw === '/writing-v2') {
        res.writeHead(302, { location: mount, 'cache-control': 'no-store' })
        return res.end()
      }
      const path = raw.slice(mount.length - 1)
      const resource = path.split('?')[0]
      const allowed = ['/v2/session', '/v2/health', '/v2/projects'].includes(resource)
        || resource.startsWith('/v2/projects/')
      if (!(path === '/' && req.method === 'GET') && !allowed) {
        return deny(res, 404, '找不到请求的内容')
      }
      if (/[\\#\s]/.test(path) || /(?:^|\/)\.{1,2}(?:\/|$)/.test(resource) ||
          /%(?:2f|5c|2e)/i.test(resource)) return deny(res, 400, '请求路径无效')
      if (!['GET', 'PATCH', 'POST'].includes(req.method)) return deny(res, 405, '请求方式无效')
      if (req.headers['transfer-encoding']) return deny(res, 411, '需要明确的请求长度')
      const size = Number(req.headers['content-length'] || 0)
      if (!Number.isSafeInteger(size) || size < 0 || size > 25 * 1024 * 1024 ||
          (req.method === 'GET' && size !== 0)) return deny(res, 413, '请求体过大或大小无效')
      if (req.method !== 'GET' &&
          (req.headers.origin !== target.origin || req.headers['x-workbench'] !== 'v2')) {
        return deny(res, 403, '请在当前工作台内提交')
      }
      return await forward(req, res, path, user.username, socket)
    } catch {
      return deny(res, 503, '无法连接项目服务，请稍后重试。')
    }
  }
}
