"""Project-scoped SQLite transactions. Never imports the legacy application's global configuration."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
import hashlib
import hmac
import json
from pathlib import Path
import re
import secrets
import sqlite3
import time
from typing import Callable

HERE = Path(__file__).resolve().parent
# Same project identity and columns as db.py, without loading v0.5 or opening an existing application DB.
BASE = """
CREATE TABLE projects(
 id TEXT PRIMARY KEY,name TEXT NOT NULL,region TEXT NOT NULL,industry TEXT NOT NULL,sub_industry TEXT NOT NULL DEFAULT '',
 build_type TEXT NOT NULL,origin_reason TEXT NOT NULL DEFAULT '',pack_id TEXT NOT NULL,mode TEXT NOT NULL DEFAULT 'new',
 replay_report_id TEXT NOT NULL DEFAULT '',status TEXT NOT NULL DEFAULT 'draft',space_type TEXT NOT NULL DEFAULT 'project',
 space_id TEXT NOT NULL DEFAULT '',owner_user TEXT NOT NULL,current_ledger_version INTEGER NOT NULL DEFAULT 0,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE v2_migrations(name TEXT PRIMARY KEY,checksum TEXT NOT NULL,applied_at TEXT DEFAULT CURRENT_TIMESTAMP);
"""
PROJECT_QUERY = """SELECT p.id,p.name,p.region,p.sub_industry stage,p.build_type,p.pack_id,
     x.baseline,x.template,x.archived,m.role,w.work_revision revision,w.writer,p.updated_at
     FROM projects p JOIN v2_projects x ON p.id=x.project_id
     JOIN v2_members m ON m.project_id=p.id JOIN v2_work w ON w.project_id=p.id
     WHERE m.user=? AND (x.archived=0 OR m.role='owner')"""
WRITE = ("owner", "editor")
REVIEW = ("reviewer",)
APPROVE = ("approver",)
OWNER = ("owner",)


class Problem(Exception):
    def __init__(self, status: int, message: str, details=None):
        super().__init__(message)
        self.status, self.details = status, details


def require(ok, message="请检查输入", status=422, details=None):
    if not ok:
        raise Problem(status, message, details)


def string(value, field="内容", limit=240, *, optional=False):
    require(
        isinstance(value, str)
        and (optional or value.strip())
        and len(value) <= limit
        and not re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", value),
        f"{field}格式无效或超过 {limit} 字",
    )
    return value.strip()


def uid():
    return secrets.token_hex(16)


def encode(value):
    return json.dumps(
        value,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
        allow_nan=False,
    )


def digest(value):
    return hashlib.sha256(
        value if isinstance(value, bytes) else encode(value).encode()
    ).hexdigest()


def identifier(value):
    require(
        isinstance(value, str)
        and re.fullmatch(r"[a-zA-Z0-9_.-]{1,100}", value)
        and value not in (".", ".."),
        "标识无效",
    )
    return value


class _Connection(sqlite3.Connection):
    """Verified heads never cross a transaction or a user request."""


def _connect(path):
    db = sqlite3.connect(path, timeout=10, isolation_level=None, factory=_Connection)
    db.row_factory = sqlite3.Row
    for flag in ("foreign_keys", "recursive_triggers"):
        db.execute("PRAGMA " + flag + "=ON")
        if db.execute("PRAGMA " + flag).fetchone()[0] != 1:
            db.close()
            raise RuntimeError("SQLite 连接不支持必要约束")
    return db


def _run_sql(db, script):
    # Keep the script and migration marker in one transaction. 001.sql also supports standalone use.
    buf = ""
    for line in script.splitlines(True):
        if line.strip().upper() in ("BEGIN IMMEDIATE;", "COMMIT;") or line.startswith(
            "PRAGMA "
        ):
            continue
        buf += line
        if sqlite3.complete_statement(buf):
            db.execute(buf)
            buf = ""
    if buf.strip():
        raise RuntimeError("SQL 脚本未结束")


def _ddl(db):
    return {
        r[0]: r[1]
        for r in db.execute(
            "SELECT name,sql FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%' AND sql IS NOT NULL"
        )
    }


def migrate(db):
    scripts = [("001.sql", (HERE.parent / "v2_schema/001.sql").read_text())]
    scripts.extend(
        (path.name, path.read_text())
        for path in sorted(HERE.glob("[0-9][0-9][0-9].sql"))
    )
    reference = _connect(":memory:")
    try:
        _run_sql(reference, BASE)
        initial = _ddl(db)
        if not initial:
            _run_sql(db, BASE)
        elif "v2_migrations" not in initial:
            raise RuntimeError("需要独立的工作台数据库，请先在副本中迁移")
        applied = dict(db.execute("SELECT name,checksum FROM v2_migrations"))
        if list(sorted(applied)) != [name for name, _ in scripts[: len(applied)]]:
            raise RuntimeError("迁移历史不匹配")
        for name, script in scripts:
            checksum = digest(script.encode())
            if name in applied:
                if applied[name] != checksum:
                    raise RuntimeError("迁移内容已改变 " + name)
            else:
                if _ddl(db) != _ddl(reference):
                    raise RuntimeError("迁移前结构与记录不一致")
                _run_sql(db, script)
                db.execute(
                    "INSERT INTO v2_migrations(name,checksum) VALUES(?,?)",
                    (name, checksum),
                )
            _run_sql(reference, script)
        if _ddl(db) != _ddl(reference):
            raise RuntimeError("数据库结构与迁移脚本不匹配")
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise RuntimeError("存在失效引用")
    finally:
        reference.close()


def _verifier(password, salt):
    return hashlib.scrypt(
        password.encode(), salt=salt, n=2 ** 15, r=8, p=1, maxmem=64 * 1024 * 1024
    )


def _project(row):
    return dict(dict(row), archived=bool(row["archived"]))


def access(db, user, pid, roles=()):
    row = db.execute(PROJECT_QUERY + " AND p.id=?", (user, pid)).fetchone()
    require(row, "项目不存在或已移除", 404)
    require(not roles or row["role"] in roles, "当前角色没有此操作权限", 403)
    return _project(row)


@dataclass(frozen=True)
class Command:
    db: sqlite3.Connection
    project: dict
    actor: str
    revision: int

    @property
    def pid(self):
        return self.project["id"]


class Store:
    def __init__(self, directory):
        self.root = Path(directory).expanduser().resolve()
        self.path = self.root / "workbench-v2.sqlite3"
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        if self.path.is_symlink():
            raise RuntimeError("工作库路径不能是符号链接")
        with self.tx(True) as db:
            migrate(db)
            db.execute("SELECT json_valid('{}')")
        self.path.chmod(0o600)
        # Readers can inspect consistent snapshots while another role saves.
        db = _connect(self.path)
        try:
            if db.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
                raise RuntimeError("工作目录需要支持 SQLite WAL")
        finally:
            db.close()

    @contextmanager
    def tx(self, write=False):
        db = _connect(self.path)
        try:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            db.verified_heads = {}
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def configured(self):
        with self.tx() as db:
            return bool(db.execute("SELECT 1 FROM v2_accounts LIMIT 1").fetchone())

    def create_user(self, user, password, *, first=False):
        require(
            isinstance(user, str) and re.fullmatch(r"[\w.-]{2,40}", user),
            "账号请用 2 至 40 个字母、汉字、数字或 ._-",
        )
        require(
            isinstance(password, str)
            and 10 <= len(password) <= 128
            and password.strip(),
            "密码长度为 10 至 128 个字符",
        )
        salt = secrets.token_bytes(16)
        verifier = _verifier(password, salt)
        with self.tx(True) as db:
            if first:
                require(
                    not db.execute("SELECT 1 FROM v2_accounts").fetchone(),
                    "已初始化，请直接登录",
                    409,
                )
            require(
                not db.execute(
                    "SELECT 1 FROM v2_accounts WHERE user=?", (user,)
                ).fetchone(),
                "账号已存在",
                409,
            )
            db.execute(
                "INSERT INTO v2_accounts(user,salt,verifier) VALUES(?,?,?)",
                (user, salt, verifier),
            )

    def login(self, user, password):
        require(
            isinstance(user, str)
            and isinstance(password, str)
            and len(password) <= 128,
            "账号或密码错误",
            401,
        )
        with self.tx() as db:
            row = db.execute(
                "SELECT salt,verifier FROM v2_accounts WHERE user=?", (user,)
            ).fetchone()
        got = _verifier(password, row[0] if row else b"0" * 16)
        require(row and hmac.compare_digest(got, row[1]), "账号或密码错误", 401)
        token = secrets.token_urlsafe(36)
        now = int(time.time())
        with self.tx(True) as db:
            db.execute("DELETE FROM v2_sessions WHERE expires<=?", (now,))
            db.execute(
                "INSERT INTO v2_sessions VALUES(?,?,?)",
                (digest(token), user, now + 43200),
            )
        return token

    def session(self, token):
        if not token:
            return None
        with self.tx() as db:
            row = db.execute(
                "SELECT user FROM v2_sessions WHERE token_sha256=? AND expires>?",
                (digest(token), time.time()),
            ).fetchone()
            return row[0] if row else None

    def logout(self, token):
        with self.tx(True) as db:
            db.execute("DELETE FROM v2_sessions WHERE token_sha256=?", (digest(token),))

    def projects(self, user):
        with self.tx() as db:
            return [
                _project(r)
                for r in db.execute(
                    PROJECT_QUERY + " ORDER BY p.updated_at DESC,p.name,p.id", (user,)
                )
            ]

    def create_project(self, user, body, pack):
        from .ooxml_parts import PROJECT_TEMPLATES

        key = identifier(body.get("command_id"))
        name = string(body.get("name"), "项目名", 120)
        region, stage, nature, baseline, template = [
            string(body.get(k, ""), k, 80, optional=True)
            for k in ("region", "stage", "build_type", "baseline", "template")
        ]
        if baseline:
            try:
                date.fromisoformat(baseline)
            except ValueError:
                raise Problem(422, "基准日请使用有效日期") from None
        with self.tx(True) as db:
            earlier = db.execute(
                "SELECT project_id,create_hash FROM v2_projects WHERE owner=? AND create_id=?",
                (user, key),
            ).fetchone()
            if earlier:
                require(earlier[1] == digest(body), "建项请求已变更", 409)
                return access(db, user, earlier[0])
            # Historical projects could store a free-form label. Replays above
            # keep their original semantics; new projects use versioned profiles.
            require((template or "default") in PROJECT_TEMPLATES, "请选择内置报告模板")
            pid = uid()
            db.execute(
                """INSERT INTO projects(id,name,region,industry,sub_industry,build_type,pack_id,space_id,owner_user)
                          VALUES(?,?,?,?,?,?,?,?,?)""",
                (
                    pid,
                    name,
                    region,
                    pack["title"],
                    stage,
                    nature,
                    pack["id"],
                    pid,
                    user,
                ),
            )
            db.execute("INSERT INTO v2_work VALUES(?,'v2',0)", (pid,))
            db.execute(
                "INSERT INTO v2_projects VALUES(?,?,?,0,?,?,?)",
                (pid, baseline, template or "default", user, key, digest(body)),
            )
            db.execute("INSERT INTO v2_members VALUES(?,?,'owner')", (pid, user))
            return access(db, user, pid)

    def command(self, user, pid, op, body, action: Callable, roles=WRITE):
        """The same command is either replayed verbatim or rejected, never committed twice."""
        key = identifier(body.get("command_id"))
        fingerprint = digest([user, op, body])
        with self.tx(True) as db:
            project = access(db, user, pid, roles)
            previous = db.execute(
                """SELECT c.request_sha256,r.result_json FROM v2_commands c JOIN v2_results r
                   USING(project_id,work_revision) WHERE c.project_id=? AND c.command_id=?""",
                (pid, key),
            ).fetchone()
            if previous:
                require(previous[0] == fingerprint, "重复命令内容不一致", 409)
                return json.loads(previous[1])
            require(
                project["writer"] == "v2"
                and (not project["archived"] or op == "archive"),
                "当前项目只读",
                409,
            )
            revision = project["revision"] + 1
            require(
                type(body.get("expected_revision")) is int
                and revision == body["expected_revision"] + 1,
                "项目有新修改，请对照后再保存",
                409,
                {"revision": project["revision"]},
            )
            db.execute(
                """INSERT INTO v2_commands(project_id,work_revision,command_id,request_sha256,actor)
                       VALUES(?,?,?,?,?)""",
                (pid, revision, key, fingerprint, user),
            )
            result = action(Command(db, project, user, revision))
            result = {**result, "revision": revision}
            db.execute(
                "INSERT INTO v2_results VALUES(?,?,?,?)",
                (pid, revision, op, encode(result)),
            )
            db.execute(
                "UPDATE projects SET updated_at=CURRENT_TIMESTAMP WHERE id=?", (pid,)
            )
            return result

    def members(self, user, pid):
        with self.tx() as db:
            access(db, user, pid, OWNER)
            return [
                dict(r)
                for r in db.execute(
                    "SELECT user,role FROM v2_members WHERE project_id=? ORDER BY user",
                    (pid,),
                )
            ]

    def membership(self, user, pid, body):
        def change(ctx):
            target = string(body.get("user"), "成员", 40)
            role = body.get("role")
            require(
                target != user
                and role in ("remove", "reader", "editor", "approver", "reviewer"),
                "不能修改负责人或授予此角色",
            )
            require(
                ctx.db.execute(
                    "SELECT 1 FROM v2_accounts WHERE user=?", (target,)
                ).fetchone(),
                "请先开通此账号",
            )
            if role == "remove":
                ctx.db.execute(
                    "DELETE FROM v2_members WHERE project_id=? AND user=?",
                    (pid, target),
                )
            else:
                ctx.db.execute(
                    """INSERT INTO v2_members VALUES(?,?,?) ON CONFLICT(project_id,user)
                            DO UPDATE SET role=excluded.role""",
                    (pid, target, role),
                )
            return {"user": target, "role": role}

        return self.command(user, pid, "members", body, change, OWNER)

    def archive(self, user, pid, body):
        def change(ctx):
            archived = body.get("archived")
            require(type(archived) is bool, "无法判断归档状态")
            ctx.db.execute(
                "UPDATE v2_projects SET archived=? WHERE project_id=?", (archived, pid)
            )
            return {"archived": archived}

        return self.command(user, pid, "archive", body, change, OWNER)
