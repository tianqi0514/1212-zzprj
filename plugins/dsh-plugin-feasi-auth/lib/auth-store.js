import { createHmac, randomBytes, scryptSync, timingSafeEqual } from "node:crypto"
import { chmodSync, existsSync, mkdirSync, readFileSync, renameSync, statSync, writeFileSync } from "node:fs"
import { dirname, join } from "node:path"

export const COOKIE_NAME = "dsh_feasi_session"
const SCRYPT_KEYLEN = 64

export const PERMISSION_GROUPS = [
  {
    group: "标准规范",
    items: [
      { key: "standards.view", label: "查看标准与目录" },
      { key: "standards.upload", label: "上传、建文件夹与编辑" },
      { key: "standards.confirm", label: "审核确认参数与状态" },
      { key: "standards.delete", label: "删除标准与文件夹" }
    ]
  },
  {
    group: "历史报告 · 个人空间",
    items: [
      { key: "reports.personal.view", label: "查看个人空间" },
      { key: "reports.personal.upload", label: "上传、建文件夹与编辑" },
      { key: "reports.personal.delete", label: "删除个人报告" }
    ]
  },
  {
    group: "历史报告 · 部门空间",
    items: [
      { key: "reports.department.view", label: "查看所属部门报告" },
      { key: "reports.department.upload", label: "上传、建文件夹与编辑" },
      { key: "reports.department.confirm", label: "审核入库与确认切片" },
      { key: "reports.department.delete", label: "删除部门报告" }
    ]
  },
  {
    group: "历史报告 · 项目空间",
    items: [
      { key: "reports.project.view", label: "查看参与项目报告" },
      { key: "reports.project.upload", label: "上传、建文件夹与编辑" },
      { key: "reports.project.confirm", label: "审核入库与确认切片" },
      { key: "reports.project.delete", label: "删除项目报告" }
    ]
  },
  {
    group: "推导规则与模块",
    items: [
      { key: "rules.view", label: "查看推导规则" },
      { key: "rules.edit", label: "抽取与编辑规则" },
      { key: "rules.review", label: "专家核对（通过/驳回）" },
      { key: "module.deduct", label: "立项推演入口" },
      { key: "module.write", label: "报告写作入口" }
    ]
  }
]

export const ALL_PERMISSION_KEYS = PERMISSION_GROUPS.flatMap((g) => g.items.map((x) => x.key))

export function makePermissionMap(overrides = {}, defaultVal = false) {
  const out = {}
  for (const k of ALL_PERMISSION_KEYS) {
    out[k] = typeof overrides[k] === "boolean" ? overrides[k] : Boolean(defaultVal)
  }
  return out
}

export const PERMISSION_PRESETS = {
  admin: {
    label: "超级管理员",
    isAdmin: true,
    permissions: makePermissionMap({}, true)
  },
  expert: {
    label: "审稿专家",
    isAdmin: false,
    permissions: makePermissionMap({
      "standards.view": true,
      "standards.upload": true,
      "standards.confirm": true,
      "reports.personal.view": true,
      "reports.personal.upload": true,
      "reports.personal.delete": true,
      "reports.department.view": true,
      "reports.department.upload": true,
      "reports.department.confirm": true,
      "reports.project.view": true,
      "reports.project.upload": true,
      "reports.project.confirm": true,
      "rules.view": true,
      "rules.edit": true,
      "rules.review": true,
      "module.deduct": true,
      "module.write": true
    }, false)
  },
  consultant: {
    label: "标准咨询师",
    isAdmin: false,
    permissions: makePermissionMap({
      "standards.view": true,
      "reports.personal.view": true,
      "reports.personal.upload": true,
      "reports.personal.delete": true,
      "reports.department.view": true,
      "reports.department.upload": true,
      "reports.project.view": true,
      "reports.project.upload": true,
      "rules.view": true,
      "module.deduct": true,
      "module.write": true
    }, false)
  },
  viewer: {
    label: "只读成员",
    isAdmin: false,
    permissions: makePermissionMap({
      "standards.view": true,
      "reports.personal.view": true,
      "reports.department.view": true,
      "reports.project.view": true,
      "rules.view": true
    }, false)
  }
}

export function hashPassword(password, saltHex = randomBytes(16).toString("hex")) {
  const derived = scryptSync(String(password), saltHex, SCRYPT_KEYLEN).toString("hex")
  return `scrypt$${saltHex}$${derived}`
}

export function verifyPassword(password, stored) {
  if (typeof stored !== "string") return false
  const parts = stored.split("$")
  if (parts.length !== 3 || parts[0] !== "scrypt") return false
  const [, saltHex, hashHex] = parts
  try {
    const expected = Buffer.from(hashHex, "hex")
    const actual = scryptSync(String(password), saltHex, expected.length)
    return expected.length === actual.length && timingSafeEqual(expected, actual)
  } catch {
    return false
  }
}

function readHeader(headers, name) {
  if (!headers) return undefined
  if (typeof headers.get === "function") return headers.get(name) ?? undefined
  const v = headers[name] ?? headers[name.toLowerCase()] ?? headers[name[0].toUpperCase() + name.slice(1)]
  if (Array.isArray(v)) return v.join("; ")
  return typeof v === "string" ? v : undefined
}

export function normalizeAuthority(headers, secure = false) {
  const host = readHeader(headers, "host")
  if (typeof host !== "string" || !host.trim()) return undefined
  const lower = host.trim().toLowerCase()
  if (secure && lower.endsWith(":443")) return lower.slice(0, -4)
  if (!secure && lower.endsWith(":80")) return lower.slice(0, -3)
  return lower
}

export function parseCookie(headers, name) {
  const str = readHeader(headers, "cookie")
  if (typeof str !== "string") return undefined
  for (const part of str.split(";")) {
    const idx = part.indexOf("=")
    if (idx === -1) continue
    const k = part.slice(0, idx).trim()
    if (k === name) return decodeURIComponent(part.slice(idx + 1).trim())
  }
  return undefined
}

function slugId(prefix, raw) {
  const clean = String(raw || "").trim().toLowerCase().replace(/[^a-z0-9_-]+/g, "")
  if (clean) return `${prefix}-${clean.slice(0, 24)}`
  return `${prefix}-${randomBytes(4).toString("hex")}`
}

export class AuthStore {
  constructor(dshHome, cookieMaxAgeDays = 7) {
    this.dshHome = dshHome
    this.secretPath = join(dshHome, ".feasi-auth-secret")
    this.usersPath = join(dshHome, "feasi-auth-users.json")
    this.maxAgeMs = Math.max(1, cookieMaxAgeDays) * 24 * 60 * 60 * 1000
    this.dataCache = null
    this.dataMtimeMs = 0
    this.failures = new Map()
    this.secret = this.loadOrCreateSecret()
    this.ensureAndMigrateStore()
  }

  loadOrCreateSecret() {
    mkdirSync(dirname(this.secretPath), { recursive: true })
    if (existsSync(this.secretPath)) {
      const content = readFileSync(this.secretPath, "utf8").trim()
      if (content.length >= 32) return Buffer.from(content, "hex")
    }
    const buf = randomBytes(32)
    writeFileSync(this.secretPath, buf.toString("hex") + "\n", { mode: 0o600 })
    try { chmodSync(this.secretPath, 0o600) } catch {}
    return buf
  }

  defaultDepartments(now) {
    return [
      { id: "dept-edu", name: "教育咨询部", description: "中小学及高校教育设施可研编制", createdAt: now },
      { id: "dept-sci", name: "科研与产业部", description: "科研院所与公共设施可研编制", createdAt: now }
    ]
  }

  defaultProjects(now) {
    return [
      { id: "proj-chaoyang", name: "朝阳学校项目组", departmentId: "dept-edu", description: "朝阳区学校类可研项目空间", createdAt: now },
      { id: "proj-shufe", name: "高校科研项目组", departmentId: "dept-sci", description: "高校大数据及科研楼项目空间", createdAt: now }
    ]
  }

  saveStore(data) {
    mkdirSync(dirname(this.usersPath), { recursive: true })
    const tmpPath = `${this.usersPath}.${process.pid}.${Date.now()}.tmp`
    writeFileSync(tmpPath, JSON.stringify(data, null, 2) + "\n", { mode: 0o600 })
    renameSync(tmpPath, this.usersPath)
    try { chmodSync(this.usersPath, 0o600) } catch {}
    const st = statSync(this.usersPath)
    this.dataCache = data
    this.dataMtimeMs = st.mtimeMs
  }

  ensureAndMigrateStore() {
    const now = new Date().toISOString()
    if (!existsSync(this.usersPath)) {
      const initial = {
        version: 2,
        departments: this.defaultDepartments(now),
        projects: this.defaultProjects(now),
        users: {
          tianqi: {
            username: "tianqi",
            displayName: "tianqi",
            passwordHash: hashPassword("123456"),
            enabled: true,
            isAdmin: true,
            roleLabel: "超级管理员",
            departmentIds: ["dept-edu", "dept-sci"],
            projectIds: ["proj-chaoyang", "proj-shufe"],
            permissions: makePermissionMap({}, true),
            createdAt: now,
            updatedAt: now
          },
          user1: {
            username: "user1",
            displayName: "咨询师 user1",
            passwordHash: hashPassword("123456"),
            enabled: true,
            isAdmin: false,
            roleLabel: "标准咨询师",
            departmentIds: ["dept-edu"],
            projectIds: ["proj-chaoyang"],
            permissions: { ...PERMISSION_PRESETS.consultant.permissions },
            createdAt: now,
            updatedAt: now
          }
        }
      }
      this.saveStore(initial)
      return
    }

    const parsed = JSON.parse(readFileSync(this.usersPath, "utf8"))
    let changed = false
    if (!parsed.version || parsed.version < 2) {
      parsed.version = 2
      changed = true
    }
    if (!Array.isArray(parsed.departments) || parsed.departments.length === 0) {
      parsed.departments = this.defaultDepartments(now)
      changed = true
    }
    if (!Array.isArray(parsed.projects) || parsed.projects.length === 0) {
      parsed.projects = this.defaultProjects(now)
      changed = true
    }
    if (!parsed.users || typeof parsed.users !== "object") {
      parsed.users = {}
      changed = true
    }
    const allDeptIds = parsed.departments.map((d) => d.id)
    const allProjIds = parsed.projects.map((p) => p.id)

    for (const [uname, u] of Object.entries(parsed.users)) {
      if (!u.username) { u.username = uname; changed = true }
      if (typeof u.isAdmin !== "boolean") {
        u.isAdmin = uname === "tianqi"
        changed = true
      }
      if (!u.roleLabel) {
        u.roleLabel = u.isAdmin ? "超级管理员" : "标准咨询师"
        changed = true
      }
      if (!Array.isArray(u.departmentIds)) {
        u.departmentIds = u.isAdmin ? [...allDeptIds] : [allDeptIds[0]].filter(Boolean)
        changed = true
      }
      if (!Array.isArray(u.projectIds)) {
        u.projectIds = u.isAdmin ? [...allProjIds] : [allProjIds[0]].filter(Boolean)
        changed = true
      }
      if (!u.permissions || typeof u.permissions !== "object") {
        u.permissions = u.isAdmin
          ? makePermissionMap({}, true)
          : { ...PERMISSION_PRESETS.consultant.permissions }
        changed = true
      } else {
        const normalized = makePermissionMap(u.permissions, u.isAdmin)
        if (JSON.stringify(normalized) !== JSON.stringify(u.permissions)) {
          u.permissions = normalized
          changed = true
        }
      }
    }

    // Ensure preset consultant test user `user1` exists on v1->v2 migration
    if (!parsed.users.user1 && changed) {
      parsed.users.user1 = {
        username: "user1",
        displayName: "咨询师 user1",
        passwordHash: hashPassword("123456"),
        enabled: true,
        isAdmin: false,
        roleLabel: "标准咨询师",
        departmentIds: [allDeptIds[0]].filter(Boolean),
        projectIds: [allProjIds[0]].filter(Boolean),
        permissions: { ...PERMISSION_PRESETS.consultant.permissions },
        createdAt: now,
        updatedAt: now
      }
    }

    if (changed) {
      this.saveStore(parsed)
    } else {
      const st = statSync(this.usersPath)
      this.dataCache = parsed
      this.dataMtimeMs = st.mtimeMs
    }
  }

  loadStore() {
    this.ensureAndMigrateStore()
    const st = statSync(this.usersPath)
    if (this.dataCache && st.mtimeMs === this.dataMtimeMs) return this.dataCache
    const parsed = JSON.parse(readFileSync(this.usersPath, "utf8"))
    this.dataCache = parsed
    this.dataMtimeMs = st.mtimeMs
    return parsed
  }

  sanitizeUser(u) {
    if (!u) return null
    const isAdmin = Boolean(u.isAdmin)
    return {
      username: u.username,
      displayName: u.displayName || u.username,
      enabled: u.enabled !== false,
      isAdmin,
      roleLabel: u.roleLabel || (isAdmin ? "超级管理员" : "普通成员"),
      departmentIds: Array.isArray(u.departmentIds) ? [...u.departmentIds] : [],
      projectIds: Array.isArray(u.projectIds) ? [...u.projectIds] : [],
      permissions: isAdmin ? makePermissionMap({}, true) : makePermissionMap(u.permissions || {}, false),
      createdAt: u.createdAt || "",
      updatedAt: u.updatedAt || ""
    }
  }

  getUser(username) {
    const store = this.loadStore()
    const u = store.users?.[username]
    if (!u || u.enabled === false) return null
    return this.sanitizeUser(u)
  }

  getPublicContextForUser(username) {
    const store = this.loadStore()
    const user = this.getUser(username)
    if (!user) return null
    const allDepts = store.departments || []
    const allProjs = store.projects || []
    const visibleDepts = user.isAdmin
      ? allDepts
      : allDepts.filter((d) => user.departmentIds.includes(d.id))
    const visibleProjs = user.isAdmin
      ? allProjs
      : allProjs.filter((p) => user.projectIds.includes(p.id))
    const allUsers = user.isAdmin
      ? Object.values(store.users || {}).map((u) => ({
          username: u.username,
          displayName: u.displayName || u.username,
          isAdmin: Boolean(u.isAdmin),
          enabled: u.enabled !== false
        }))
      : [{ username: user.username, displayName: user.displayName, isAdmin: false, enabled: true }]
    return {
      user,
      departments: visibleDepts,
      projects: visibleProjs,
      visibleUsers: allUsers,
      permissionGroups: PERMISSION_GROUPS
    }
  }

  getAdminOverview() {
    const store = this.loadStore()
    const users = Object.values(store.users || {})
      .map((u) => this.sanitizeUser(u))
      .sort((a, b) => (b.isAdmin ? 1 : 0) - (a.isAdmin ? 1 : 0) || a.username.localeCompare(b.username))
    return {
      users,
      departments: store.departments || [],
      projects: store.projects || [],
      permissionGroups: PERMISSION_GROUPS,
      presets: PERMISSION_PRESETS
    }
  }

  hasPermission(user, permKey) {
    if (!user || user.enabled === false) return false
    if (user.isAdmin) return true
    return Boolean(user.permissions && user.permissions[permKey])
  }

  canAccessSpace(user, spaceType, spaceId, ownerUser, action = "view") {
    if (!user || user.enabled === false) return false
    if (user.isAdmin) return true
    const st = String(spaceType || "personal")
    if (st === "personal") {
      if (ownerUser && ownerUser !== user.username) return false
      const key = action === "confirm" ? "reports.personal.upload" : `reports.personal.${action}`
      return this.hasPermission(user, key)
    }
    if (st === "department") {
      if (spaceId && !user.departmentIds.includes(spaceId)) return false
      return this.hasPermission(user, `reports.department.${action}`)
    }
    if (st === "project") {
      if (spaceId && !user.projectIds.includes(spaceId)) return false
      return this.hasPermission(user, `reports.project.${action}`)
    }
    return false
  }

  getActorContext(user) {
    if (!user) return null
    return {
      username: user.username,
      display_name: user.displayName || user.username,
      is_admin: Boolean(user.isAdmin),
      department_ids: Array.isArray(user.departmentIds) ? [...user.departmentIds] : [],
      project_ids: Array.isArray(user.projectIds) ? [...user.projectIds] : [],
      permissions: user.permissions || {}
    }
  }

  // ---- Admin Mutations ----
  createUser(input) {
    const store = this.loadStore()
    const username = String(input?.username || "").trim()
    const password = String(input?.password || "")
    if (!/^[a-zA-Z0-9._-]{2,32}$/.test(username)) {
      throw new Error("用户名须为 2-32 位字母、数字、点、下划线或短横线")
    }
    if (password.length < 6) {
      throw new Error("初始密码至少 6 位")
    }
    if (store.users[username]) {
      throw new Error(`账号「${username}」已存在`)
    }
    const now = new Date().toISOString()
    const isAdmin = Boolean(input?.isAdmin)
    const validDeptIds = new Set((store.departments || []).map((d) => d.id))
    const validProjIds = new Set((store.projects || []).map((p) => p.id))
    const departmentIds = Array.isArray(input?.departmentIds)
      ? [...new Set(input.departmentIds.filter((id) => validDeptIds.has(id)))]
      : []
    const projectIds = Array.isArray(input?.projectIds)
      ? [...new Set(input.projectIds.filter((id) => validProjIds.has(id)))]
      : []
    const perms = isAdmin
      ? makePermissionMap({}, true)
      : makePermissionMap(input?.permissions || PERMISSION_PRESETS.consultant.permissions, false)

    store.users[username] = {
      username,
      displayName: String(input?.displayName || username).trim() || username,
      passwordHash: hashPassword(password),
      enabled: input?.enabled !== false,
      isAdmin,
      roleLabel: String(input?.roleLabel || (isAdmin ? "管理员" : "普通成员")).trim(),
      departmentIds,
      projectIds,
      permissions: perms,
      createdAt: now,
      updatedAt: now
    }
    this.saveStore(store)
    return this.sanitizeUser(store.users[username])
  }

  updateUser(input, actingUsername) {
    const store = this.loadStore()
    const username = String(input?.username || "").trim()
    const u = store.users[username]
    if (!u) throw new Error(`账号「${username}」不存在`)

    const nextEnabled = typeof input?.enabled === "boolean" ? input.enabled : u.enabled !== false
    const nextIsAdmin = typeof input?.isAdmin === "boolean" ? input.isAdmin : Boolean(u.isAdmin)

    // Protect last active admin
    const otherActiveAdmins = Object.values(store.users).filter(
      (x) => x.username !== username && x.isAdmin && x.enabled !== false
    )
    if (u.isAdmin && (!nextIsAdmin || !nextEnabled) && otherActiveAdmins.length === 0) {
      throw new Error("系统至少需保留一名启用状态的管理员")
    }
    if (username === actingUsername && (!nextEnabled || !nextIsAdmin)) {
      throw new Error("不能禁用当前登录的管理员或取消自身管理员角色")
    }

    if (typeof input?.displayName === "string" && input.displayName.trim()) {
      u.displayName = input.displayName.trim()
    }
    if (typeof input?.roleLabel === "string" && input.roleLabel.trim()) {
      u.roleLabel = input.roleLabel.trim()
    } else if (nextIsAdmin && u.roleLabel === "普通成员") {
      u.roleLabel = "管理员"
    }
    u.enabled = nextEnabled
    u.isAdmin = nextIsAdmin

    if (typeof input?.newPassword === "string" && input.newPassword.length > 0) {
      if (input.newPassword.length < 6) throw new Error("新密码至少 6 位")
      u.passwordHash = hashPassword(input.newPassword)
    }

    const validDeptIds = new Set((store.departments || []).map((d) => d.id))
    const validProjIds = new Set((store.projects || []).map((p) => p.id))
    if (Array.isArray(input?.departmentIds)) {
      u.departmentIds = [...new Set(input.departmentIds.filter((id) => validDeptIds.has(id)))]
    }
    if (Array.isArray(input?.projectIds)) {
      u.projectIds = [...new Set(input.projectIds.filter((id) => validProjIds.has(id)))]
    }
    if (nextIsAdmin) {
      u.permissions = makePermissionMap({}, true)
    } else if (input?.permissions && typeof input.permissions === "object") {
      u.permissions = makePermissionMap(input.permissions, false)
    }
    u.updatedAt = new Date().toISOString()
    this.saveStore(store)
    return this.sanitizeUser(u)
  }

  deleteUser(username, actingUsername) {
    const store = this.loadStore()
    const target = String(username || "").trim()
    const u = store.users[target]
    if (!u) throw new Error("账号不存在")
    if (target === actingUsername) throw new Error("不能删除当前登录账号")
    if (u.isAdmin) {
      const otherAdmins = Object.values(store.users).filter(
        (x) => x.username !== target && x.isAdmin && x.enabled !== false
      )
      if (otherAdmins.length === 0) throw new Error("至少需保留一名管理员账号")
    }
    delete store.users[target]
    this.saveStore(store)
    return { deleted: target }
  }

  saveDepartment(input) {
    const store = this.loadStore()
    const name = String(input?.name || "").trim()
    if (!name) throw new Error("部门名称不能为空")
    const id = String(input?.id || "").trim() || slugId("dept", name)
    const now = new Date().toISOString()
    const idx = (store.departments || []).findIndex((d) => d.id === id)
    const rec = {
      id,
      name,
      description: String(input?.description || "").trim(),
      createdAt: idx >= 0 ? store.departments[idx].createdAt : now
    }
    if (idx >= 0) store.departments[idx] = rec
    else store.departments.push(rec)

    // Auto-grant admins access
    for (const u of Object.values(store.users || {})) {
      if (u.isAdmin && !u.departmentIds.includes(id)) u.departmentIds.push(id)
    }
    this.saveStore(store)
    return rec
  }

  deleteDepartment(id) {
    const store = this.loadStore()
    const target = String(id || "").trim()
    store.departments = (store.departments || []).filter((d) => d.id !== target)
    for (const u of Object.values(store.users || {})) {
      u.departmentIds = (u.departmentIds || []).filter((x) => x !== target)
    }
    this.saveStore(store)
    return { deleted: target }
  }

  saveProject(input) {
    const store = this.loadStore()
    const name = String(input?.name || "").trim()
    if (!name) throw new Error("项目空间名称不能为空")
    const id = String(input?.id || "").trim() || slugId("proj", name)
    const now = new Date().toISOString()
    const idx = (store.projects || []).findIndex((p) => p.id === id)
    const rec = {
      id,
      name,
      departmentId: String(input?.departmentId || "").trim(),
      description: String(input?.description || "").trim(),
      createdAt: idx >= 0 ? store.projects[idx].createdAt : now
    }
    if (idx >= 0) store.projects[idx] = rec
    else store.projects.push(rec)

    for (const u of Object.values(store.users || {})) {
      if (u.isAdmin && !u.projectIds.includes(id)) u.projectIds.push(id)
    }
    this.saveStore(store)
    return rec
  }

  deleteProject(id) {
    const store = this.loadStore()
    const target = String(id || "").trim()
    store.projects = (store.projects || []).filter((p) => p.id !== target)
    for (const u of Object.values(store.users || {})) {
      u.projectIds = (u.projectIds || []).filter((x) => x !== target)
    }
    this.saveStore(store)
    return { deleted: target }
  }

  // ---- Auth & Cookies ----
  checkRateLimit(key) {
    const now = Date.now()
    const rec = this.failures.get(key)
    if (!rec) return true
    if (now - rec.windowStart > 5 * 60 * 1000) {
      this.failures.delete(key)
      return true
    }
    return rec.count < 20
  }

  recordFailure(key) {
    const now = Date.now()
    const rec = this.failures.get(key)
    if (!rec || now - rec.windowStart > 5 * 60 * 1000) {
      this.failures.set(key, { count: 1, windowStart: now })
    } else {
      rec.count += 1
    }
  }

  clearFailure(key) {
    this.failures.delete(key)
  }

  verifyCredentials(username, password) {
    const store = this.loadStore()
    const u = store.users?.[username]
    if (!u || u.enabled === false) return null
    if (!verifyPassword(password, u.passwordHash)) return null
    return this.sanitizeUser(u)
  }

  mintToken(username, authority) {
    const now = Date.now()
    const payload = {
      v: 1,
      u: username,
      a: authority,
      iat: now,
      exp: now + this.maxAgeMs
    }
    const body = Buffer.from(JSON.stringify(payload), "utf8").toString("base64url")
    const sig = createHmac("sha256", this.secret).update(`v1.${body}`).digest("base64url")
    return `v1.${body}.${sig}`
  }

  verifyToken(token, authority) {
    if (typeof token !== "string") return null
    const parts = token.split(".")
    if (parts.length !== 3 || parts[0] !== "v1") return null
    const [, body, sig] = parts
    const expectedSig = createHmac("sha256", this.secret).update(`v1.${body}`).digest()
    let actualSig
    try {
      actualSig = Buffer.from(sig, "base64url")
    } catch {
      return null
    }
    if (expectedSig.length !== actualSig.length || !timingSafeEqual(expectedSig, actualSig)) return null
    try {
      const payload = JSON.parse(Buffer.from(body, "base64url").toString("utf8"))
      const now = Date.now()
      if (!payload || payload.v !== 1 || typeof payload.u !== "string") return null
      if (authority && payload.a !== authority) return null
      if (typeof payload.iat !== "number" || typeof payload.exp !== "number") return null
      if (payload.iat > now + 60_000 || payload.exp <= now) return null
      return this.getUser(payload.u)
    } catch {
      return null
    }
  }

  authenticateRequest(request, secure = false) {
    const authority = normalizeAuthority(request?.headers, secure)
    if (!authority) return null
    const token = parseCookie(request?.headers, COOKIE_NAME)
    if (!token) return null
    return this.verifyToken(token, authority)
  }

  buildSetCookie(token, secure = false) {
    const maxAgeSec = Math.floor(this.maxAgeMs / 1000)
    const expires = new Date(Date.now() + this.maxAgeMs).toUTCString()
    const attrs = [
      `${COOKIE_NAME}=${encodeURIComponent(token)}`,
      `Max-Age=${maxAgeSec}`,
      `Expires=${expires}`,
      "Path=/",
      "HttpOnly",
      "SameSite=Lax"
    ]
    if (secure) attrs.push("Secure")
    return attrs.join("; ")
  }

  buildClearCookie(secure = false) {
    const attrs = [
      `${COOKIE_NAME}=`,
      "Max-Age=0",
      "Expires=Thu, 01 Jan 1970 00:00:00 GMT",
      "Path=/",
      "HttpOnly",
      "SameSite=Lax"
    ]
    if (secure) attrs.push("Secure")
    return attrs.join("; ")
  }
}
