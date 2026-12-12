"""Single-origin local server for the installed V2 bundle. Never serves the data directory."""
from __future__ import annotations

from collections import deque
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from urllib.parse import parse_qs, quote, unquote, urlsplit
import json
import re
import sqlite3
import time
import traceback

from . import assets, documents, library, release, artifacts, jobs, edits, quota, manual_evidence, weknora, curation
from .intake import MAX_BYTES
from .ledgers import (
    LedgerService,
    read_ledger,
    current_facts,
    manifest,
    contract,
    list_locks,
)
from .packs import load_pack, calculate, guide, installed
from .storage import Store, Problem, access, uid, require, identifier, digest, encode

DIST = (
    Path(__file__).resolve().parents[3]
    / "plugins/dsh-plugin-feasi-workbench/dist/index.html"
)
COOKIE = "feasi_v2"


def workspace(store, actor, pid):
    with store.tx() as db:
        project = access(db, actor, pid)
        pack = load_pack(project["pack_id"])
        facts = current_facts(db, pid, pack)
        ledger = read_ledger(db, pid)
        current = bool(
            ledger
            and manifest(db, project, pack) == ledger["manifest_sha256"]
            and digest(facts) == ledger["input_sha256"]
        )
        confirmed = contract(db, pid)
        draft = documents.read_draft(db, pid)
        cursor = db.execute(
            "SELECT cursor_json FROM v2_preferences WHERE project_id=? AND user=?",
            (pid, actor),
        ).fetchone()
        return {
            "project": project,
            "pack": pack,
            "pilot": guide(pack).get("pilot", []),
            "user": actor,
            "facts": facts,
            "working": calculate(pack, facts),
            "ledger": ledger,
            "current": current,
            "confirmed_digests": (
                {key: snap["sha256"] for key, snap in confirmed["body"]["contracts"].items()}
                if confirmed and ledger and confirmed["state"] == "confirmed"
                and confirmed["ledger_version"] == ledger["version"]
                and "contracts" in confirmed["body"] else None
            ),
            "confirmed": bool(
                current
                and confirmed
                and confirmed["state"] == "confirmed"
                and confirmed["ledger_version"] == ledger["version"]
            ),
            "sources": assets.catalog(db, pid),
            "candidates": assets.candidates(db, pid),
            "draft": documents.as_json(draft) if draft else None,
            "audit": release.inspect(db, project, ledger=ledger, draft=draft).summary()
            if draft
            else None,
            "decisions": edits.decisions(db, pid),
            "feedback": release.feedback(db, pid),
            "files": artifacts.list_files(db, pid),
            "jobs": jobs.list_jobs(db, pid),
            "locks": list_locks(db, pid),
            "cursor": json.loads(cursor[0]) if cursor else {},
        }


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, store, port=0, bundle=DIST, *, models=False):
        self.store = store
        self.synthetic = (store.root / "synthetic-v2.json").exists()
        if self.synthetic and models:
            raise ValueError("合成演练目录不得启用外部模型")
        self.ledger_service = LedgerService(store)
        self.bundle = bundle
        self.failures = deque(maxlen=20)
        self.mutex = Lock()
        self.jobs = jobs.JobService(store, isolated=not models)
        super().__init__(("127.0.0.1", port), Handler)
        self.jobs.start()

    def server_close(self):
        self.jobs.stop()
        super().server_close()


class Handler(BaseHTTPRequestHandler):
    server_version = "Workbench/2"
    sys_version = ""

    def setup(self):
        super().setup()
        self.connection.settimeout(45)

    def log_message(self, *args):
        pass  # Paths, request bodies and credentials must not enter logs.

    def reply(
        self,
        result,
        status=200,
        *,
        kind="application/json; charset=utf-8",
        filename=None,
        session=None,
        layout=None,
    ):
        data = (
            result
            if isinstance(result, bytes)
            else json.dumps(
                result, ensure_ascii=False, allow_nan=False, separators=(",", ":")
            ).encode()
        )
        self.send_response(status)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Request-ID", self.request_id)
        if layout:
            self.send_header("X-Layout", quote(encode(layout), safe=""))
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        if filename:
            self.send_header(
                "Content-Disposition",
                "attachment; filename*=UTF-8''" + quote(filename, safe=""),
            )
        if session is not None:
            self.send_header(
                "Set-Cookie",
                f"{COOKIE}={session}; Path=/v2/; HttpOnly; SameSite=Strict; Max-Age={43200 if session else 0}",
            )
        self.end_headers()
        self.wfile.write(data)

    def body(self, raw=False):
        length = self.headers.get("Content-Length", "0")
        require(length.isdigit() and len(length) < 10, "无效文件大小", 400)
        size = int(length)
        require(0 < size <= (MAX_BYTES if raw else 4 * 1024 * 1024), "请检查文件或请求大小", 413)
        data = self.rfile.read(size)
        require(len(data) == size, "请求未完整发送", 400)
        if raw:
            return data
        require(
            self.headers.get_content_type() == "application/json", "需要 JSON 请求", 415
        )
        try:
            result = json.loads(data)
        except (ValueError, RecursionError):
            raise Problem(400, "请求格式错误") from None
        require(isinstance(result, dict), "请求格式错误", 400)
        return result

    def index(self):
        require(self.server.bundle.is_file(), "请先构建前端", 503)
        html = self.server.bundle.read_bytes().replace(
            b"<head>", b'<head><meta name="feasi-service" content="v2">', 1
        )
        return self.reply(html, kind="text/html; charset=utf-8")

    def sidecar(self, actor, pid, body):
        return None if self.server.synthetic else weknora.sidecar(actor, pid, body)

    def dispatch(self):
        host = self.headers.get("Host", "")
        require(
            host
            in (
                f"127.0.0.1:{self.server.server_port}",
                f"localhost:{self.server.server_port}",
            ),
            "请通过本机地址访问",
            403,
        )
        path = urlsplit(self.path).path
        method = self.command
        writing = method in ("POST", "PATCH")
        if not writing and path in ("/", "/index.html"):
            return self.index()
        if writing:
            origin = self.headers.get("Origin")
            require(
                (not origin or origin == "http://" + host)
                and self.headers.get("X-Workbench") == "v2",
                "请在工作台内提交",
                403,
            )
        if path == "/v2/health" and not writing:
            return self.reply({"ok": True})
        store = self.server.store
        jar = cookies.SimpleCookie()
        try:
            jar.load(self.headers.get("Cookie", ""))
        except cookies.CookieError:
            pass
        token = jar[COOKIE].value if COOKIE in jar else None
        actor = store.session(token)
        if path == "/v2/session" and not writing:
            return self.reply({"user": actor, "setup": not store.configured()})
        if method == "POST" and path in ("/v2/setup", "/v2/login", "/v2/logout"):
            if path == "/v2/logout":
                store.logout(token)
                return self.reply({"user": None, "setup": False}, session="")
            body = self.body()
            account, password = body.get("user"), body.get("password")
            with self.server.mutex:
                times = self.server.failures
                now = time.monotonic()
                require(len(times) < 20 or times[0] < now - 60, "请稍后再登录", 429)
                if path == "/v2/setup":
                    store.create_user(account, password, first=True)
                try:
                    new_token = store.login(account, password)
                except Problem:
                    times.append(now)
                    raise
            if token:
                store.logout(token)
            return self.reply({"user": account, "setup": False}, session=new_token)
        require(actor, "请重新登录", 401)
        expected = self.headers.get("X-Expected-User")
        require(expected is None or actor == unquote(expected), "账号已更换，请重新打开项目", 401)
        return self.project_route(actor, path)

    def project_route(self, actor, path):
        store = self.server.store
        method = self.command
        writing = method in ("POST", "PATCH")
        if path == "/v2/projects":
            if method == "GET":
                return self.reply({"projects": store.projects(actor), "industries": installed()})
            if method == "POST":
                body = self.body()
                return self.reply(
                    store.create_project(actor, body, load_pack(body.get("pack_id"))),
                    201,
                )
        match = re.fullmatch(r"/v2/projects/([a-f0-9]{32}|prj-[a-f0-9]{10})/(.+)", path)
        require(match, "找不到请求的内容", 404)
        pid, route = match.groups()
        # Reject access before opening assets, parsing uploads or looking up any resource ID.
        with store.tx() as db:
            project = access(db, actor, pid)
        if method == "GET":
            if m := re.fullmatch(r"jobs/([a-f0-9]{32})(?:/events)?", route):
                query = parse_qs(urlsplit(self.path).query)
                after = query.get("after", ["0"])[0]
                require(re.fullmatch("[0-9]{1,10}", after), "无效任务位置")
                return self.reply(self.server.jobs.get(actor, pid, m[1], int(after)))
            if m := re.fullmatch(r"exports/([a-f0-9]{32})/preview", route):
                from .render import preview

                pdf, meta = preview(store, actor, pid, m[1])
                return self.reply(pdf, kind="application/pdf", layout=meta)
            if m := re.fullmatch(r"exports/([a-f0-9]{32})/file", route):
                name, data = artifacts.download(store, actor, pid, m[1])
                return self.reply(
                    data,
                    kind="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    filename=name,
                )
            if m := re.fullmatch(r"patches/([a-f0-9]{64})", route):
                return self.reply(edits.preview(store, actor, pid, m[1]))
            if route == "audit":
                with store.tx() as db:
                    current = access(db, actor, pid)
                    result = release.inspect(db, current).summary()
                return self.reply(result)
            if route == "workspace":
                return self.reply(workspace(store, actor, pid))
            if route == "members":
                return self.reply({"members": store.members(actor, pid)})
            if route == "history":
                with store.tx() as db:
                    access(db, actor, pid)
                    events = [
                        dict(r)
                        for r in db.execute(
                            """SELECT work_revision,actor,issued_at,operation FROM v2_commands JOIN v2_results
                         USING(project_id,work_revision) WHERE project_id=? ORDER BY work_revision DESC LIMIT 200""",
                            (pid,),
                        )
                    ]
                    versions = [
                        dict(r)
                        for r in db.execute(
                            """SELECT ledger_version version, work_revision,ledger_sha256 sha256,
                         json_extract(snapshot_json,'$.note') note FROM v2_ledgers WHERE project_id=? ORDER BY ledger_version DESC""",
                            (pid,),
                        )
                    ]
                    drafts = [
                        dict(r)
                        for r in db.execute(
                            """SELECT draft_version version,work_revision,draft_sha256 sha256,ledger_version
                         FROM v2_drafts WHERE project_id=? AND document_id='main' ORDER BY draft_version DESC""",
                            (pid,),
                        )
                    ]
                return self.reply(
                    {"events": events, "versions": versions, "drafts": drafts}
                )
            if m := re.fullmatch(r"(ledgers|drafts)/([0-9]{1,10})", route):
                with store.tx() as db:
                    access(db, actor, pid)
                    result = (
                        read_ledger(db, pid, int(m[2]))
                        if m[1] == "ledgers"
                        else documents.read_draft(db, pid, int(m[2]))
                    )
                    require(result, "没有对应版本", 404)
                    return self.reply(
                        result if m[1] == "ledgers" else documents.as_json(result)
                    )
            if m := re.fullmatch(r"sources/([a-zA-Z0-9_-]+)/pages/([1-9][0-9]{0,4})", route):
                return self.reply(
                    manual_evidence.page(store, actor, pid, m[1], int(m[2])),
                    kind="image/png",
                )
            if m := re.fullmatch(r"sources/([a-zA-Z0-9_-]+)(/file)?", route):
                if m[2]:
                    name, data = assets.download(store, actor, pid, m[1])
                    return self.reply(
                        data, kind="application/octet-stream", filename=name
                    )
                with store.tx() as db:
                    access(db, actor, pid)
                    return self.reply({"anchors": assets.anchors(db, pid, m[1])})
        elif method == "POST" and (
            m := re.fullmatch(r"exports/([a-f0-9]{32})/feedback", route)
        ):
            revision = self.headers.get("X-Expected-Revision", "")
            require(re.fullmatch("[0-9]{1,10}", revision), "请刷新项目版本", 409)
            data = {
                "expected_revision": int(revision),
                "command_id": self.headers.get("X-Command-Id"),
            }
            return self.reply(
                artifacts.receive(store, actor, pid, m[1], data, self.body(raw=True))
            )
        elif route == "sources" and method == "POST":
            rev = self.headers.get("X-Expected-Revision", "")
            require(rev.isdigit() and len(rev) < 12, "请刷新项目版本", 409)
            body = {
                "expected_revision": int(rev),
                "command_id": self.headers.get("X-Command-Id"),
                "kind": self.headers.get("X-Source-Kind", "client"),
            }
            return self.reply(
                assets.ingest(
                    store,
                    actor,
                    pid,
                    body,
                    unquote(self.headers.get("X-File-Name", "")),
                    self.body(raw=True),
                )
            )
        elif writing:
            body = self.body()
            if method == "POST":
                if m := re.fullmatch(r"patches/([a-f0-9]{64})/decisions", route):
                    return self.reply(edits.decide(store, actor, pid, m[1], body))
                if m := re.fullmatch(r"drafts/([0-9]{1,10})/restore", route):
                    return self.reply(edits.restore(store, actor, pid, int(m[1]), body))
                if route == "audit":
                    return self.reply(release.decide(store, actor, pid, body))
                if route == "jobs":
                    return self.reply(self.server.jobs.submit(actor, pid, body), 202)
                if m := re.fullmatch(r"jobs/([a-f0-9]{32})/cancel", route):
                    return self.reply(self.server.jobs.cancel(actor, pid, m[1], body))
                if m := re.fullmatch(r"jobs/([a-f0-9]{32})/accept", route):

                    def accept(ctx):
                        sid = identifier(body.get("section_id"))
                        doc = jobs.candidate(ctx, m[1], sid)
                        ledger = read_ledger(ctx.db, pid)
                        draft = documents.edit_section(
                            ctx,
                            ledger["pack"],
                            ledger,
                            sid,
                            {
                                "draft_version": body.get("draft_version"),
                                "content": doc,
                            },
                        )
                        return {"draft_version": draft.draft_version}

                    return self.reply(store.command(actor, pid, route, body, accept))
                if route == "exports":
                    return self.reply(artifacts.publish(store, actor, pid, body), 201)
                if route == "feedback":
                    return self.reply(
                        artifacts.decide_feedback(store, actor, pid, body)
                    )
                if route == "manual-evidence":
                    return self.reply(manual_evidence.record(store, actor, pid, body))
                if route == "curation":
                    return self.reply(curation.query(store, actor, pid, body))
                if route == "quota":
                    return self.reply(quota.query(store, actor, pid, body))
                if route == "library":
                    return self.reply(
                        library.query(
                            store, actor, pid, body,
                            sidecar=self.sidecar(actor, pid, body),
                        )
                    )
                if route == "members":
                    return self.reply(store.membership(actor, pid, body))
                if route == "archive":
                    return self.reply(store.archive(actor, pid, body))
                if route == "simulations":
                    return self.reply(
                        self.server.ledger_service.simulate(actor, pid, body)
                    )
                if route in ("ledgers", "decisions"):
                    return self.reply(
                        self.server.ledger_service.commit(
                            actor, pid, body, publish=route == "ledgers"
                        )
                    )
                if route == "contracts":
                    return self.reply(
                        self.server.ledger_service.confirm(actor, pid, body)
                    )
                if m := re.fullmatch(r"locks/([a-zA-Z0-9_-]+)", route):
                    return self.reply(
                        self.server.ledger_service.lock(actor, pid, m[1], body)
                    )
                if route == "cursor":
                    cursor = {"section": identifier(body.get("section"))}
                    for k in ("offset", "end", "scroll"):
                        if type(body.get(k)) is int and 0 <= body[k] <= 10000000:
                            cursor[k] = body[k]
                    with store.tx(True) as db:
                        access(db, actor, pid)
                        db.execute(
                            """INSERT INTO v2_preferences VALUES(?,?,?) ON CONFLICT(project_id,user)
                                    DO UPDATE SET cursor_json=excluded.cursor_json""",
                            (pid, actor, encode(cursor)),
                        )
                    return self.reply(cursor)
            if method == "PATCH" and (
                m := re.fullmatch(r"documents/main/sections/([\w.-]+)", route)
            ):

                def edit(ctx):
                    ledger = read_ledger(ctx.db, pid)
                    require(ledger, "请先确认首版底账", 409)
                    draft = documents.edit_section(
                        ctx, load_pack(project["pack_id"]), ledger, m[1], body
                    )
                    return {
                        "draft_version": draft.draft_version,
                        "draft_sha256": draft.digest(),
                    }

                return self.reply(store.command(actor, pid, route, body, edit))
        raise Problem(404, "找不到请求的内容")

    def handle_api(self):
        self.request_id = uid()
        try:
            self.dispatch()
        except Problem as e:
            self.reply(
                {
                    "message": str(e),
                    "details": e.details,
                    "request_id": self.request_id,
                },
                e.status,
            )
        except (ValueError, RecursionError) as e:
            self.reply(
                {
                    "message": str(e)[:240] if type(e) is ValueError else "请求内容无效",
                    "request_id": self.request_id,
                },
                422,
            )
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            # Record only code locations, never request fields or SQL parameters.
            frames = traceback.extract_tb(e.__traceback__)
            print(
                self.request_id,
                type(e).__name__,
                [(Path(f.filename).name, f.lineno) for f in frames],
                flush=True,
            )
            self.reply(
                {"message": "服务无法完成请求，请保留草稿后重试", "request_id": self.request_id},
                503 if isinstance(e, sqlite3.Error) else 500,
            )

    do_GET = do_POST = do_PATCH = handle_api
