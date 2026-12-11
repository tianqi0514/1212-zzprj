import { createReadStream, createWriteStream, existsSync, mkdirSync, statSync } from "node:fs"
import { basename, dirname, extname, join, resolve, sep } from "node:path"
import { Readable, Writable } from "node:stream"

export const name = "feasi-archive"
export const inject = ["connection"]

const CHANNEL = "/feasi"

const ROUTE_MAP = {
  "health": "/health",
  "folders.list": "/v1/archive/folders/list",
  "folders.create": "/v1/archive/folders/create",
  "folders.delete": "/v1/archive/folders/delete",
  "standards.importXlsx": "/v1/archive/standards/import-xlsx",
  "standards.reconcile": "/v1/archive/standards/reconcile",
  "standards.ingestFiles": "/v1/archive/standards/ingest-files",
  "standards.list": "/v1/archive/standards/list",
  "standards.detail": "/v1/archive/standards/detail",
  "standards.update": "/v1/archive/standards/update",
  "standards.move": "/v1/archive/standards/move",
  "standards.upsertParam": "/v1/archive/standards/params/upsert",
  "standards.deleteParam": "/v1/archive/standards/params/delete",
  "standards.searchParams": "/v1/archive/standards/params/search",
  "standards.confirmParam": "/v1/archive/standards/confirm-param",
  "standards.confirmParamsBatch": "/v1/archive/standards/confirm-params-batch",
  "standards.updateStatus": "/v1/archive/standards/update-status",
  "standards.refine": "/v1/archive/standards/refine",
  "standards.delete": "/v1/archive/standards/delete",
  "reports.ingest": "/v1/archive/reports/ingest",
  "reports.ingestFiles": "/v1/archive/reports/ingest-files",
  "reports.list": "/v1/archive/reports/list",
  "reports.detail": "/v1/archive/reports/detail",
  "reports.update": "/v1/archive/reports/update",
  "reports.move": "/v1/archive/reports/move",
  "reports.updateChunk": "/v1/archive/reports/update-chunk",
  "reports.confirmChunk": "/v1/archive/reports/confirm-chunk",
  "reports.confirmChunksBatch": "/v1/archive/reports/confirm-chunks-batch",
  "reports.updateBlock": "/v1/archive/reports/update-block",
  "reports.confirmBlock": "/v1/archive/reports/confirm-block",
  "reports.reingest": "/v1/archive/reports/reingest",
  "reports.confirm": "/v1/archive/reports/confirm",
  "reports.refineChunk": "/v1/archive/reports/refine-chunk",
  "reports.delete": "/v1/archive/reports/delete",
  "reports.lintAction": "/v1/archive/reports/lint-action",
  "reports.citations": "/v1/archive/reports/citations",
  "reports.reconcileCitations": "/v1/archive/reports/reconcile-citations",
  "reports.facts": "/v1/archive/reports/facts",
  "reports.updateFact": "/v1/archive/reports/update-fact",
  "rules.list": "/v1/archive/rules/list",
  "rules.detail": "/v1/archive/rules/detail",
  "rules.review": "/v1/archive/rules/review",
  "rules.update": "/v1/archive/rules/update",
  "rules.extract": "/v1/archive/rules/extract",
  "reference.search": "/v1/archive/reference/search",
  "benchmarks.list": "/v1/archive/benchmarks/list",
  "preview": "/v1/archive/preview",
  "jobs.status": "/v1/archive/jobs/status",

  // R1: Model registry & connectivity testing (Admin only)
  "models.list": "/v1/models/list",
  "models.save": "/v1/models/save",
  "models.toggle": "/v1/models/toggle",
  "models.setDefault": "/v1/models/set-default",
  "models.test": "/v1/models/test",
  "models.delete": "/v1/models/delete",
  "models.usage": "/v1/models/usage",

  // R2: Extractor configuration, YAML validation, trial run, publish & rollback (Admin only)
  "extractors.list": "/v1/extractors/list",
  "extractors.get": "/v1/extractors/get",
  "extractors.create": "/v1/extractors/create",
  "extractors.saveDraft": "/v1/extractors/save-draft",
  "extractors.discardDraft": "/v1/extractors/discard-draft",
  "extractors.testRun": "/v1/extractors/test-run",
  "extractors.probe": "/v1/extractors/probe",
  "extractors.publish": "/v1/extractors/publish",
  "extractors.rollback": "/v1/extractors/rollback",
  "extractors.reextract": "/v1/extractors/reextract",
  "extractors.exportYaml": "/v1/extractors/export-yaml",
  "extractors.importYaml": "/v1/extractors/import-yaml",
  "extractors.toggleStatus": "/v1/extractors/toggle-status",
  "extractors.reassignDoc": "/v1/extractors/reassign-doc",

  // R3: Auto AI refinement queue control (Document-level RBAC)
  "aiQueue.confirm": "/v1/archive/ai-queue/confirm",
  "aiQueue.retry": "/v1/archive/ai-queue/retry",
  "aiQueue.skip": "/v1/archive/ai-queue/skip",

  // P1/P2: Global Variable Dictionary (Admin only)
  "variables.list": "/v1/variables/list",
  "variables.save": "/v1/variables/save",
  "variables.delete": "/v1/variables/delete",
  "variables.batchDelete": "/v1/variables/batch-delete",
  "variables.merge": "/v1/variables/merge",

  // P1/P2: Downstream Knowledge Unit Query & Review APIs
  "knowledge.quotaLookup": "/v1/knowledge/quota/lookup",
  "knowledge.constraints": "/v1/knowledge/constraints",
  "knowledge.formulasGraph": "/v1/knowledge/formulas/graph",
  "knowledge.factsBenchmark": "/v1/knowledge/facts/benchmark",
  "knowledge.sectionsPattern": "/v1/knowledge/sections/pattern",
  "knowledge.citationsRecommend": "/v1/knowledge/citations/recommend",
  "knowledge.unitsList": "/v1/knowledge/units/list",
  "knowledge.unitsGet": "/v1/knowledge/units/get",
  "knowledge.unitsReview": "/v1/knowledge/units/review",
  "knowledge.unitsBatchReview": "/v1/knowledge/units/batch-review",
  "knowledge.unitsUpdate": "/v1/knowledge/units/update",
  // P0: Dual-layer standard FTS5 retrieval & official mandatory overlay
  "knowledge.stdQuery": "/v1/knowledge/std-query",
  "knowledge.clauseBundle": "/v1/knowledge/clause-bundle",
  "knowledge.hotClauses": "/v1/knowledge/hot-clauses",
  "knowledge.mandatoryList": "/v1/knowledge/mandatory-official/list",
  "knowledge.mandatorySave": "/v1/knowledge/mandatory-official/save",
  "knowledge.mandatoryDelete": "/v1/knowledge/mandatory-official/delete",
  "knowledge.ftsRebuild": "/v1/knowledge/fts/rebuild",
  "knowledge.importJsonlPack": "/v1/knowledge/import-jsonl-pack",

  // P1: Module 2 Deduction Workbench & Ledger Freeze
  "projects.list": "/v1/projects/list",
  "projects.create": "/v1/projects/create",
  "projects.get": "/v1/projects/get",
  "projects.update": "/v1/projects/update",
  "projects.delete": "/v1/projects/delete",
  "projects.factsList": "/v1/projects/facts/list",
  "projects.factsMatrix": "/v1/projects/facts/matrix",
  "projects.factsUpsert": "/v1/projects/facts/upsert",
  "projects.factsBatchConfirm": "/v1/projects/facts/batch-confirm",
  "projects.factsToggleLock": "/v1/projects/facts/toggle-lock",
  "projects.factsFreezeAll": "/v1/projects/facts/freeze-all",
  "projects.factsIntakeFile": "/v1/projects/facts/intake-file",
  "projects.basisRecommend": "/v1/projects/basis/recommend",
  "projects.basisConfirm": "/v1/projects/basis/confirm",
  "projects.deduceRun": "/v1/projects/deduce/run",
  "projects.deduceSensitivity": "/v1/projects/deduce/sensitivity",
  "projects.deduceTrace": "/v1/projects/deduce/trace",
  "projects.checksList": "/v1/projects/checks/list",
  "projects.checksResolve": "/v1/projects/checks/resolve",
  "projects.decisionsList": "/v1/projects/decisions/list",
  "projects.decisionsReplay": "/v1/projects/decisions/replay",
  "projects.decisionsExportJsonl": "/v1/projects/decisions/export-jsonl",
  "projects.dataRequestGet": "/v1/projects/data-request/get",
  "projects.ledgersPublish": "/v1/projects/ledgers/publish",
  "projects.ledgersList": "/v1/projects/ledgers/list",
  "projects.ledgersGet": "/v1/projects/ledgers/get",
  "projects.ledgersDiff": "/v1/projects/ledgers/diff",

  // P2: Module 3 Writing Harness, Verification, Change Loop & OOXML Delivery
  "writing.sectionsList": "/v1/writing/sections/list",
  "writing.initSkeleton": "/v1/writing/sections/init-skeleton",
  "writing.generate": "/v1/writing/sections/generate",
  "writing.saveBlock": "/v1/writing/sections/save-block",
  "writing.toggleLock": "/v1/writing/sections/toggle-lock",
  "writing.wavesRun": "/v1/writing/waves/run",
  "writing.jobStatus": "/v1/writing/jobs/status",
  "writing.verifyRun": "/v1/writing/verify/run",
  "writing.blindRederive": "/v1/writing/audit/blind-rederive",
  "writing.metamorphic": "/v1/writing/audit/metamorphic",
  "writing.reviewCases": "/v1/writing/audit/review-cases",
  "writing.changeLoop": "/v1/writing/change-loop/run",
  "writing.patchesList": "/v1/writing/patches/list",
  "writing.patchResolve": "/v1/writing/patches/resolve",
  "writing.xrefGet": "/v1/writing/xref/get",
  "writing.briefGet": "/v1/writing/brief/get",
  "writing.exportDocx": "/v1/writing/export/docx",
  "writing.exportsList": "/v1/writing/exports/list",
  "writing.exportsGet": "/v1/writing/exports/get",
  "writing.importDocxComments": "/v1/writing/import/docx-comments"
}

const STANDARD_EXEMPT_KEYWORDS = [
  "大纲",
  "编写",
  "通用文本",
  "指南",
  "收费",
  "管理条例",
  "办法",
  "说明",
  "台账",
  "依据"
]

function isReportUploadedAsStandard(fileName) {
  const s = String(fileName || "")
  if (!s.toLowerCase().endsWith(".docx")) return false
  if (STANDARD_EXEMPT_KEYWORDS.some((kw) => s.includes(kw))) return false
  return s.includes("可行性研究报告") || s.includes("可研")
}

function sanitizeSafeRelPath(rawRel) {
  if (!rawRel) return null
  const decoded = decodeURIComponent(rawRel).trim()
  if (!decoded) return null
  if (
    decoded.includes("\\") ||
    decoded.includes("\0") ||
    decoded.startsWith("/") ||
    /^[a-zA-Z]:/.test(decoded)
  ) {
    throw new Error("非法相对路径（禁止绝对路径、驱动器前缀或反斜杠）")
  }
  const trimmed = decoded.replace(/^\/+|\/+$/g, "")
  if (!trimmed) return null
  const parts = trimmed.split("/")
  const cleanParts = []
  for (const part of parts) {
    if (!part || part === "." || part === ".." || part.includes(":")) {
      throw new Error("非法相对路径（禁止路径穿越或空段）")
    }
    const clean = part.replace(/[\\:*?"<>|]/g, "_").trim()
    if (!clean || clean === "." || clean === "..") {
      throw new Error("非法相对路径片段")
    }
    cleanParts.push(clean)
  }
  return cleanParts
}

async function callEngineRaw(baseUrl, path, payload = {}, signal) {
  const res = await fetch(`${baseUrl}${path}`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(payload ?? {}),
    signal
  })
  const data = await res.json().catch(() => ({}))
  return { ok: res.ok, status: res.status, data }
}

async function callEngine(baseUrl, path, payload = {}, signal) {
  const { ok, status, data } = await callEngineRaw(baseUrl, path, payload, signal)
  if (!ok) {
    const err = new Error(data.detail || data.error || `Engine HTTP ${status}`)
    err.statusCode = status
    err.data = data
    throw err
  }
  return data
}

const METHOD_PERM_MAP = {
  "standards.list": "standards.view",
  "standards.detail": "standards.view",
  "standards.searchParams": "standards.view",
  "standards.importXlsx": "standards.upload",
  "standards.reconcile": "standards.upload",
  "standards.ingestFiles": "standards.upload",
  "standards.update": "standards.upload",
  "standards.move": "standards.upload",
  "standards.upsertParam": "standards.upload",
  "standards.deleteParam": "standards.upload",
  "standards.refine": "standards.upload",
  "standards.confirmParam": "standards.confirm",
  "standards.confirmParamsBatch": "standards.confirm",
  "standards.updateStatus": "standards.confirm",
  "standards.delete": "standards.delete",
  "rules.list": "rules.view",
  "rules.detail": "rules.view",
  "rules.update": "rules.edit",
  "rules.extract": "rules.edit",
  "rules.review": "rules.review",
  "knowledge.quotaLookup": "standards.view",
  "knowledge.constraints": "standards.view",
  "knowledge.formulasGraph": "standards.view",
  "knowledge.factsBenchmark": "standards.view",
  "knowledge.sectionsPattern": "standards.view",
  "knowledge.citationsRecommend": "standards.view",
  "knowledge.unitsList": "standards.view",
  "knowledge.unitsGet": "standards.view",
  "knowledge.unitsReview": "standards.confirm",
  "knowledge.unitsBatchReview": "standards.confirm",
  "knowledge.unitsUpdate": "standards.confirm"
}

const REPORT_ACTION_BY_METHOD = {
  "reports.update": "upload",
  "reports.reingest": "upload",
  "reports.updateChunk": "upload",
  "reports.updateBlock": "upload",
  "reports.refineChunk": "upload",
  "reports.lintAction": "upload",
  "reports.reconcileCitations": "upload",
  "reports.updateFact": "upload",
  "reports.confirm": "confirm",
  "reports.confirmChunk": "confirm",
  "reports.confirmChunksBatch": "confirm",
  "reports.confirmBlock": "confirm",
  "reports.delete": "delete"
}

function isAdminOnlyMethod(method) {
  return (
    method.startsWith("models.") ||
    method.startsWith("extractors.") ||
    method.startsWith("variables.") ||
    method === "knowledge.mandatorySave" ||
    method === "knowledge.mandatoryDelete" ||
    method === "knowledge.ftsRebuild" ||
    method === "knowledge.importJsonlPack"
  )
}

async function checkRpcAuthorization(auth, user, method, payload, engineUrl, signal) {
  if (isAdminOnlyMethod(method)) {
    if (!user || user.isAdmin !== true) {
      return "仅管理员可执行此操作"
    }
    return null
  }

  if (!auth || !user) return null
  if (user.isAdmin) return null

  if (method.startsWith("aiQueue.")) {
    const kind = String(payload?.doc_kind || payload?.kind || "report")
    if (kind === "standard") {
      return auth.hasPermission(user, "standards.upload")
        ? null
        : "当前账号无标准规范操作权限"
    }
    const ids = []
    if (Array.isArray(payload?.doc_ids)) {
      for (const x of payload.doc_ids) {
        if (x && !ids.includes(String(x))) ids.push(String(x))
      }
    }
    const singleId = payload?.doc_id || payload?.report_id || payload?.id
    if (singleId && !ids.includes(String(singleId))) {
      ids.push(String(singleId))
    }
    const jobId = String(payload?.job_id || "").trim()
    if (jobId) {
      try {
        const jobRes = await callEngine(engineUrl, "/v1/archive/jobs/status", {
          job_id: jobId,
          _actor: auth.getActorContext(user)
        }, signal)
        if (Array.isArray(jobRes?.awaiting_doc_ids)) {
          for (const x of jobRes.awaiting_doc_ids) {
            if (x && !ids.includes(String(x))) ids.push(String(x))
          }
        }
        if (Array.isArray(jobRes?.files)) {
          for (const f of jobRes.files) {
            const rid = f?.report_id
            if (rid && !ids.includes(String(rid))) ids.push(String(rid))
          }
        }
      } catch (_e) {
        return "无权限访问该批量任务或任务不存在"
      }
    }
    if (ids.length === 0) {
      return "缺少目标报告 ID 或无该空间操作权限"
    }
    for (const rid of ids) {
      try {
        const rep = await callEngine(engineUrl, "/v1/archive/reports/detail", {
          id: rid,
          _actor: auth.getActorContext(user)
        }, signal)
        if (!auth.canAccessSpace(user, rep.space_type, rep.space_id, rep.owner_user, "upload")) {
          return "当前账号无权对该空间报告执行 AI 队列操作"
        }
      } catch (e) {
        if (e && e.statusCode === 404) return "目标历史报告不存在"
        return "无权限访问该空间的历史报告"
      }
    }
    return null
  }

  const simplePerm = METHOD_PERM_MAP[method]
  if (simplePerm) {
    if (!auth.hasPermission(user, simplePerm)) {
      return "当前账号无此操作权限，请联系管理员分配"
    }
    return null
  }
  if (method.startsWith("projects.")) {
    if (!auth.hasPermission(user, "module.deduct")) {
      return "当前账号无立项推演（module.deduct）权限"
    }
    return null
  }
  if (method.startsWith("writing.")) {
    if (!auth.hasPermission(user, "module.write")) {
      return "当前账号无报告写作（module.write）权限"
    }
    return null
  }

  if (method === "folders.list" || method === "folders.create" || method === "folders.delete") {
    const kind = String(payload?.kind || "standard")
    if (kind === "standard") {
      const p = method === "folders.list" ? "standards.view" : method === "folders.create" ? "standards.upload" : "standards.delete"
      return auth.hasPermission(user, p) ? null : "当前账号无标准目录操作权限"
    }
    const st = String(payload?.space_type || "personal")
    const sid = String(payload?.space_id || "")
    const action = method === "folders.list" ? "view" : method === "folders.create" ? "upload" : "delete"
    return auth.canAccessSpace(user, st, sid, user.username, action)
      ? null
      : "当前账号无该报告空间目录操作权限"
  }

  if (method === "reports.ingest" || method === "reports.ingestFiles") {
    const st = String(payload?.space_type || "personal")
    const sid = String(payload?.space_id || "")
    return auth.canAccessSpace(user, st, sid, user.username, "upload")
      ? null
      : "当前账号无权向该空间上传历史报告"
  }

  if (method === "reports.list") {
    const st = String(payload?.space_type || "")
    const sid = String(payload?.space_id || "")
    if (st && st !== "all") {
      return auth.canAccessSpace(user, st, sid, user.username, "view")
        ? null
        : "当前账号无权查看该空间的历史报告"
    }
    return null
  }

  if (method === "reports.move") {
    const targetSt = String(payload?.space_type || "personal")
    const targetSid = String(payload?.space_id || "")
    if (!auth.canAccessSpace(user, targetSt, targetSid, user.username, "upload")) {
      return "当前账号无权将报告移动到目标空间"
    }
    return null
  }

  const repAction = REPORT_ACTION_BY_METHOD[method]
  if (repAction) {
    const rid = payload?.report_id || (method.startsWith("reports.") && !method.includes("Chunk") && !method.includes("Block") && !method.includes("Fact") ? payload?.id : "")
    if (rid) {
      try {
        const rep = await callEngine(engineUrl, "/v1/archive/reports/detail", {
          id: rid,
          _actor: auth.getActorContext(user)
        }, signal)
        if (!auth.canAccessSpace(user, rep.space_type, rep.space_id, rep.owner_user, repAction)) {
          return "当前账号无权对该空间报告执行此操作"
        }
      } catch (e) {
        if (e && e.statusCode === 403) return "无权限访问该空间的历史报告"
      }
    }
  }

  return null
}

function jsonResponse(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: {
      "content-type": "application/json; charset=utf-8",
      "cache-control": "no-store"
    }
  })
}

function getMimeType(filePath) {
  const ext = extname(filePath).toLowerCase()
  switch (ext) {
    case ".pdf":
      return "application/pdf"
    case ".docx":
      return "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    case ".doc":
      return "application/msword"
    case ".xlsx":
      return "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    case ".ofd":
      return "application/ofd"
    case ".txt":
      return "text/plain; charset=utf-8"
    default:
      return "application/octet-stream"
  }
}

function parseByteRange(rangeHeader, totalSize) {
  if (!rangeHeader) return { mode: "full" }
  const trimmed = String(rangeHeader).trim()
  const match = /^bytes=(\d*)-(\d*)$/i.exec(trimmed)
  if (!match) return { mode: "unsatisfiable" }
  const [, startStr, endStr] = match
  if (startStr === "" && endStr === "") return { mode: "unsatisfiable" }
  if (totalSize <= 0) return { mode: "unsatisfiable" }

  let start
  let end
  if (startStr === "") {
    const suffix = Number(endStr)
    if (!Number.isSafeInteger(suffix) || suffix <= 0) return { mode: "unsatisfiable" }
    start = Math.max(0, totalSize - suffix)
    end = totalSize - 1
  } else if (endStr === "") {
    start = Number(startStr)
    end = totalSize - 1
  } else {
    start = Number(startStr)
    end = Math.min(Number(endStr), totalSize - 1)
  }

  if (
    !Number.isSafeInteger(start) ||
    !Number.isSafeInteger(end) ||
    start < 0 ||
    start >= totalSize ||
    start > end
  ) {
    return { mode: "unsatisfiable" }
  }
  return { mode: "partial", start, end }
}

const ADMIN_HTTP_ROUTES = [
  // Model Configs (Admin only)
  { path: "/api/feasi/models/list", methods: ["GET", "POST"], enginePath: "/v1/models/list" },
  { path: "/api/feasi/models/save", methods: ["POST"], enginePath: "/v1/models/save" },
  { path: "/api/feasi/models/toggle", methods: ["POST"], enginePath: "/v1/models/toggle" },
  { path: "/api/feasi/models/set-default", methods: ["POST"], enginePath: "/v1/models/set-default" },
  { path: "/api/feasi/models/test", methods: ["POST"], enginePath: "/v1/models/test" },
  { path: "/api/feasi/models/delete", methods: ["POST"], enginePath: "/v1/models/delete" },

  // Extractors (Admin only)
  { path: "/api/feasi/extractors/list", methods: ["GET", "POST"], enginePath: "/v1/extractors/list" },
  { path: "/api/feasi/extractors/get", methods: ["GET", "POST"], enginePath: "/v1/extractors/get" },
  { path: "/api/feasi/extractors/create", methods: ["POST"], enginePath: "/v1/extractors/create" },
  { path: "/api/feasi/extractors/save-draft", methods: ["POST"], enginePath: "/v1/extractors/save-draft" },
  { path: "/api/feasi/extractors/discard-draft", methods: ["POST"], enginePath: "/v1/extractors/discard-draft" },
  { path: "/api/feasi/extractors/test-run", methods: ["POST"], enginePath: "/v1/extractors/test-run" },
  { path: "/api/feasi/extractors/probe", methods: ["POST"], enginePath: "/v1/extractors/probe" },
  { path: "/api/feasi/extractors/publish", methods: ["POST"], enginePath: "/v1/extractors/publish" },
  { path: "/api/feasi/extractors/rollback", methods: ["POST"], enginePath: "/v1/extractors/rollback" },
  { path: "/api/feasi/extractors/reextract", methods: ["POST"], enginePath: "/v1/extractors/reextract" },
  { path: "/api/feasi/extractors/export-yaml", methods: ["POST"], enginePath: "/v1/extractors/export-yaml" },
  { path: "/api/feasi/extractors/import-yaml", methods: ["POST"], enginePath: "/v1/extractors/import-yaml" },
  { path: "/api/feasi/extractors/toggle-status", methods: ["POST"], enginePath: "/v1/extractors/toggle-status" },
  { path: "/api/feasi/extractors/reassign-doc", methods: ["POST"], enginePath: "/v1/extractors/reassign-doc" },

  // Global Variable Dictionary (Admin only)
  { path: "/api/feasi/variables/list", methods: ["GET", "POST"], enginePath: "/v1/variables/list" },
  { path: "/api/feasi/variables/save", methods: ["POST"], enginePath: "/v1/variables/save" },
  { path: "/api/feasi/variables/delete", methods: ["POST"], enginePath: "/v1/variables/delete" },
  { path: "/api/feasi/variables/batch-delete", methods: ["POST"], enginePath: "/v1/variables/batch-delete" },
  { path: "/api/feasi/variables/merge", methods: ["POST"], enginePath: "/v1/variables/merge" },
  // Official Mandatory Clauses & FTS5 Rebuild & LLM Usage (Admin only)
  { path: "/api/feasi/mandatory/list", methods: ["GET", "POST"], enginePath: "/v1/knowledge/mandatory-official/list" },
  { path: "/api/feasi/mandatory/save", methods: ["POST"], enginePath: "/v1/knowledge/mandatory-official/save" },
  { path: "/api/feasi/mandatory/delete", methods: ["POST"], enginePath: "/v1/knowledge/mandatory-official/delete" },
  { path: "/api/feasi/fts/rebuild", methods: ["POST"], enginePath: "/v1/knowledge/fts/rebuild" },
  { path: "/api/feasi/models/usage", methods: ["GET", "POST"], enginePath: "/v1/models/usage" }
]

const AI_QUEUE_HTTP_ROUTES = [
  { path: "/api/feasi/ai-queue/confirm", rpcMethod: "aiQueue.confirm", enginePath: "/v1/archive/ai-queue/confirm" },
  { path: "/api/feasi/ai-queue/retry", rpcMethod: "aiQueue.retry", enginePath: "/v1/archive/ai-queue/retry" },
  { path: "/api/feasi/ai-queue/skip", rpcMethod: "aiQueue.skip", enginePath: "/v1/archive/ai-queue/skip" },
  { path: "/api/feasi/knowledge/quota/lookup", rpcMethod: "knowledge.quotaLookup", enginePath: "/v1/knowledge/quota/lookup" },
  { path: "/api/feasi/knowledge/constraints", rpcMethod: "knowledge.constraints", enginePath: "/v1/knowledge/constraints" },
  { path: "/api/feasi/knowledge/formulas/graph", rpcMethod: "knowledge.formulasGraph", enginePath: "/v1/knowledge/formulas/graph" },
  { path: "/api/feasi/knowledge/facts/benchmark", rpcMethod: "knowledge.factsBenchmark", enginePath: "/v1/knowledge/facts/benchmark" },
  { path: "/api/feasi/knowledge/sections/pattern", rpcMethod: "knowledge.sectionsPattern", enginePath: "/v1/knowledge/sections/pattern" },
  { path: "/api/feasi/knowledge/citations/recommend", rpcMethod: "knowledge.citationsRecommend", enginePath: "/v1/knowledge/citations/recommend" },
  { path: "/api/feasi/knowledge/units/list", rpcMethod: "knowledge.unitsList", enginePath: "/v1/knowledge/units/list" },
  { path: "/api/feasi/knowledge/units/get", rpcMethod: "knowledge.unitsGet", enginePath: "/v1/knowledge/units/get" },
  { path: "/api/feasi/knowledge/units/review", rpcMethod: "knowledge.unitsReview", enginePath: "/v1/knowledge/units/review" },
  { path: "/api/feasi/knowledge/units/batch-review", rpcMethod: "knowledge.unitsBatchReview", enginePath: "/v1/knowledge/units/batch-review" },
  { path: "/api/feasi/knowledge/units/update", rpcMethod: "knowledge.unitsUpdate", enginePath: "/v1/knowledge/units/update" }
]

export function apply(ctx, config = {}) {
  const engineUrl = config.engineUrl || "http://127.0.0.1:18760"
  const uploadsDir = config.uploadsDir || "/data/tianqi-1209-写作/workspace/uploads"
  const standardsDir = config.standardsDir || "/data/tianqi-1209-写作/workspace/standards"
  const workspaceRoot = resolve(config.workspaceRoot || process.env.FEASI_WORKSPACE_ROOT || dirname(uploadsDir))
  const resolvedUploadsDir = resolve(uploadsDir)
  const resolvedStandardsDir = resolve(standardsDir)
  mkdirSync(uploadsDir, { recursive: true })
  mkdirSync(standardsDir, { recursive: true })

  function isPathWithinWorkspace(targetPath) {
    const abs = resolve(targetPath)
    return (
      abs === workspaceRoot ||
      abs.startsWith(workspaceRoot + sep) ||
      abs.startsWith(resolvedUploadsDir + sep) ||
      abs.startsWith(resolvedStandardsDir + sep)
    )
  }

  // 1. Fast channel RPC + Streaming Upload + Exact HTTP Routes + Range File Stream
  ctx.inject(["connection", "webServer"], (scope) => {
    const isSecure = () => scope.webServer?.protocol === "https:"

    scope.connection.rpc.handle(CHANNEL, async (method, payload, signal, peer) => {
      if (peer.principal.kind !== "owner") {
        return { ok: false, error: { code: "feasi/forbidden", message: "无访问权限", details: {} } }
      }
      const target = ROUTE_MAP[method]
      if (!target) {
        return { ok: false, error: { code: "feasi/unknown-method", message: `未知方法: ${method}`, details: {} } }
      }

      const auth = globalThis.__DSH_FEASI_AUTH__
      const user = auth ? auth.getUserByPeer(peer) : null
      if (auth && !user) {
        return { ok: false, error: { code: "feasi/unauthorized", message: "登录状态已失效，请重新登录", details: {} } }
      }

      const cleanPayload = payload && typeof payload === "object" ? { ...payload } : {}
      delete cleanPayload._actor

      const deniedMsg = await checkRpcAuthorization(auth, user, method, cleanPayload, engineUrl, signal)
      if (deniedMsg) {
        return { ok: false, error: { code: "feasi/forbidden", message: deniedMsg, details: {} } }
      }

      if (auth && user) {
        cleanPayload._actor = auth.getActorContext(user)
      }

      try {
        const value = await callEngine(engineUrl, target, cleanPayload, signal)
        return { ok: true, value }
      } catch (err) {
        if (signal?.aborted) throw err
        const code =
          err?.statusCode === 403
            ? "feasi/forbidden"
            : err?.statusCode === 409
              ? "feasi/conflict"
              : err?.statusCode === 429
                ? "feasi/budget-exceeded"
                : "feasi/engine-error"
        return {
          ok: false,
          error: {
            code,
            message: err instanceof Error ? err.message : String(err),
            details: err?.data && typeof err.data === "object" ? err.data : {}
          }
        }
      }
    })

    // Exact HTTP routes for Admin Models & Extractors (401 unauth, 403 non-admin)
    for (const route of ADMIN_HTTP_ROUTES) {
      scope.connection.fetch.register({
        path: route.path,
        methods: route.methods,
        requestBody: "buffered",
        async fetch(request) {
          try {
            const auth = globalThis.__DSH_FEASI_AUTH__
            const user = auth ? auth.authenticateRequest(request, isSecure()) : null
            if (auth && !user) {
              return jsonResponse({ ok: false, error: "未登录或会话已过期" }, 401)
            }
            if (!user || user.isAdmin !== true) {
              return jsonResponse({ ok: false, error: "仅管理员可执行此操作" }, 403)
            }

            let body = {}
            if (request.method === "GET") {
              const sp = new URL(request.url).searchParams
              for (const [k, v] of sp.entries()) {
                if (v === "true") body[k] = true
                else if (v === "false") body[k] = false
                else body[k] = v
              }
            } else {
              body = await request.json().catch(() => ({}))
            }
            const cleanPayload = body && typeof body === "object" && !Array.isArray(body) ? { ...body } : {}
            delete cleanPayload._actor
            cleanPayload._actor = auth ? auth.getActorContext(user) : { username: user.username, is_admin: true }

            const { ok, status, data } = await callEngineRaw(engineUrl, route.enginePath, cleanPayload, request.signal)
            if (!ok) {
              return jsonResponse(
                { ok: false, error: data?.error || data?.detail || `Engine HTTP ${status}`, ...(data && typeof data === "object" ? data : {}) },
                status
              )
            }
            return jsonResponse({ ok: true, ...(data && typeof data === "object" ? data : { value: data }) }, 200)
          } catch (err) {
            return jsonResponse({ ok: false, error: err instanceof Error ? err.message : String(err) }, 500)
          }
        }
      })
    }

    // Exact HTTP routes for AI Queue (Document-level RBAC)
    for (const route of AI_QUEUE_HTTP_ROUTES) {
      scope.connection.fetch.register({
        path: route.path,
        methods: ["POST"],
        requestBody: "buffered",
        async fetch(request) {
          try {
            const auth = globalThis.__DSH_FEASI_AUTH__
            const user = auth ? auth.authenticateRequest(request, isSecure()) : null
            if (auth && !user) {
              return jsonResponse({ ok: false, error: "未登录或会话已过期" }, 401)
            }
            const body = await request.json().catch(() => ({}))
            const cleanPayload = body && typeof body === "object" && !Array.isArray(body) ? { ...body } : {}
            delete cleanPayload._actor

            const deniedMsg = await checkRpcAuthorization(auth, user, route.rpcMethod, cleanPayload, engineUrl, request.signal)
            if (deniedMsg) {
              return jsonResponse({ ok: false, error: deniedMsg }, 403)
            }

            if (auth && user) {
              cleanPayload._actor = auth.getActorContext(user)
            }

            const { ok, status, data } = await callEngineRaw(engineUrl, route.enginePath, cleanPayload, request.signal)
            if (!ok) {
              return jsonResponse(
                { ok: false, error: data?.error || data?.detail || `Engine HTTP ${status}`, ...(data && typeof data === "object" ? data : {}) },
                status
              )
            }
            return jsonResponse({ ok: true, ...(data && typeof data === "object" ? data : { value: data }) }, 200)
          } catch (err) {
            return jsonResponse({ ok: false, error: err instanceof Error ? err.message : String(err) }, 500)
          }
        }
      })
    }

    // Original PDF / Docx->PDF preview / Download streaming with RBAC + RFC 9110 Range & HEAD
    scope.connection.fetch.register({
      path: "/api/feasi/file",
      methods: ["GET", "HEAD"],
      requestBody: "streaming",
      async fetch(request) {
        try {
          const auth = globalThis.__DSH_FEASI_AUTH__
          const user = auth ? auth.authenticateRequest(request, isSecure()) : null
          if (auth && !user) {
            return jsonResponse({ ok: false, error: "未登录或会话已过期" }, 401)
          }

          const url = new URL(request.url)
          const kind = url.searchParams.get("kind") || ""
          const id = url.searchParams.get("id") || ""
          const isDownload = url.searchParams.get("download") === "1"

          if ((kind !== "standard" && kind !== "report" && kind !== "export") || !id) {
            return jsonResponse({ ok: false, error: "缺少有效参数 kind 或 id" }, 400)
          }

          const actorPayload = auth && user ? { _actor: auth.getActorContext(user) } : {}
          let filePath = ""
          let docTitle = ""

          if (kind === "export") {
            if (auth && user && !user.isAdmin && !auth.hasPermission(user, "module.write")) {
              return jsonResponse({ ok: false, error: "当前账号无报告写作导出下载权限" }, 403)
            }
            const { ok, status, data } = await callEngineRaw(engineUrl, "/v1/writing/exports/get", {
              export_id: id,
              ...actorPayload
            }, request.signal)
            if (!ok || !data?.export) {
              return jsonResponse({ ok: false, error: data?.detail || data?.error || "导出文件不存在" }, status === 403 ? 403 : 404)
            }
            const fmt = url.searchParams.get("format") || ""
            filePath = String(fmt === "pdf" && data.export.pdf_preview_path ? data.export.pdf_preview_path : data.export.file_path || "")
            docTitle = basename(filePath)
            if (!filePath) {
              return jsonResponse({ ok: false, error: "导出文件路径为空" }, 404)
            }
          } else if (kind === "standard") {
            if (auth && user && !user.isAdmin && !auth.hasPermission(user, "standards.view")) {
              return jsonResponse({ ok: false, error: "当前账号无标准规范查看权限" }, 403)
            }
            const { ok, status, data } = await callEngineRaw(engineUrl, "/v1/archive/standards/detail", {
              id,
              ...actorPayload
            }, request.signal)
            if (!ok) {
              return jsonResponse({ ok: false, error: data?.detail || data?.error || "标准记录不存在" }, status === 403 ? 403 : 404)
            }
            filePath = String(data?.file_path || "")
            docTitle = String(data?.name || "")
            if (!data?.file_linked || !filePath) {
              return jsonResponse({ ok: false, error: "当前标准尚未关联实体原件" }, 404)
            }
          } else {
            const { ok, status, data } = await callEngineRaw(engineUrl, "/v1/archive/reports/detail", {
              id,
              ...actorPayload
            }, request.signal)
            if (!ok) {
              return jsonResponse({ ok: false, error: data?.detail || data?.error || "报告记录不存在" }, status === 403 ? 403 : 404)
            }
            if (auth && user && !user.isAdmin && !auth.canAccessSpace(user, data.space_type, data.space_id, data.owner_user, "view")) {
              return jsonResponse({ ok: false, error: "当前账号无权查看该空间的历史报告原件" }, 403)
            }
            filePath = String(data?.file_path || "")
            docTitle = String(data?.name || "")
            if (!filePath) {
              return jsonResponse({ ok: false, error: "当前报告尚未关联实体原件" }, 404)
            }
          }

          const resolvedOrig = resolve(filePath)
          if (!isPathWithinWorkspace(resolvedOrig)) {
            return jsonResponse({ ok: false, error: "非法文件路径" }, 403)
          }
          if (!existsSync(resolvedOrig)) {
            return jsonResponse({ ok: false, error: "原件文件不存在" }, 404)
          }

          let servePath = resolvedOrig
          const origExt = extname(resolvedOrig).toLowerCase()
          let displayFileName = basename(resolvedOrig)

          if (!isDownload) {
            if (kind === "report" && (origExt === ".doc" || origExt === ".docx")) {
              const prevRes = await callEngineRaw(engineUrl, "/v1/archive/preview-pdf", {
                kind: "report",
                id,
                report_id: id,
                file_path: resolvedOrig,
                ...actorPayload
              }, request.signal)
              if (!prevRes.ok || !prevRes.data?.pdf_path) {
                return jsonResponse({
                  ok: false,
                  fallback: prevRes.data?.fallback || "text",
                  error: prevRes.data?.error || prevRes.data?.detail || "Word 转换 PDF 失败，已降级为文本预览"
                }, prevRes.status === 403 ? 403 : 422)
              }
              const resolvedPdf = resolve(String(prevRes.data.pdf_path))
              if (!isPathWithinWorkspace(resolvedPdf) || !existsSync(resolvedPdf)) {
                return jsonResponse({ ok: false, fallback: "text", error: "转换后的 PDF 缓存不可用" }, 422)
              }
              servePath = resolvedPdf
              const cleanTitle = (docTitle || displayFileName.replace(/\.(docx?|DOCX?)$/, "")).replace(/[/\\:*?"<>|]/g, "_")
              displayFileName = `${cleanTitle}.pdf`
            } else if (origExt === ".ofd" || (origExt !== ".pdf" && kind === "standard")) {
              return jsonResponse({
                ok: false,
                fallback: "text",
                error: `${origExt ? origExt.toUpperCase() : "当前"} 格式暂不支持原生 PDF 预览，已降级为文本预览`
              }, 422)
            }
          }

          const st = statSync(servePath)
          const totalSize = st.size
          const mime = getMimeType(servePath)
          const dispMode = isDownload ? "attachment" : "inline"
          const baseHeaders = {
            "accept-ranges": "bytes",
            "x-content-type-options": "nosniff",
            "cache-control": "private, max-age=300",
            "content-type": mime,
            "content-disposition": `${dispMode}; filename*=UTF-8''${encodeURIComponent(displayFileName)}`
          }

          const rangeHeader = request.headers.get("range")
          const parsedRange = parseByteRange(rangeHeader, totalSize)

          if (parsedRange.mode === "unsatisfiable") {
            return new Response(null, {
              status: 416,
              headers: {
                ...baseHeaders,
                "content-range": `bytes */${totalSize}`
              }
            })
          }

          if (parsedRange.mode === "partial") {
            const { start, end } = parsedRange
            const chunkLen = end - start + 1
            const headers = {
              ...baseHeaders,
              "content-range": `bytes ${start}-${end}/${totalSize}`,
              "content-length": String(chunkLen)
            }
            if (request.method === "HEAD") {
              return new Response(null, { status: 206, headers })
            }
            return new Response(Readable.toWeb(createReadStream(servePath, { start, end })), {
              status: 206,
              headers
            })
          }

          const headers = {
            ...baseHeaders,
            "content-length": String(totalSize)
          }
          if (request.method === "HEAD") {
            return new Response(null, { status: 200, headers })
          }
          return new Response(Readable.toWeb(createReadStream(servePath)), {
            status: 200,
            headers
          })
        } catch (err) {
          return jsonResponse({ ok: false, error: err instanceof Error ? err.message : String(err) }, 500)
        }
      }
    })

    // Streaming file upload for 100MB+ docx / pdf / xlsx (supports batch defer=1, folder_path, space_type, space_id)
    scope.connection.fetch.register({
      path: "/api/feasi/upload",
      methods: ["POST"],
      requestBody: "streaming",
      async fetch(request) {
        try {
          const auth = globalThis.__DSH_FEASI_AUTH__
          const user = auth ? auth.authenticateRequest(request, isSecure()) : null
          if (auth && !user) {
            return new Response(JSON.stringify({ ok: false, error: "未登录或会话已过期" }), {
              status: 401, headers: { "content-type": "application/json" }
            })
          }

          const url = new URL(request.url)
          const kind = url.searchParams.get("kind") || "report"
          const defer = url.searchParams.get("defer") === "1"
          const spaceType = url.searchParams.get("space_type") || "personal"
          const spaceId = url.searchParams.get("space_id") || ""
          const folderPath = url.searchParams.get("folder_path") || ""

          if (auth && user) {
            if (kind === "standard") {
              if (!auth.hasPermission(user, "standards.upload")) {
                if (request.body) request.body.cancel().catch(() => {})
                return new Response(JSON.stringify({ ok: false, error: "当前账号无标准规范上传权限" }), {
                  status: 403, headers: { "content-type": "application/json" }
                })
              }
            } else if (kind === "project_intake") {
              if (!user.isAdmin && !auth.hasPermission(user, "module.deduct")) {
                if (request.body) request.body.cancel().catch(() => {})
                return new Response(JSON.stringify({ ok: false, error: "当前账号无立项推演资料上传权限" }), {
                  status: 403, headers: { "content-type": "application/json" }
                })
              }
            } else if (kind === "docx_comments") {
              if (!user.isAdmin && !auth.hasPermission(user, "module.write")) {
                if (request.body) request.body.cancel().catch(() => {})
                return new Response(JSON.stringify({ ok: false, error: "当前账号无报告写作批注回读权限" }), {
                  status: 403, headers: { "content-type": "application/json" }
                })
              }
            } else {
              if (!auth.canAccessSpace(user, spaceType, spaceId, user.username, "upload")) {
                if (request.body) request.body.cancel().catch(() => {})
                return new Response(JSON.stringify({ ok: false, error: "当前账号无权向该空间上传历史报告" }), {
                  status: 403, headers: { "content-type": "application/json" }
                })
              }
            }
          }

          let rawName
          try {
            rawName = decodeURIComponent(request.headers.get("x-filename") || "upload.bin")
          } catch {
            return new Response(JSON.stringify({ ok: false, error: "文件名编码无效" }), {
              status: 400, headers: { "content-type": "application/json" }
            })
          }
          const safeName = basename(rawName).replace(/[\/\\:*?"<>|]/g, "_") || "upload.bin"

          if (kind === "standard" && isReportUploadedAsStandard(safeName)) {
            if (request.body) request.body.cancel().catch(() => {})
            return new Response(
              JSON.stringify({
                ok: false,
                error: "检测到可行性研究报告，标准规范入口禁止上传可研报告，请切换至「历史报告」上传"
              }),
              { status: 400, headers: { "content-type": "application/json" } }
            )
          }

          const relHeader = request.headers.get("x-relpath") || ""
          const baseDir = kind === "standard" ? standardsDir : uploadsDir
          const resolvedBase = resolve(baseDir)
          mkdirSync(resolvedBase, { recursive: true })

          let relParts = null
          if (relHeader) {
            try {
              relParts = sanitizeSafeRelPath(relHeader)
            } catch (pathErr) {
              return new Response(JSON.stringify({ ok: false, error: pathErr instanceof URIError ? "相对路径编码无效" : pathErr.message }), {
                status: 400, headers: { "content-type": "application/json" }
              })
            }
          }

          let destPath
          if (kind === "standard") {
            if (relParts && relParts.length > 0) {
              destPath = join(resolvedBase, ...relParts)
            } else if (folderPath) {
              const fpParts = sanitizeSafeRelPath(folderPath)
              destPath = fpParts ? join(resolvedBase, ...fpParts, safeName) : join(resolvedBase, safeName)
            } else {
              destPath = join(resolvedBase, safeName)
            }
          } else {
            if (relParts && relParts.length > 1) {
              const parentParts = relParts.slice(0, -1)
              const leaf = relParts[relParts.length - 1]
              destPath = join(resolvedBase, ...parentParts, `${Date.now()}-${leaf}`)
            } else {
              destPath = join(resolvedBase, `${Date.now()}-${safeName}`)
            }
          }

          const resolvedDest = resolve(destPath)
          if (!resolvedDest.startsWith(resolvedBase + sep)) {
            return new Response(JSON.stringify({ ok: false, error: "非法存储路径" }), {
              status: 400, headers: { "content-type": "application/json" }
            })
          }
          mkdirSync(dirname(resolvedDest), { recursive: true })

          if (!request.body) {
            return new Response(JSON.stringify({ ok: false, error: "空文件流" }), {
              status: 400, headers: { "content-type": "application/json" }
            })
          }
          const ws = createWriteStream(resolvedDest)
          await request.body.pipeTo(Writable.toWeb(ws))

          const result = {
            savedPath: resolvedDest,
            fileName: safeName,
            relPath: relParts ? relParts.join("/") : safeName,
            folderPath,
            spaceType,
            spaceId
          }
          if (!defer) {
            const actorPayload = auth && user ? { _actor: auth.getActorContext(user) } : {}
            const projectIdParam = url.searchParams.get("project_id") || ""
            if (kind === "project_intake" && projectIdParam) {
              result.intake = await callEngine(engineUrl, "/v1/projects/facts/intake-file", {
                project_id: projectIdParam,
                file_path: resolvedDest,
                ...actorPayload
              })
            } else if (kind === "docx_comments" && projectIdParam) {
              result.imported = await callEngine(engineUrl, "/v1/writing/import/docx-comments", {
                project_id: projectIdParam,
                file_path: resolvedDest,
                trigger_change_loop: true,
                ...actorPayload
              })
            } else if (kind === "report" && safeName.toLowerCase().endsWith(".docx")) {
              result.ingested = await callEngine(engineUrl, "/v1/archive/reports/ingest", {
                file_path: resolvedDest,
                space_type: spaceType,
                space_id: spaceId,
                folder_path: folderPath,
                ...actorPayload
              })
            } else if (kind === "standard") {
              result.reconciled = await callEngine(engineUrl, "/v1/archive/standards/reconcile", actorPayload)
            }
          }
          return new Response(JSON.stringify({ ok: true, ...result }), {
            status: 200, headers: { "content-type": "application/json" }
          })
        } catch (err) {
          return new Response(JSON.stringify({ ok: false, error: err instanceof Error ? err.message : String(err) }), {
            status: 500, headers: { "content-type": "application/json" }
          })
        }
      }
    })
    console.log("[feasi-archive] mounted RBAC RPC /feasi, exact HTTP APIs, streaming upload & Range /api/feasi/file")
  })

  // 2. Expose 3 read-only query tools back to DSH Agent chat sessions
  ctx.inject(["tools"], (toolCtx) => {
    try {
      toolCtx.tools.register({
        name: "feasi_search_standards",
        description: "查询已归档可研标准规范中已通过原文校验的结构化知识单元（含约束 constraint、定额表 quota_table、程序时限 process_rule、效力替代 supersession）及标准现行/废止状态。编写或推演校核前务必调用本工具。",
        parameters: {
          type: "object",
          properties: {
            q: { type: "string", description: "检索关键词（标准名称、文号、指标名称、条款关键词或变量名）" },
            specialty: { type: "string", description: "可选：按专业剪枝（建筑/总图/结构/给排水/暖通/电气/消防/节能绿建/人防/无障碍/经济造价/程序审批）" },
            variables: { type: "array", items: { type: "string" }, description: "可选：按全局变量 ID 过滤适用约束（如 ['green_rate', 'far']）" },
            unit_type: { type: "string", enum: ["all", "constraint", "quota_table", "process_rule", "supersession", "formula"], description: "可选知识单元类型过滤，默认 all" },
            status: { type: "string", enum: ["all", "active", "partial", "repealed"], description: "按标准效力状态过滤，默认 all" },
            context: { type: "object", additionalProperties: true, description: "可选项目适用条件（region/industry/stage/build_type/scale）" }
          },
          required: ["q"]
        },
        output: {
          schema: { type: "object", additionalProperties: true },
          render: (_args, val) => [{ type: "text", text: JSON.stringify(val, null, 2) }]
        },
        async execute(args, exec) {
          const [stdData, kuData, ftsData, consData] = await Promise.all([
            callEngine(engineUrl, "/v1/archive/standards/params/search", {
              q: args?.q || "",
              status: args?.status || "all",
              only_confirmed: false
            }, exec?.signal).catch(() => ({ total: 0, items: [] })),
            callEngine(engineUrl, "/v1/knowledge/units/list", {
              doc_kind: "standard",
              q: args?.q || "",
              unit_type: args?.unit_type && args.unit_type !== "all" ? args.unit_type : "",
              verify_status: "verified",
              limit: 30
            }, exec?.signal).catch(() => ({ total: 0, items: [] })),
            callEngine(engineUrl, "/v1/knowledge/std-query", {
              query: args?.q || "",
              specialty: args?.specialty || "",
              region: args?.context?.region || "",
              top_k: 5,
              include_repealed: args?.status === "all" || args?.status === "repealed"
            }, exec?.signal).catch(() => ({ total: 0, items: [] })),
            Array.isArray(args?.variables) && args.variables.length > 0
              ? callEngine(engineUrl, "/v1/knowledge/constraints", {
                  variables: args.variables,
                  context: args?.context || {}
                }, exec?.signal).catch(() => null)
              : Promise.resolve(null)
          ])
          return {
            total_standards: stdData.total || stdData.items?.length || 0,
            total_knowledge_units: kuData.total || 0,
            total_clauses: ftsData.total || 0,
            clauses: (ftsData.items || []).slice(0, 5),
            standards: (stdData.items || []).slice(0, 8).map((s) => ({
              id: s.id,
              name: s.name,
              code: s.code,
              status: s.status,
              issuer: s.issuer,
              publish_date: s.publish_date,
              effective_date: s.effective_date,
              supersedes: s.supersedes,
              superseded_by: s.superseded_by,
              recommended_wording: s.recommended_wording,
              region: s.region,
              industry: s.industry
            })),
            knowledge_units: (kuData.items || []).slice(0, 20).map((u) => ({
              id: u.id,
              doc_id: u.doc_id,
              unit_type: u.unit_type,
              title: u.title,
              variables: u.variables || [],
              condition: u.condition || {},
              payload: u.payload || {},
              evidence: (u.evidence || []).slice(0, 2),
              verify_status: u.verify_status
            })),
            ...(consData ? { constraint_check: consData } : {})
          }
        }
      })

      toolCtx.tools.register({
        name: "feasi_search_reference",
        description: "两段式检索已归档历史可研章节参考骨架（section_pattern 含 moves/变量槽位/常用表/常用引用，及脱敏参考段），支持第1–10章及5.2九专业。",
        parameters: {
          type: "object",
          properties: {
            query: { type: "string", description: "子章节标题或检索关键词，例如 5.2.2 总平面设计" },
            canonical_section: { type: "string", description: "可选标准节前缀，如 sec.05.2.2" },
            industry: { type: "string", description: "可选行业过滤，如 教育设施" },
            top_k: { type: "number", description: "返回条数，默认 3" }
          },
          required: ["query"]
        },
        output: {
          schema: { type: "object", additionalProperties: true },
          render: (_args, val) => [{ type: "text", text: JSON.stringify(val, null, 2) }]
        },
        async execute(args, exec) {
          const [refRes, patRes] = await Promise.all([
            callEngine(engineUrl, "/v1/archive/reference/search", {
              query: args?.query || "",
              canonical_section: args?.canonical_section || "",
              top_k: args?.top_k || 3,
              only_archived: true,
              only_confirmed: true
            }, exec?.signal).catch(() => ({ items: [] })),
            callEngine(engineUrl, "/v1/knowledge/sections/pattern", {
              canonical_section: args?.canonical_section || "",
              industry: args?.industry || ""
            }, exec?.signal).catch(() => ({ items: [] }))
          ])
          return {
            ...refRes,
            section_patterns: patRes.items || []
          }
        }
      })

      toolCtx.tools.register({
        name: "feasi_query_benchmarks",
        description: "基于已校验的 project_fact 知识单元查询同类历史可研项目对标指标（支持按全局变量 var 及行业/学段/规模画像筛选；样本少于 3 份时不给均值结论，严防小样本误导）。",
        parameters: {
          type: "object",
          properties: {
            var: { type: "string", description: "可选全局变量 ID，如 gfa_m2、land_area_m2、investment_wan、class_count；留空返回多核心指标对标汇总" },
            profile: { type: "object", additionalProperties: true, description: "可选项目画像过滤（industry/stage/build_type/scale_min/scale_max）" }
          }
        },
        output: {
          schema: { type: "object", additionalProperties: true },
          render: (_args, val) => [{ type: "text", text: JSON.stringify(val, null, 2) }]
        },
        async execute(args, exec) {
          if (args?.var) {
            return await callEngine(engineUrl, "/v1/knowledge/facts/benchmark", {
              var: args.var,
              profile: args?.profile || {}
            }, exec?.signal)
          }
          const coreVars = ["land_area_m2", "gfa_m2", "class_count", "investment_wan", "far"]
          const [legacy, ...factRes] = await Promise.all([
            callEngine(engineUrl, "/v1/archive/benchmarks/list", { only_archived: true }, exec?.signal).catch(() => ({ items: [] })),
            ...coreVars.map((v) =>
              callEngine(engineUrl, "/v1/knowledge/facts/benchmark", { var: v, profile: args?.profile || {} }, exec?.signal).catch(() => null)
            )
          ])
          return {
            project_fact_benchmarks: factRes.filter((x) => x && (x.sample_count || 0) > 0),
            legacy_summary: legacy
          }
        }
      })
      toolCtx.tools.register({
        name: "feasi_get_ledger",
        description: "读取立项推演台（模块二）已发布的不可变底账快照（含核心事实、派生指标、技术选型契约、未闭环核对项与 Top-5 敏感性核查榜）。",
        parameters: {
          type: "object",
          properties: {
            project_id: { type: "string", description: "项目 ID；留空则返回最近更新的项目列表" },
            version: { type: "number", description: "可选底账版本号，留空取最新版本" }
          }
        },
        output: {
          schema: { type: "object", additionalProperties: true },
          render: (_args, val) => [{ type: "text", text: JSON.stringify(val, null, 2) }]
        },
        async execute(args, exec) {
          if (!args?.project_id) {
            return await callEngine(engineUrl, "/v1/projects/list", {}, exec?.signal)
          }
          return await callEngine(engineUrl, "/v1/projects/ledgers/get", {
            project_id: args.project_id,
            ...(args.version ? { version: args.version } : {})
          }, exec?.signal)
        }
      })

      toolCtx.tools.register({
        name: "feasi_get_node_trace",
        description: "追踪立项推演任一派生指标节点的完整计算公式、上游输入出处、依据标准条款、原稿对照值与下游引用章节。",
        parameters: {
          type: "object",
          properties: {
            project_id: { type: "string", description: "项目 ID" },
            node_key: { type: "string", description: "节点键名，如 service_population、standard_gfa_m2、above_gfa_limit_m2" }
          },
          required: ["project_id", "node_key"]
        },
        output: {
          schema: { type: "object", additionalProperties: true },
          render: (_args, val) => [{ type: "text", text: JSON.stringify(val, null, 2) }]
        },
        async execute(args, exec) {
          return await callEngine(engineUrl, "/v1/projects/deduce/trace", {
            project_id: args.project_id,
            node_key: args.node_key
          }, exec?.signal)
        }
      })

      toolCtx.tools.register({
        name: "feasi_get_writing_brief",
        description: "获取报告写作工作台（模块三）的 7 级风险分级审校简报（含强条盲重推冲突、V1-V7 门禁状态、待审建议卡、PDF 引文溯源核验清单、Top-5 敏感性与专家改动率）。",
        parameters: {
          type: "object",
          properties: {
            project_id: { type: "string", description: "项目 ID" }
          },
          required: ["project_id"]
        },
        output: {
          schema: { type: "object", additionalProperties: true },
          render: (_args, val) => [{ type: "text", text: JSON.stringify(val, null, 2) }]
        },
        async execute(args, exec) {
          return await callEngine(engineUrl, "/v1/writing/brief/get", {
            project_id: args.project_id
          }, exec?.signal)
        }
      })

      console.log("[feasi-archive] registered 6 read-only DSH tools (standards, reference, benchmarks, ledger, node_trace, writing_brief)")
    } catch (err) {
      console.warn("[feasi-archive] optional tool registration skipped:", err)
    }
  })
}
