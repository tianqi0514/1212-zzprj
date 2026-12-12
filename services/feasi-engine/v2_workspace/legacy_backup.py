"""Small, disposable synthetic rehearsal snapshots. No persistent key or live DB configuration."""
from __future__ import annotations

from contextlib import closing
import hmac
import json
import os
from pathlib import Path
import secrets
import sqlite3
import subprocess
import tempfile

from .storage import digest, encode, require, uid

OLD = "archive.db"
NEW = "workbench-v2.sqlite3"
FILE_ROOTS = ("assets", "templates", "exports")
FORMAT = "synthetic-rehearsal-1"


def key():
    """Independent high-entropy encryption and authentication keys for one exercise."""
    return secrets.token_bytes(64)


def _crypt(payload, secret, *, decrypt=False):
    # Authenticate both the framing and ciphertext before allowing any decryption.
    # No passphrase in argv, environment, manifest, or output.
    require(isinstance(secret, bytes) and len(secret) == 64, "演练密钥无效")
    marker = FORMAT.encode()
    if decrypt:
        tag, payload = payload[:32], payload[32:]
        require(
            hmac.compare_digest(tag, hmac.digest(secret[32:], marker + payload, "sha256")),
            "备份认证失败",
            409,
        )
    read_fd, write_fd = os.pipe()
    try:
        with os.fdopen(write_fd, "wb") as writer:
            writer.write(secret[:32].hex().encode() + b"\n")
        result = subprocess.run(
            [
                "openssl",
                "enc",
                "-aes-256-cbc",
                "-d" if decrypt else "-e",
                "-salt",
                "-pbkdf2",
                "-iter",
                "10000",
                "-md",
                "sha256",
                "-pass",
                f"fd:{read_fd}",
            ],
            input=payload,
            pass_fds=(read_fd,),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=20,
            check=True,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        require(False, "需可用的本机 OpenSSL 3 加密工具，已停止演练", 503)
    finally:
        os.close(read_fd)
    return result if decrypt else hmac.digest(secret[32:], marker + result, "sha256") + result


def _write(path, data):
    with os.fdopen(
        os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "wb"
    ) as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def read_only(path):
    require(path.is_file() and not path.is_symlink(), "未找到演练副本", 409)
    db = sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA query_only=ON")
    return closing(db)


def summary(path):
    with read_only(path) as db:
        require(
            [r[0] for r in db.execute("PRAGMA integrity_check")] == ["ok"]
            and not db.execute("PRAGMA foreign_key_check").fetchone(),
            "副本完整性检查未通过",
            409,
        )
        schema = [
            tuple(r)
            for r in db.execute(
                "SELECT name,sql FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
        tables = [
            r[0]
            for r in db.execute(
                "SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        ]
        counts = {r[0]: {"projects": 1} for r in db.execute("SELECT id FROM projects")}
        # A committed WAL change may leave the main file and row counts unchanged.
        # Include visible content in this digest, without exposing record values.
        content = {}
        for name in tables:
            quoted = '"' + name.replace('"', '""') + '"'
            content[name] = digest(
                sorted(
                    digest(repr(tuple(row)).encode())
                    for row in db.execute("SELECT * FROM " + quoted)
                )
            )
            if any(
                r[1] == "project_id"
                for r in db.execute("SELECT * FROM pragma_table_info(?)", (name,))
            ):
                for pid, count in db.execute(
                    "SELECT project_id,count(*) FROM " + quoted + " GROUP BY project_id"
                ):
                    require(pid in counts, "存在无项目归属的历史数据", 409)
                    counts[pid][name] = count
        require(db.execute("SELECT json_valid('{}')").fetchone()[0] == 1, "缺少 SQLite JSON 支持")
        return dict(
            rows=counts,
            content=digest(content),
            ddl=digest(schema),
            sqlite=sqlite3.sqlite_version,
            json=True,
        )


def _files(root):
    for name in FILE_ROOTS:
        folder = root / name
        require(not folder.is_symlink(), "演练资料不允许符号链接")
        for path in sorted(folder.rglob("*")):
            require(not path.is_symlink(), "演练资料不允许符号链接")
            if path.is_dir():
                continue
            require(path.is_file() and path.stat().st_nlink == 1, "仅接受独立的普通文件")
            yield path.relative_to(root).as_posix(), path


def _publish(src, target):
    require(not target.exists() and not target.is_symlink(), "目标目录已存在", 409)
    src.rename(target)


def backup(root: Path, target: Path, secret: bytes, *, database=OLD):
    require(database in (OLD, NEW) and root.is_dir() and not root.is_symlink(), "演练目录无效")
    require(not target.resolve().is_relative_to(root.resolve()), "备份须与演练数据分离")
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        temp = Path(temp)
        out = temp / "backup"
        out.mkdir(mode=0o700)
        copy = temp / database
        with read_only(root / database) as source, closing(sqlite3.connect(copy)) as dest:
            source.backup(dest)
        info = dict(
            **summary(copy),
            format=FORMAT,
            batch=uid(),
            database=database,
            application="v0.5-synthetic" if database == OLD else "v2-synthetic",
            files={},
        )
        for name, path in [(database, copy), *_files(root)]:
            blob = path.read_bytes()
            token = uid()
            info["files"][name] = dict(token=token, sha256=digest(blob), bytes=len(blob))
            _write(out / token, _crypt(blob, secret))
        _write(out / "manifest", _crypt(encode(info).encode(), secret))
        _publish(out, target)
    return info


def verify(root, manifest):
    database = manifest["database"]
    require(database in (OLD, NEW) and manifest["format"] == FORMAT, "备份版本不兼容")
    paths = {database: root / database, **dict(_files(root))}
    require(paths.keys() == manifest["files"].keys(), "文件清单已改变", 409)
    for name, path in paths.items():
        expected = manifest["files"][name]
        require(
            not path.is_symlink()
            and path.is_file()
            and path.stat().st_size == expected["bytes"]
            and digest(path.read_bytes()) == expected["sha256"],
            "恢复后文件内容不一致",
            409,
        )
    actual = summary(root / database)
    require(all(manifest[k] == v for k, v in actual.items()), "项目行数或结构不一致", 409)


def restore(bundle: Path, target: Path, secret: bytes):
    require(not target.exists() and not target.is_symlink(), "恢复必须使用新路径", 409)
    require(not target.resolve().is_relative_to(bundle.resolve()), "恢复路径须与备份隔离")

    def sealed(token):
        path = bundle / token
        require(path.parent == bundle and not path.is_symlink() and path.is_file(), "备份不完整", 409)
        return _crypt(path.read_bytes(), secret, decrypt=True)

    info = json.loads(sealed("manifest"))
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        out = Path(tmp) / "copy"
        out.mkdir(mode=0o700)
        for name, record in info["files"].items():
            path = Path(name)
            require(
                not path.is_absolute()
                and ".." not in path.parts
                and (name in (OLD, NEW) or path.parts[0] in FILE_ROOTS),
                "备份目录无效",
                409,
            )
            (out / path).parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            _write(out / path, sealed(record["token"]))
        verify(out, info)
        _publish(out, target)
    return info
