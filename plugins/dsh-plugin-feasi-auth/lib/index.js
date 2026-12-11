import { homedir } from "node:os"
import { join } from "node:path"
import { AuthStore, normalizeAuthority } from "./auth-store.js"
import { AUTH_WIDGET_JS, renderLoginHtml } from "./login-page.js"

export const name = "feasi-auth-login"
export const inject = ["connection", "connection.authentication"]

const MAX_BODY_BYTES = 65536

function readJsonBody(req) {
  return new Promise((resolve, reject) => {
    const chunks = []
    let total = 0
    req.on("data", (chunk) => {
      total += chunk.length
      if (total > MAX_BODY_BYTES) {
        reject(new Error("payload_too_large"))
        req.destroy()
        return
      }
      chunks.push(chunk)
    })
    req.on("end", () => {
      try {
        const raw = Buffer.concat(chunks).toString("utf8").trim()
        resolve(raw ? JSON.parse(raw) : {})
      } catch {
        reject(new Error("invalid_json"))
      }
    })
    req.on("error", reject)
  })
}

function sendJson(res, status, data, extraHeaders = {}) {
  const body = JSON.stringify(data)
  res.writeHead(status, {
    "content-type": "application/json; charset=utf-8",
    "cache-control": "no-store",
    ...extraHeaders
  })
  res.end(body)
}

function isSafeRelativeNext(next) {
  return typeof next === "string" && next.startsWith("/") && !next.startsWith("//") && !next.startsWith("/login")
}

function isHtmlNavigation(req, pathname) {
  if (req.method !== "GET") return false
  if (
    pathname === "/login" ||
    pathname === "/logout" ||
    pathname.startsWith("/api/") ||
    pathname.startsWith("/plugins/") ||
    pathname.startsWith("/assets/") ||
    pathname === "/favicon.ico"
  ) {
    return false
  }
  if (pathname === "/" || pathname === "/index.html") return true
  const accept = String(req.headers?.accept || "")
  return accept.includes("text/html")
}

export async function apply(ctx, config = {}) {
  const dshHome = process.env.DSH_HOME || join(homedir(), ".dsh")
  const cookieMaxAgeDays = Number(config.cookieMaxAgeDays) > 0 ? Number(config.cookieMaxAgeDays) : 7
  const loginTitle = config.title || "可研报告推演写作平台"
  const loginSubtitle = config.subtitle || "DeepSeek Harness 企业工作台"
  const store = new AuthStore(dshHome, cookieMaxAgeDays)

  // Per-user owner peers keep full compatibility with native DSH RPCs while preserving exact user identity
  const peersByUsername = new Map()
  const usernameByPeer = new WeakMap()

  function getPeerForUser(username) {
    let peer = peersByUsername.get(username)
    if (!peer) {
      peer = ctx.connection.createPeer({ principal: { kind: "owner" } })
      peersByUsername.set(username, peer)
      usernameByPeer.set(peer, username)
    }
    return peer
  }

  function getUserByPeer(peer) {
    if (!peer) return null
    const uname = usernameByPeer.get(peer)
    if (!uname) return null
    return store.getUser(uname)
  }

  // Expose zero-fork host RBAC bridge for all installed application plugins
  globalThis.__DSH_FEASI_AUTH__ = {
    store,
    getUserByPeer,
    authenticateRequest: (req, secure = false) => store.authenticateRequest(req, secure),
    hasPermission: (user, key) => store.hasPermission(user, key),
    canAccessSpace: (user, spaceType, spaceId, ownerUser, action = "view") =>
      store.canAccessSpace(user, spaceType, spaceId, ownerUser, action),
    getActorContext: (user) => store.getActorContext(user),
    getPublicContextForUser: (username) => store.getPublicContextForUser(username)
  }

  // Register official DSH authentication provider
  ctx.connection.authentication.register({
    authenticate(request) {
      const secure = ctx.get("webServer")?.protocol === "https:"
      const user = store.authenticateRequest(request, secure)
      return user ? getPeerForUser(user.username) : undefined
    }
  })

  ctx.inject(["webServer"], (webCtx) => {
    const isSecure = () => webCtx.webServer.protocol === "https:"

    function requireAdmin(req, res) {
      const user = store.authenticateRequest(req, isSecure())
      if (!user) {
        sendJson(res, 401, { ok: false, error: "未登录或会话已过期" })
        return null
      }
      if (!user.isAdmin) {
        sendJson(res, 403, { ok: false, error: "仅管理员可执行此操作" })
        return null
      }
      return user
    }

    // 1. Intercept unauthenticated HTML navigation -> 302 /login
    webCtx.on("webserver/request", async (req, res, next) => {
      if (req.socket?.destroyed || res.destroyed) return
      const url = new URL(req.url ?? "/", "http://dsh.invalid")
      if (isHtmlNavigation(req, url.pathname)) {
        const user = store.authenticateRequest(req, isSecure())
        if (!user) {
          const nextParam = (url.pathname !== "/" && url.pathname !== "/index.html")
            ? `?next=${encodeURIComponent(url.pathname + url.search)}`
            : ""
          res.writeHead(302, {
            location: `/login${nextParam}`,
            "cache-control": "no-store"
          })
          res.end()
          return
        }
      }
      await next()
    })

    // 2. GET /login
    webCtx.effect(() => webCtx.webServer.register({
      kind: "exact",
      path: "/login",
      auth: "anonymous",
      handler(req, res) {
        if (req.method !== "GET" && req.method !== "HEAD") {
          res.writeHead(405, { allow: "GET, HEAD" })
          res.end()
          return
        }
        const url = new URL(req.url ?? "/login", "http://dsh.invalid")
        const user = store.authenticateRequest(req, isSecure())
        if (user) {
          const nextParam = url.searchParams.get("next")
          const target = isSafeRelativeNext(nextParam) ? nextParam : "/"
          res.writeHead(302, { location: target, "cache-control": "no-store" })
          res.end()
          return
        }
        const html = renderLoginHtml({ title: loginTitle, subtitle: loginSubtitle })
        res.writeHead(200, {
          "content-type": "text/html; charset=utf-8",
          "cache-control": "no-store"
        })
        res.end(req.method === "HEAD" ? undefined : html)
      }
    }), "feasi-auth-login: GET /login")

    // 3. POST /api/auth/login
    webCtx.effect(() => webCtx.webServer.register({
      kind: "exact",
      path: "/api/auth/login",
      auth: "anonymous",
      async handler(req, res) {
        if (req.method !== "POST") {
          res.writeHead(405, { allow: "POST" })
          res.end()
          return
        }
        const secure = isSecure()
        const authority = normalizeAuthority(req.headers, secure)
        if (!authority) {
          sendJson(res, 400, { ok: false, error: "缺少有效 Host 请求头" })
          return
        }
        let body
        try {
          body = await readJsonBody(req)
        } catch {
          sendJson(res, 400, { ok: false, error: "请求体格式无效" })
          return
        }
        const username = typeof body.username === "string" ? body.username.trim() : ""
        const password = typeof body.password === "string" ? body.password : ""
        const rateKey = `${req.socket?.remoteAddress || "unknown"}:${username}`
        if (!store.checkRateLimit(rateKey)) {
          sendJson(res, 429, { ok: false, error: "尝试次数过多，请 5 分钟后再试" })
          return
        }
        const user = store.verifyCredentials(username, password)
        if (!user) {
          store.recordFailure(rateKey)
          sendJson(res, 401, { ok: false, error: "账号或密码错误" })
          return
        }
        store.clearFailure(rateKey)
        const token = store.mintToken(user.username, authority)
        sendJson(res, 200, { ok: true, user }, {
          "set-cookie": store.buildSetCookie(token, secure)
        })
      }
    }), "feasi-auth-login: POST /api/auth/login")

    // 4. POST /api/auth/logout
    webCtx.effect(() => webCtx.webServer.register({
      kind: "exact",
      path: "/api/auth/logout",
      auth: "anonymous",
      handler(req, res) {
        if (req.method !== "POST") {
          res.writeHead(405, { allow: "POST" })
          res.end()
          return
        }
        sendJson(res, 200, { ok: true }, {
          "set-cookie": store.buildClearCookie(isSecure())
        })
      }
    }), "feasi-auth-login: POST /api/auth/logout")

    // 5. GET /logout
    webCtx.effect(() => webCtx.webServer.register({
      kind: "exact",
      path: "/logout",
      auth: "anonymous",
      handler(req, res) {
        res.writeHead(302, {
          location: "/login",
          "cache-control": "no-store",
          "set-cookie": store.buildClearCookie(isSecure())
        })
        res.end()
      }
    }), "feasi-auth-login: GET /logout")

    // 6. GET /api/auth/me (returns user, permissions, visible departments/projects/users)
    webCtx.effect(() => webCtx.webServer.register({
      kind: "exact",
      path: "/api/auth/me",
      auth: "anonymous",
      handler(req, res) {
        const user = store.authenticateRequest(req, isSecure())
        if (!user) {
          sendJson(res, 401, { authenticated: false })
          return
        }
        const ctxData = store.getPublicContextForUser(user.username)
        sendJson(res, 200, { authenticated: true, ...ctxData })
      }
    }), "feasi-auth-login: GET /api/auth/me")

    // 7. Admin RBAC Endpoints (strictly require isAdmin)
    webCtx.effect(() => webCtx.webServer.register({
      kind: "exact",
      path: "/api/auth/admin/overview",
      auth: "anonymous",
      handler(req, res) {
        const admin = requireAdmin(req, res)
        if (!admin) return
        sendJson(res, 200, { ok: true, ...store.getAdminOverview() })
      }
    }), "feasi-auth-login: GET /api/auth/admin/overview")

    webCtx.effect(() => webCtx.webServer.register({
      kind: "exact",
      path: "/api/auth/admin/users/create",
      auth: "anonymous",
      async handler(req, res) {
        if (req.method !== "POST") { res.writeHead(405); res.end(); return }
        const admin = requireAdmin(req, res)
        if (!admin) return
        try {
          const body = await readJsonBody(req)
          const created = store.createUser(body)
          sendJson(res, 200, { ok: true, user: created })
        } catch (err) {
          sendJson(res, 400, { ok: false, error: err instanceof Error ? err.message : String(err) })
        }
      }
    }), "feasi-auth-login: POST /api/auth/admin/users/create")

    webCtx.effect(() => webCtx.webServer.register({
      kind: "exact",
      path: "/api/auth/admin/users/update",
      auth: "anonymous",
      async handler(req, res) {
        if (req.method !== "POST") { res.writeHead(405); res.end(); return }
        const admin = requireAdmin(req, res)
        if (!admin) return
        try {
          const body = await readJsonBody(req)
          const updated = store.updateUser(body, admin.username)
          sendJson(res, 200, { ok: true, user: updated })
        } catch (err) {
          sendJson(res, 400, { ok: false, error: err instanceof Error ? err.message : String(err) })
        }
      }
    }), "feasi-auth-login: POST /api/auth/admin/users/update")

    webCtx.effect(() => webCtx.webServer.register({
      kind: "exact",
      path: "/api/auth/admin/users/delete",
      auth: "anonymous",
      async handler(req, res) {
        if (req.method !== "POST") { res.writeHead(405); res.end(); return }
        const admin = requireAdmin(req, res)
        if (!admin) return
        try {
          const body = await readJsonBody(req)
          const result = store.deleteUser(body.username, admin.username)
          sendJson(res, 200, { ok: true, ...result })
        } catch (err) {
          sendJson(res, 400, { ok: false, error: err instanceof Error ? err.message : String(err) })
        }
      }
    }), "feasi-auth-login: POST /api/auth/admin/users/delete")

    webCtx.effect(() => webCtx.webServer.register({
      kind: "exact",
      path: "/api/auth/admin/departments/save",
      auth: "anonymous",
      async handler(req, res) {
        if (req.method !== "POST") { res.writeHead(405); res.end(); return }
        const admin = requireAdmin(req, res)
        if (!admin) return
        try {
          const body = await readJsonBody(req)
          const department = store.saveDepartment(body)
          sendJson(res, 200, { ok: true, department })
        } catch (err) {
          sendJson(res, 400, { ok: false, error: err instanceof Error ? err.message : String(err) })
        }
      }
    }), "feasi-auth-login: POST /api/auth/admin/departments/save")

    webCtx.effect(() => webCtx.webServer.register({
      kind: "exact",
      path: "/api/auth/admin/departments/delete",
      auth: "anonymous",
      async handler(req, res) {
        if (req.method !== "POST") { res.writeHead(405); res.end(); return }
        const admin = requireAdmin(req, res)
        if (!admin) return
        try {
          const body = await readJsonBody(req)
          const result = store.deleteDepartment(body.id)
          sendJson(res, 200, { ok: true, ...result })
        } catch (err) {
          sendJson(res, 400, { ok: false, error: err instanceof Error ? err.message : String(err) })
        }
      }
    }), "feasi-auth-login: POST /api/auth/admin/departments/delete")

    webCtx.effect(() => webCtx.webServer.register({
      kind: "exact",
      path: "/api/auth/admin/projects/save",
      auth: "anonymous",
      async handler(req, res) {
        if (req.method !== "POST") { res.writeHead(405); res.end(); return }
        const admin = requireAdmin(req, res)
        if (!admin) return
        try {
          const body = await readJsonBody(req)
          const project = store.saveProject(body)
          sendJson(res, 200, { ok: true, project })
        } catch (err) {
          sendJson(res, 400, { ok: false, error: err instanceof Error ? err.message : String(err) })
        }
      }
    }), "feasi-auth-login: POST /api/auth/admin/projects/save")

    webCtx.effect(() => webCtx.webServer.register({
      kind: "exact",
      path: "/api/auth/admin/projects/delete",
      auth: "anonymous",
      async handler(req, res) {
        if (req.method !== "POST") { res.writeHead(405); res.end(); return }
        const admin = requireAdmin(req, res)
        if (!admin) return
        try {
          const body = await readJsonBody(req)
          const result = store.deleteProject(body.id)
          sendJson(res, 200, { ok: true, ...result })
        } catch (err) {
          sendJson(res, 400, { ok: false, error: err instanceof Error ? err.message : String(err) })
        }
      }
    }), "feasi-auth-login: POST /api/auth/admin/projects/delete")

    // 8. GET /api/auth/widget.js + subtle index injection for user/logout pill
    webCtx.effect(() => webCtx.webServer.register({
      kind: "exact",
      path: "/api/auth/widget.js",
      auth: "anonymous",
      handler(req, res) {
        res.writeHead(200, {
          "content-type": "application/javascript; charset=utf-8",
          "cache-control": "no-store"
        })
        res.end(AUTH_WIDGET_JS)
      }
    }), "feasi-auth-login: GET /api/auth/widget.js")

    webCtx.effect(() => webCtx.webServer.tapIndex((html) => {
      if (html.includes("/api/auth/widget.js")) return html
      return html.replace("</body>", `<script defer src="/api/auth/widget.js"></script></body>`)
    }), "feasi-auth-login: index widget")
  })

  ctx.on("webserver/entry-url", (baseUrl, entries) => {
    entries.push({ label: "dsh web (login)", url: new URL("./login", baseUrl).href, open: true })
  })
}
