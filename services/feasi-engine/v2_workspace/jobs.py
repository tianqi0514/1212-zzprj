"""Persistent wave scheduler. Network waits never hold a SQLite transaction."""
from __future__ import annotations

from dataclasses import asdict
import json
import logging
import sqlite3
from threading import Event, Thread
import time

from . import documents, jobs_model, validation
from .jobs_model import Gateway, Manual, Repair
from .ledgers import contract, current_facts, manifest, read_ledger
from .packs import load_pack, calculate
from .storage import WRITE, REVIEW, Problem, access, digest, encode, require, uid

_SUCCESS = ("checked", "candidate", "reviewed", "accepted")
_RUNNING = ("waiting", "queued", "running")
_PILOT = ("sec.03", "sec.05.2.2", "sec.05.2.3", "sec.07", "sec.09")
_JOB = "SELECT * FROM v2_jobs WHERE project_id=? AND job_id=?"
_TASK = "SELECT * FROM v2_job_tasks WHERE project_id=? AND job_id=?"
_COLUMNS = "job_id id,kind,scope,status,target section_id,ledger_version,draft_sha256,created_at,updated_at"
_LOG = logging.getLogger(__name__)


def _event(db, key, sid, status, message):
    db.execute(
        """INSERT INTO v2_job_events
        SELECT ?,?,coalesce(max(seq),0)+1,?,?,?,? FROM v2_job_events WHERE project_id=? AND job_id=?""",
        (*key, time.time(), sid, status, message, *key),
    )


def _tasks(db, key):
    return db.execute(_TASK + " ORDER BY position", key).fetchall()


def list_jobs(db, pid):
    return [
        dict(row)
        for row in db.execute(
            "SELECT "
            + _COLUMNS
            + " FROM v2_jobs WHERE project_id=? ORDER BY work_revision DESC LIMIT 50",
            (pid,),
        )
    ]


def read_job(db, pid, jid, after=0):
    """Requires project access before reading. Never returns network requests or credentials."""
    key = (pid, jid)
    row = db.execute(
        "SELECT " + _COLUMNS + " FROM v2_jobs WHERE project_id=? AND job_id=?", key
    ).fetchone()
    require(row, "任务不存在", 404)
    require(type(after) is int and after >= 0, "事件序号无效")
    tasks = []
    for task in _tasks(db, key):
        result = json.loads(task["result"])
        tasks.append(
            dict(
                section_id=task["section_id"],
                kind=task["kind"],
                wave=task["wave"],
                status=task["status"],
                attempts=task["attempts"],
                error=task["error"],
                depends=json.loads(task["depends"]),
                candidate=result.get("candidate") if task["status"] == "candidate" else None,
                review=result.get("review"),
                issues=result.get("issues", []),
                recalculated=bool(result.get("calculation_sha256")),
            )
        )
    events = db.execute(
        """SELECT seq,at,section_id,status,message FROM v2_job_events
        WHERE project_id=? AND job_id=? AND seq>? ORDER BY seq LIMIT 500""",
        (*key, after),
    )
    usage = db.execute(
        """SELECT coalesce(sum(input_tokens),0) input_tokens,coalesce(sum(output_tokens),0) output_tokens,
         coalesce(sum(cached_tokens),0) cached_tokens,
         coalesce(sum(CASE WHEN status!='settled' THEN reserved ELSE 0 END),0) reserved,
         count(*) requests FROM v2_job_usage WHERE project_id=? AND job_id=?""",
        key,
    ).fetchone()
    return dict(row, tasks=tasks, events=[dict(r) for r in events], usage=dict(usage))


def _section_stamp(section):
    return digest([section.section_id, section.title, [b.digest() for b in section.blocks]])


def _schedule(pack, scope, sid, kind):
    all_sections = pack["sections"]
    active = {
        s["id"]: s
        for s in all_sections
        if scope == "full" or pack["id"] != "edu-school" or s["id"] in _PILOT
    }
    require(sid is None or isinstance(sid, str) and sid in active, "所选章节不在本次范围内")
    # Lower waves are barriers, not a substitute for explicit same-wave dependencies.
    graph = {
        k: list(
            dict.fromkeys(
                [d for d in spec["depends"] if d in active]
                + [d for d, other in active.items() if other["wave"] < spec["wave"]]
            )
        )
        for k, spec in active.items()
    }
    selected = set()

    def add(key):
        if key not in selected:
            selected.add(key)
            for dependency in graph[key]:
                add(dependency)

    if sid:
        add(sid)
    else:
        selected.update(active)
    for section in sorted(active.values(), key=lambda s: s["wave"]):
        key = section["id"]
        if key in selected:
            yield key, section["wave"], graph[key], kind if not sid or sid == key else "check"


def _snapshot(db, pid, user, kind, job=None):
    project = access(db, user, pid, WRITE + REVIEW if kind in ("check", "blind") else WRITE)
    require(project["writer"] == "v2" and not project["archived"], "项目当前为只读", 409)
    ledger = read_ledger(db, pid)
    draft = documents.read_draft(db, pid)
    signed = contract(db, pid)
    require(
        ledger
        and draft
        and signed
        and signed["state"] == "confirmed"
        and signed["ledger_version"] == ledger["version"]
        and signed["body"]["ledger"] == ledger["sha256"]
        and signed["sha256"] == digest(signed["body"]),
        "请先确认本版项目数据和各节方案",
        409,
    )
    pack = load_pack(project["pack_id"])
    require(
        draft.ledger_sha256 == ledger["sha256"]
        and draft.manifest_sha256 == ledger["manifest_sha256"]
        and manifest(db, project, pack) == ledger["manifest_sha256"]
        and digest(current_facts(db, pid, pack)) == ledger["input_sha256"],
        "材料、模板或工作取值已变化，请重新确认",
        409,
    )
    if job:
        require(
            job["ledger_sha256"] == ledger["sha256"] and job["contract_sha256"] == signed["sha256"],
            "本任务使用的底账或章节确认已过期",
            409,
        )
    return ledger, draft, signed


def candidate(ctx, jid, sid):
    """Claim a candidate inside the same Store.command as edit_section; failed edits roll back the claim."""
    db, key = ctx.db, (ctx.pid, jid)
    job = db.execute(_JOB, key).fetchone()
    require(job, "任务不存在", 404)
    require(job["status"] in ("completed", "blocked", "manual"), "请等待本轮结束或重新生成", 409)
    _, draft, _ = _snapshot(db, ctx.pid, ctx.actor, "write", job)
    tasks = {t["section_id"]: t for t in _tasks(db, key)}
    task = tasks.get(sid)
    require(task and task["status"] == "candidate", "建议不存在或已处理", 409)
    current = {s.section_id: s for s in draft.sections}
    # Permit earlier adoptions of this job only if the exact displayed body was committed.
    # Any unrelated intervening change to this target or one of its prerequisites is a conflict.
    required = {sid}
    todo = [sid]
    while todo:
        for prior in json.loads(tasks[todo.pop()]["depends"]):
            if prior not in required:
                required.add(prior)
                todo.append(prior)
    for section_id in required:
        other = tasks[section_id]
        if _section_stamp(current[section_id]) == other["section_sha256"]:
            continue
        expected = json.loads(other["result"]).get("candidate")
        nodes = [json.loads(b.source) for b in current[section_id].blocks]
        require(
            other["status"] == "accepted"
            and expected
            and expected["content"] == nodes
            and not any(b.stale for b in current[section_id].blocks),
            "目标段落或依据已变更，请重新生成",
            409,
        )
    db.execute(
        """UPDATE v2_job_tasks SET status='accepted',accepted_revision=?
           WHERE project_id=? AND job_id=? AND section_id=?""",
        (ctx.revision, *key, sid),
    )
    _event(db, key, sid, "accepted", "用户已采纳该节建议")
    return json.loads(task["result"])["candidate"]


def _terminate(db, key, status, message):
    db.execute(
        """UPDATE v2_job_tasks SET status=?,error=?,lease=NULL WHERE project_id=? AND job_id=?
        AND status IN ('waiting','queued','running','candidate')""",
        (status, message, *key),
    )
    db.execute(
        "UPDATE v2_job_usage SET status='uncertain' WHERE project_id=? AND job_id=? AND status='reserved'",
        key,
    )
    db.execute(
        "UPDATE v2_jobs SET status=?,updated_at=? WHERE project_id=? AND job_id=?",
        (status, time.time(), *key),
    )
    _event(db, key, None, status, message)


def _advance(db, key):
    rows = _tasks(db, key)
    states = {t["section_id"]: t["status"] for t in rows}
    # Iterate to a fixed point, including packs whose display order differs from dependency order.
    while True:
        progress = False
        for task in rows:
            sid = task["section_id"]
            if states[sid] != "waiting":
                continue
            parents = [states[name] for name in json.loads(task["depends"])]
            if all(s in _SUCCESS for s in parents):
                status, error = "queued", ""
            elif any(s not in _SUCCESS + _RUNNING for s in parents):
                status, error = "blocked", "前置章节未通过，需先处理上游问题。"
            else:
                continue
            db.execute(
                "UPDATE v2_job_tasks SET status=?,error=? WHERE project_id=? AND job_id=? AND section_id=?",
                (status, error, *key, sid),
            )
            states[sid] = status
            _event(db, key, sid, status, error or "前序检查和重算完成，已进入队列")
            progress = True
        if not progress:
            break
    active = set(states.values())
    status = (
        "running"
        if active.intersection(_RUNNING)
        else ("manual" if "manual" in active else "blocked" if "blocked" in active else "completed")
    )
    db.execute(
        "UPDATE v2_jobs SET status=?,updated_at=? WHERE project_id=? AND job_id=?",
        (status, time.time(), *key),
    )
    if status != "running":
        _event(
            db,
            key,
            None,
            status,
            {"completed": "本轮已结束", "manual": "需人工处理", "blocked": "上游检查未通过"}[status],
        )


class JobService:
    def __init__(
        self, store, *, gateway=None, isolated=False, context_loader=None, timeout=90, workers=2
    ):
        if gateway is not None and not isinstance(gateway, Gateway) and not isolated:
            raise ValueError("测试网关仅可用于隔离环境")
        try:
            self.gateway = (
                gateway if gateway is not None else (None if isolated else Gateway.configured())
            )
        except ValueError:
            self.gateway = None
            _LOG.warning("模型配置不完整，已停用模型调用。本地检查和编辑仍可使用。")
        self.store = store
        self.timeout = max(1, min(float(timeout), 600))
        self.context_loader = context_loader or jobs_model.default_bundle
        self.workers = max(1, min(int(workers), 4))
        self._stop = Event()
        self._wake = Event()
        self._threads = []

    def start(self):
        if self._threads:
            return
        self._stop.clear()
        self._threads = [
            Thread(target=self._loop, name="feasi-jobs", daemon=True) for _ in range(self.workers)
        ]
        for worker in self._threads:
            worker.start()

    def stop(self):
        self._stop.set()
        self._wake.set()
        for worker in self._threads:
            worker.join(1)
        self._threads = []

    def _loop(self):
        while not self._stop.is_set():
            try:
                if self.run_once():
                    continue
            except sqlite3.Error:
                _LOG.warning("任务数据库暂时不可用，稍后重试")
            self._wake.wait(0.5)
            self._wake.clear()

    def submit(self, user, pid, body):
        kind, scope, sid = (
            body.get("kind", "check"),
            body.get("scope", "pilot"),
            body.get("section_id"),
        )
        require(kind in ("check", "write", "blind") and scope in ("pilot", "full"), "请选择任务类型和范围")

        def action(ctx):
            ledger, draft, signed = _snapshot(ctx.db, pid, user, kind)
            sections = {s.section_id: s for s in draft.sections}
            jid, now = uid(), time.time()
            ctx.db.execute(
                """INSERT INTO v2_jobs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    pid,
                    jid,
                    ctx.revision,
                    user,
                    kind,
                    scope,
                    sid,
                    "queued",
                    ledger["version"],
                    ledger["sha256"],
                    draft.digest(),
                    signed["sha256"],
                    now,
                    now,
                ),
            )
            for pos, (section, wave, deps, step) in enumerate(
                _schedule(ledger["pack"], scope, sid, kind)
            ):
                require(section in sections, "缺少必需的章节，请核对大纲", 409)
                ctx.db.execute(
                    """INSERT INTO v2_job_tasks
                    (project_id,job_id,section_id,position,wave,kind,depends,section_sha256,status)
                    VALUES(?,?,?,?,?,?,?,?,?)""",
                    (
                        pid,
                        jid,
                        section,
                        pos,
                        wave,
                        step,
                        encode(deps),
                        _section_stamp(sections[section]),
                        "waiting" if deps else "queued",
                    ),
                )
            _event(ctx.db, (pid, jid), None, "queued", "已记录任务与章节依赖")
            return {"job_id": jid, "status": "queued"}

        result = self.store.command(
            user,
            pid,
            "jobs",
            body,
            action,
            roles=WRITE + REVIEW if kind in ("check", "blind") else WRITE,
        )
        self._wake.set()
        return result

    def cancel(self, user, pid, jid, body):
        def action(ctx):
            job = ctx.db.execute(_JOB, (pid, jid)).fetchone()
            require(job, "任务不存在", 404)
            require(user == job["actor"] or ctx.project["role"] == "owner", "没有取消权限", 403)
            pending = any(t["status"] == "candidate" for t in _tasks(ctx.db, (pid, jid)))
            require(job["status"] in ("queued", "running", "cancelled") or pending, "任务已结束", 409)
            if job["status"] != "cancelled":
                _terminate(ctx.db, (pid, jid), "cancelled", "已取消。迟到的候选不会写入稿件。")
            return {"job_id": jid, "status": "cancelled"}

        return self.store.command(
            user, pid, "jobs/" + jid + "/cancel", body, action, roles=WRITE + REVIEW
        )

    def get(self, user, pid, jid, after=0):
        with self.store.tx() as db:
            access(db, user, pid)
            return read_job(db, pid, jid, after)

    def _claim(self):
        now = time.time()
        with self.store.tx(True) as db:
            expired = db.execute(
                """SELECT project_id,job_id,section_id,attempts FROM v2_job_tasks
                               WHERE status='running' AND deadline<?""",
                (now,),
            ).fetchall()
            for row in expired:
                key = (row["project_id"], row["job_id"])
                sid = row["section_id"]
                # Only a task that made no external attempt can be replayed unconditionally.
                status, error = (
                    ("manual", "外部请求超时或服务中断，请核对用量。") if row["attempts"] else ("queued", "")
                )
                db.execute(
                    """UPDATE v2_job_tasks SET status=?,error=?,lease=NULL
                              WHERE project_id=? AND job_id=? AND section_id=?""",
                    (status, error, *key, sid),
                )
                db.execute(
                    """UPDATE v2_job_usage SET status='uncertain' WHERE project_id=? AND job_id=?
                              AND section_id=? AND status='reserved'""",
                    (*key, sid),
                )
                _event(db, key, sid, status, error or "已恢复中断的本地任务")
                _advance(db, key)
            row = db.execute(
                """SELECT t.* FROM v2_job_tasks t JOIN v2_jobs j USING(project_id,job_id)
               WHERE j.status IN ('queued','running') AND t.status='queued'
               ORDER BY j.created_at,t.wave,t.position LIMIT 1"""
            ).fetchone()
            if not row:
                return None
            key = (row["project_id"], row["job_id"])
            lease, sid = uid(), row["section_id"]
            db.execute(
                """UPDATE v2_job_tasks SET status='running',lease=?,deadline=?
              WHERE project_id=? AND job_id=? AND section_id=?""",
                (lease, now + self.timeout, *key, sid),
            )
            db.execute(
                "UPDATE v2_jobs SET status='running',updated_at=? WHERE project_id=? AND job_id=?",
                (now, *key),
            )
            _event(db, key, sid, "running", "开始核对本节")
            return (*key, sid, lease)

    def _active(self, db, ticket):
        pid, jid, sid, lease = ticket
        task = db.execute(_TASK + " AND section_id=?", ticket[:3]).fetchone()
        require(task and task["lease"] == lease and task["status"] == "running", "任务已经结束", 409)
        job = db.execute(_JOB, (pid, jid)).fetchone()
        ledger, draft, _ = _snapshot(db, pid, job["actor"], job["kind"], job)
        require(draft.digest() == job["draft_sha256"], "稿件已变化", 409)
        if task["deadline"] <= time.time():
            raise Manual("任务已超时，转人工复核。")
        return task, ledger, draft

    def _reserve(self, ticket, route, phase, plan, bundle):
        gateway = self.gateway
        limit = gateway.budget
        key = ticket[:3]
        with self.store.tx(True) as db:
            task, ledger, _ = self._active(db, ticket)
            section = next(s for s in ledger["pack"]["sections"] if s["id"] == key[2])
            if (
                key[0] not in gateway.allowed_projects
                or self.context_loader(db, key[0], ledger, section) != bundle
            ):
                raise Manual("项目授权或上下文已变化，请重新确认。")
            reserve = plan.input_tokens + plan.reserved_tokens
            used = db.execute(
                """WITH consumed AS (
               SELECT project_id,job_id,route,CASE WHEN status='settled' THEN input_tokens+output_tokens
                   ELSE reserved END tokens FROM v2_job_usage WHERE created_at>=? OR status!='settled')
               SELECT coalesce(sum(tokens),0),
                      coalesce(sum(tokens) FILTER(WHERE project_id=?),0),
                      coalesce(sum(tokens) FILTER(WHERE project_id=? AND job_id=?),0),
                      coalesce(sum(tokens) FILTER(WHERE route='strong'),0) FROM consumed""",
                (limit.since, key[0], key[0], key[1]),
            ).fetchone()
            caps = (limit.total, limit.project, limit.job) + (
                (limit.strong,) if route == "strong" else ()
            )
            if limit.since > time.time() or any(n + reserve > cap for n, cap in zip(used, caps)):
                raise Manual("调用额度不足，已暂停模型请求。")
            attempt = task["attempts"] + 1
            meta = {
                "allocation": plan.allocation,
                "prefix": plan.prefix_sha256,
                "omitted": [asdict(r) for r in plan.omitted],
                "included": plan.included,
            }
            db.execute(
                """INSERT INTO v2_job_usage(project_id,job_id,section_id,attempt,route,model,phase,
                reserved,created_at,status,request_sha256,plan_json) VALUES(?,?,?,?,?,?,?,?,?,'reserved',?,?)""",
                (
                    *key,
                    attempt,
                    route,
                    gateway.model(route),
                    phase,
                    reserve,
                    time.time(),
                    plan.request_sha256,
                    encode(meta),
                ),
            )
            db.execute(
                "UPDATE v2_job_tasks SET attempts=? WHERE project_id=? AND job_id=? AND section_id=?",
                (attempt, *key),
            )
            _event(
                db,
                key[:2],
                key[2],
                "request",
                {"initial": "开始起草", "repair": "针对校验问题修复", "upgrade": "升级专业模型", "blind": "开始独立复核"}[
                    phase
                ],
            )
            return attempt, task["deadline"]

    def _call(self, ticket, route, phase, plan, bundle):
        attempt, deadline = self._reserve(ticket, route, phase, plan, bundle)
        settled = False
        try:
            remaining = deadline - time.time()
            if remaining <= 0:
                raise Manual("请求超过执行时限。")
            reply = self.gateway.complete(route, plan.messages, plan.reserved_tokens, remaining)
            if (
                not all(
                    type(n) is int and 0 <= n <= 100_000_000
                    for n in (reply.input_tokens, reply.output_tokens, reply.cached_tokens)
                )
                or reply.cached_tokens > reply.input_tokens
            ):
                raise Manual("模型用量数据无效，请人工对账。")
            with self.store.tx(True) as db:
                db.execute(
                    """UPDATE v2_job_usage SET status='settled',input_tokens=?,output_tokens=?,cached_tokens=?,
                           model=? WHERE project_id=? AND job_id=? AND section_id=? AND attempt=?""",
                    (
                        reply.input_tokens,
                        reply.output_tokens,
                        reply.cached_tokens,
                        reply.model_version or self.gateway.model(route),
                        *ticket[:3],
                        attempt,
                    ),
                )
            settled = True
            if (
                reply.input_tokens != plan.input_tokens
                or reply.input_tokens > 21700
                or reply.output_tokens > plan.reserved_tokens
            ):
                raise Manual("网关用量与计划不符，请核对分词器和输出额度。")
            if time.time() >= deadline:
                raise Manual("响应超过执行时限，未保留候选。")
            return reply.content
        finally:
            if not settled:
                with self.store.tx(True) as db:
                    db.execute(
                        """UPDATE v2_job_usage SET status='uncertain' WHERE project_id=? AND job_id=?
                             AND section_id=? AND attempt=? AND status='reserved'""",
                        (*ticket[:3], attempt),
                    )

    def _perform(self, ticket):
        pid, jid, sid, _ = ticket
        with self.store.tx() as db:
            task, ledger, draft = self._active(db, ticket)
            kind = task["kind"]
            pack = ledger["pack"]
            section = next(s for s in pack["sections"] if s["id"] == sid)
            original = next(s for s in draft.sections if s.section_id == sid)
            issues = validation.validate(db, pid, pack, ledger, draft)
            selected = [issue for issue in issues if issue["section"] in (None, sid)]
            result = {"issues": selected}
            blocking = [
                item
                for item in selected
                if "generation" in item["stages"]
                and not (kind == "write" and item["code"] in ("EMPTY_SECTION", "SOURCE_ONLY"))
            ]
            if blocking:
                return "blocked", blocking[0]["message"], result
            if any(ledger["calculation"]["states"][k] == "conflict" for k in section["fields"]):
                return "blocked", "先裁定该节依赖的冲突取值。", result
            recalc = calculate(pack, ledger["facts"], ledger["calculation"]["applied"])
            if recalc != ledger["calculation"]:
                return "blocked", "本节重算与冻结结果不符。", result
            result["calculation_sha256"] = digest(recalc)
            if kind == "check":
                return "checked", "", result
            if self.gateway is None or pid not in self.gateway.allowed_projects:
                return "manual", "本项目未启用模型，仍可人工编辑和本地检查。", result
            bundle = self.context_loader(db, pid, ledger, section)

        # Complete outside the transaction. Each retry has its own fresh authorization and reservation.
        if kind == "blind":
            plan = jobs_model.plan(self.gateway, "strong", kind, ledger, section, bundle, "")
            raw = self._call(ticket, "strong", "blind", plan, bundle)
            result["review"], agreed = jobs_model.blind_result(raw, bundle)
            return ("reviewed", "", result) if agreed else ("manual", "复核结果需与原判断人工比对。", result)
        repair = ""
        for phase in ("initial", "repair", "repair", "upgrade"):
            route = "strong" if phase == "upgrade" else "fast"
            plan = jobs_model.plan(self.gateway, route, kind, ledger, section, bundle, repair)
            raw = self._call(ticket, route, phase, plan, bundle)
            try:
                result["candidate"] = jobs_model.proposal(raw, section, original)
                return "candidate", "", result
            except Repair as exc:
                repair = "。针对上一轮输出修复：" + str(exc)
        return "manual", "两次修复和一次升级后仍有错误，已保留原稿并转人工。", result

    def run_once(self):
        """Process one ready task. Also supports a single-shot worker for isolated tests."""
        ticket = self._claim()
        if ticket is None:
            return False
        key = ticket[:2]
        sid = ticket[2]
        try:
            status, error, result = self._perform(ticket)
        except Manual as exc:
            status, error, result = "manual", str(exc), {}
        except Problem:
            status, error, result = "stale", "版本或权限已变化，请重新发起任务。", {}
        except Exception as exc:
            _LOG.warning("任务转人工，故障类别 %s", type(exc).__name__)
            status, error, result = "manual", "无法完成本节请求，原稿已保留。请核对服务与用量。", {}
        with self.store.tx(True) as db:
            row = db.execute(_TASK + " AND section_id=?", ticket[:3]).fetchone()
            if not row or row["lease"] != ticket[3] or row["status"] != "running":
                return True
            try:
                self._active(db, ticket)
            except Problem:
                status = "stale"
            except Manual:
                status, error, result = "manual", "任务超时，未写入候选。", {}
            if status == "stale":
                _terminate(db, key, "stale", "版本或权限已变化，请重新发起任务。")
                return True
            db.execute(
                """UPDATE v2_job_tasks SET status=?,error=?,result=?,lease=NULL
                       WHERE project_id=? AND job_id=? AND section_id=? AND lease=?""",
                (status, error, encode(result), *ticket),
            )
            _event(
                db,
                key,
                sid,
                status,
                error
                or {"candidate": "本节建议待人工确认", "checked": "本节已检查并重算", "reviewed": "已记录独立复核结果"}.get(
                    status, "处理完毕"
                ),
            )
            _advance(db, key)
        self._wake.set()
        return True
