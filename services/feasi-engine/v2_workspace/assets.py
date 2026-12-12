"""Project-scoped immutable source versions. Read helpers require an authorized DB transaction."""
from __future__ import annotations

from collections import defaultdict
from contextlib import contextmanager
import json
import os
import re
import stat
import unicodedata

from .intake import MAX_BYTES, parse_source, validate_source
from .storage import (
    Command,
    Problem,
    Store,
    WRITE,
    access,
    digest,
    encode,
    identifier,
    require,
    string,
    uid,
)

EXTRACTOR = "intake-1"
_ASSET = """SELECT a.source_id, a.name, a.version, s.origin_kind kind, a.size,
                   a.warnings, s.source_sha256 sha256
              FROM v2_assets a JOIN v2_sources s USING(project_id,source_id)
             WHERE a.project_id=?"""


def catalog(db, pid) -> list[dict]:
    """Name/version order is explicit. Superseded revisions remain downloadable for audit."""
    rows = db.execute(_ASSET + " ORDER BY a.work_revision DESC", (pid,))
    return [dict(row, warnings=json.loads(row["warnings"])) for row in rows]


def is_current(db, pid, source_id) -> bool:
    return bool(
        db.execute(
            """SELECT 1 FROM v2_assets a
        WHERE project_id=? AND source_id=? AND NOT EXISTS (
           SELECT 1 FROM v2_assets b WHERE b.project_id=a.project_id
           AND b.name=a.name AND b.version>a.version)""",
            (pid, source_id),
        ).fetchone()
    )


def anchors(db, pid, source_id) -> list[dict]:
    rows = db.execute(
        """SELECT content FROM v2_anchors WHERE project_id=? AND source_id=?
                         ORDER BY CAST(substr(anchor_id,2) AS INTEGER),anchor_id""",
        (pid, source_id),
    )
    result = [json.loads(row[0]) for row in rows]
    require(result, "材料不存在", 404)
    for row in result:
        require(row["text_sha256"] == digest(row["text"].encode()), "摘录摘要与归档记录不一致", 409)
    return result


def candidates(db, pid) -> list[dict]:
    rows = db.execute(
        """SELECT c.source_id, c.fact_key, c.candidate_id, c.value_json,
                       c.unit, c.locator, c.quote_sha256
                  FROM v2_candidates c JOIN v2_assets a USING(project_id,source_id)
                 WHERE c.project_id=? ORDER BY a.work_revision DESC,
                    CAST(substr(json_extract(c.locator,'$.anchor_id'),2) AS INTEGER),
                    json_extract(c.locator,'$.start'),c.candidate_id""",
        (pid,),
    )
    result = []
    for row in rows:
        where = json.loads(row["locator"])
        require(row["quote_sha256"] == digest(where["raw"].encode()), "候选引句与原件不一致", 409)
        result.append(
            dict(
                where,
                source_id=row["source_id"],
                field=row["fact_key"],
                candidate_id=row["candidate_id"],
                value=json.loads(row["value_json"]),
                unit=row["unit"],
            )
        )
    return result


@contextmanager
def _folder(store, pid, create=False):
    """Use directory handles so an untrusted name never becomes a filesystem path."""
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
    fd = os.open(store.root, flags)
    try:
        for name in ("assets", identifier(pid)):
            if create:
                try:
                    os.mkdir(name, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            child = os.open(name, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def _read(folder, sha, size) -> bytes:
    require(re.fullmatch("[0-9a-f]{64}", sha) and 0 < size <= MAX_BYTES, "归档记录无效", 409)
    fd = os.open(sha, os.O_NOFOLLOW | os.O_RDONLY | os.O_NONBLOCK, dir_fd=folder)
    with os.fdopen(fd, "rb") as src:
        info = os.fstat(src.fileno())
        require(
            stat.S_ISREG(info.st_mode) and info.st_size == size, "原件大小与归档记录不一致", 409
        )
        data = src.read(size + 1)
    require(digest(data) == sha, "原件摘要与归档记录不一致", 409)
    return data


def download(store: Store, user, pid, source_id) -> tuple[str, bytes]:
    with store.tx() as db:
        access(db, user, pid)
        asset = db.execute(_ASSET + " AND a.source_id=?", (pid, source_id)).fetchone()
        require(asset, "材料不存在", 404)
        try:
            with _folder(store, pid) as folder:
                return asset["name"], _read(folder, asset["sha256"], asset["size"])
        except OSError:
            raise Problem(409, "原件缺失或无法读取，请从受控备份恢复") from None


def _save(store, pid, sha, data):
    """Write once under the writer lock. Readers can only resolve a committed manifest."""
    with _folder(store, pid, True) as folder:
        try:
            fd = os.open(
                sha,
                os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW,
                0o600,
                dir_fd=folder,
            )
        except FileExistsError:
            _read(folder, sha, len(data))
            return False
        try:
            with os.fdopen(fd, "wb") as dest:
                dest.write(data)
                dest.flush()
                os.fsync(dest.fileno())
            os.fsync(folder)
        except BaseException:
            os.unlink(sha, dir_fd=folder)
            raise
        return True


def _cleanup(store, pid, sha):
    # A different writer may already have adopted a fully written blob after rollback.
    with store.tx(True) as db:
        if not db.execute(_ASSET + " AND s.source_sha256=?", (pid, sha)).fetchone():
            with _folder(store, pid) as folder:
                os.unlink(sha, dir_fd=folder)


def _record_decisions(ctx: Command, old_source, proposed):
    """Never auto-select. Superseding even an equal value invalidates the former source binding."""
    db, pid = ctx.db, ctx.pid
    previous = {
        row["fact_key"]: row
        for row in db.execute(
            """
        SELECT d.*, c.source_id, c.value_json, c.unit
          FROM v2_fact_decisions d LEFT JOIN v2_candidates c USING(project_id,fact_key,candidate_id)
         WHERE d.project_id=? AND d.work_revision=(
           SELECT max(work_revision) FROM v2_fact_decisions other
           WHERE other.project_id=d.project_id AND other.fact_key=d.fact_key)""",
            (pid,),
        )
    }
    affected = set(proposed)
    if old_source:
        affected.update(k for k, v in previous.items() if v["source_id"] == old_source)
    for key in sorted(affected):
        prior = previous.get(key)
        new = proposed.get(key, {})
        dispute = set()
        if prior and prior["candidate_id"]:
            different = any(
                v != (json.loads(prior["value_json"]), prior["unit"])
                for v in new.values()
            )
            if not different and (not old_source or prior["source_id"] != old_source):
                continue
            state = "conflict" if different else "missing"
            note = "新资料与已采用值不同，请裁定" if different else "原依据已换版，请核对新版原件"
            dispute.update([prior["candidate_id"], *new])
        elif prior and prior["state"] == "conflict":
            state, note = "conflict", "已有冲突尚未裁定，请一并核对新增候选"
            dispute.update(
                r[0]
                for r in db.execute(
                    """SELECT candidate_id FROM v2_disputes
                    WHERE project_id=? AND fact_key=? AND work_revision=?""",
                    (pid, key, prior["work_revision"]),
                )
            )
            dispute.update(new)
        else:
            state, note = "missing", "尚未采用候选值"
            active = db.execute(
                """SELECT c.candidate_id,c.value_json,c.unit
                FROM v2_candidates c JOIN v2_assets a USING(project_id,source_id)
                WHERE c.project_id=? AND c.fact_key=? AND c.extractor_version!='xlsx-exact-v1' AND NOT EXISTS (
                    SELECT 1 FROM v2_assets b WHERE b.project_id=a.project_id AND b.name=a.name
                    AND b.version>a.version)""",
                (pid, key),
            ).fetchall()
            if len({(json.loads(r["value_json"]), r["unit"]) for r in active}) > 1:
                dispute.update(r["candidate_id"] for r in active)
                state, note = "conflict", "存在不同候选值，尚未裁定"
        db.execute(
            """INSERT INTO v2_fact_decisions
            (project_id,fact_key,work_revision,state,candidate_id,note) VALUES(?,?,?,?,NULL,?)""",
            (pid, key, ctx.revision, state, note),
        )
        db.executemany(
            "INSERT INTO v2_disputes VALUES(?,?,?,?)",
            ((pid, key, ctx.revision, cid) for cid in sorted(dispute)),
        )


def _register(ctx, source_id, name, sha, kind, size, parsed):
    db, pid = ctx.db, ctx.pid
    prior = db.execute(
        _ASSET + " AND a.name=? ORDER BY a.version DESC LIMIT 1", (pid, name)
    ).fetchone()
    require(not prior or prior["kind"] == kind, "同名材料类型不同，请换名后上传", 409)
    version = prior["version"] + 1 if prior else 1
    db.execute(
        "INSERT INTO v2_sources VALUES(?,?,?,?,?)", (pid, source_id, kind, name, sha)
    )
    db.execute(
        "INSERT INTO v2_assets VALUES(?,?,?,?,?,?,?)",
        (pid, source_id, name, version, ctx.revision, encode(parsed["warnings"]), size),
    )
    db.executemany(
        "INSERT INTO v2_anchors VALUES(?,?,?,?)",
        ((pid, source_id, a["id"], encode(a)) for a in parsed["anchors"]),
    )
    if kind != "client":
        return
    proposed = defaultdict(dict)
    for entry in parsed["candidates"]:
        key, cid = entry["field"], uid()
        loc = {
            k: v
            for k, v in entry.items()
            if k not in ("field", "value", "unit", "status", "conflict")
        }
        db.execute(
            "INSERT INTO v2_candidates VALUES(?,?,?,?,?,?,?,?,?)",
            (
                pid,
                key,
                cid,
                source_id,
                encode(loc),
                digest(entry["raw"].encode()),
                encode(entry["value"]),
                entry["unit"],
                EXTRACTOR,
            ),
        )
        proposed[key][cid] = (entry["value"], entry["unit"])
    _record_decisions(ctx, prior["source_id"] if prior else None, proposed)


class _Duplicate(Exception):
    """Roll back the provisional command and its work revision when nothing changed."""


def ingest(store: Store, user, pid, body: dict, filename: str, data: bytes) -> dict:
    with store.tx() as db:
        project = access(db, user, pid, WRITE)
        require(isinstance(body, dict), "上传参数错误")
        key = identifier(body.get("command_id"))
        kind = body.get("kind")
        require(kind in ("client", "standard", "report"), "未知资料类型")
        filename = unicodedata.normalize("NFC", string(filename, "文件名", 255))
        require(not re.search(r"[\x00-\x1f]", filename), "文件名含控制字符")
        try:
            validate_source(filename, data)
        except ValueError as e:
            raise Problem(422, str(e)) from None
        sha = digest(data)
        replay = db.execute(
            "SELECT 1 FROM v2_commands WHERE project_id=? AND command_id=?", (pid, key)
        ).fetchone()
        duplicate = db.execute(_ASSET + " AND s.source_sha256=?", (pid, sha)).fetchone()
        if not replay:
            require(
                project["writer"] == "v2" and not project["archived"], "当前项目只读", 409
            )
            require(
                type(body.get("expected_revision")) is int
                and body["expected_revision"] == project["revision"],
                "项目有新修改，请对照后再保存",
                409,
                {"revision": project["revision"]},
            )
    # File conversion is deliberately outside both the read and the write transaction.
    parsed = None
    if not replay and not duplicate:
        try:
            parsed = parse_source(
                filename, data, pack_id=project["pack_id"] if kind == "client" else ""
            )
        except ValueError as e:
            raise Problem(422, str(e)) from None
    command = {**body, "filename": filename, "sha256": sha}
    created = False

    def register(ctx):
        nonlocal created
        previous = ctx.db.execute(
            _ASSET + " AND s.source_sha256=?", (pid, sha)
        ).fetchone()
        if previous:
            aliases = {"jpeg": "jpg", "md": "txt", "tiff": "tif"}
            incoming = filename.rsplit(".", 1)[-1].lower()
            stored = previous["name"].rsplit(".", 1)[-1].lower()
            require(
                aliases.get(incoming, incoming) == aliases.get(stored, stored),
                "与已归档原件的文件类型不同",
            )
            require(previous["kind"] == kind, "相同原件已按另一资料类型归档", 409)
            with _folder(store, pid) as folder:
                _read(folder, sha, len(data))
            raise _Duplicate(
                {
                    "revision": ctx.revision - 1,
                    "source_id": previous["source_id"],
                    "duplicate": True,
                }
            )
        require(parsed is not None, "上传状态已改变，请刷新后重试", 409)
        source_id = uid()
        _register(ctx, source_id, filename, sha, kind, len(data), parsed)
        created = _save(store, pid, sha, data)
        return {"source_id": source_id, "duplicate": False}

    try:
        return store.command(user, pid, "upload", command, register)
    except _Duplicate as same:
        return same.args[0]
    except BaseException as error:
        if created:
            _cleanup(store, pid, sha)
        if isinstance(error, OSError):
            raise Problem(503, "原件存储不可用，请检查目录和磁盘空间") from None
        raise
