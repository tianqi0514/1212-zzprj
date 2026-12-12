"""DSH-only service. The local trusted proxy authenticates every Unix request."""
from __future__ import annotations

import argparse
import fcntl
import os
from pathlib import Path
import re
import signal
import socket
from socketserver import ThreadingUnixStreamServer
import stat
from urllib.parse import quote, unquote, urlsplit

from .httpd import DIST, Handler
from .jobs import JobService
from .ledgers import LedgerService
from .storage import Store, require


def _private_dir(path):
    if not path.is_absolute():
        raise ValueError("需要绝对目录路径")
    # StateDirectory= under DynamicUser may itself link into /var/lib/private.
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = path.resolve(strict=True)
    info = path.stat()
    if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise ValueError("服务目录须归运行用户所有，权限为 0700")
    return path


class DSHStore(Store):
    """Only a fresh or previously sealed SSO root may be opened."""

    def __init__(self, root):
        marker = root / ".dsh-only-v1"
        if not any(root.iterdir()):
            marker.touch(mode=0o600, exist_ok=False)
        if marker.is_symlink() or not marker.is_file():
            raise ValueError("请使用独立的全新 DSH 数据目录")
        super().__init__(root)
        with self.tx() as db:
            if (
                db.execute(
                    "SELECT 1 FROM v2_accounts WHERE salt<>X'' OR verifier<>X'' LIMIT 1"
                ).fetchone()
                or db.execute("SELECT 1 FROM v2_sessions LIMIT 1").fetchone()
            ):
                raise ValueError("DSH 目录不能包含本机账号或会话")

    def identify(self, actor):
        # Empty BLOBs cannot equal a local scrypt verifier. Registration does
        # not create a session or a role on any project.
        with self.tx() as db:
            row = db.execute(
                "SELECT salt,verifier FROM v2_accounts WHERE user=?", (actor,)
            ).fetchone()
        if row is None:
            with self.tx(True) as db:
                db.execute(
                    "INSERT INTO v2_accounts(user,salt,verifier) VALUES(?,X'',X'') "
                    "ON CONFLICT(user) DO NOTHING",
                    (actor,),
                )
                row = db.execute(
                    "SELECT salt,verifier FROM v2_accounts WHERE user=?", (actor,)
                ).fetchone()
        require(tuple(row) == (b"", b""), "不是 DSH 账号", 403)


def _actor(headers):
    names = headers.get_all("X-Feasi-Actor", [])
    require(len(names) == 1 and 1 <= len(names[0]) <= 480, "需要 DSH 身份", 401)
    raw = names[0]
    try:
        user = unquote(raw, errors="strict")
    except UnicodeDecodeError:
        user = ""
    require(
        re.fullmatch(r"[\w.@+-]{1,40}", user)
        and user not in (".", "..")
        and quote(user, safe="") == raw,
        "DSH 身份无效",
        401,
    )
    expected = headers.get_all("X-Expected-User", [])
    require(not expected or expected == [raw], "账号已更换，请重新打开项目", 401)
    return user


class DSHHandler(Handler):
    def sidecar(self, actor, pid, body):
        return None

    def dispatch(self):
        require(self.headers.get_all("Host") == ["localhost"], "代理地址无效", 403)
        if self.command in ("POST", "PATCH"):
            require(
                self.headers.get_all("Origin") == ["http://localhost"]
                and self.headers.get_all("X-Workbench") == ["v2"],
                "请在工作台内提交",
                403,
            )
        require(
            "Transfer-Encoding" not in self.headers
            and len(self.headers.get_all("Content-Length", [])) <= 1,
            "请求长度不明确",
            400,
        )
        actor = _actor(self.headers)
        # Never pass through local session dispatch or load any cookies.
        path = urlsplit(self.path).path
        require(path not in ("/v2/setup", "/v2/login", "/v2/logout"), "请通过 DSH 登录", 403)
        if self.command == "GET":
            if path in ("/", "/index.html"):
                return self.index()
            if path == "/v2/health":
                return self.reply({"ok": True})
        self.server.store.identify(actor)
        if self.command == "GET" and path == "/v2/session":
            return self.reply({"user": actor, "setup": False, "sso": True})
        return self.project_route(actor, path)


def _remove_stale(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.geteuid():
        raise ValueError("拒绝覆盖非本服务的套接字或文件")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
        probe.settimeout(1)
        try:
            probe.connect(str(path))
        except ConnectionRefusedError:
            path.unlink()
            return
    raise ValueError("套接字已在使用")


class DSHServer(ThreadingUnixStreamServer):
    """Separate listener: never construct the loopback HTTP server, even briefly."""

    def __init__(self, data, endpoint, bundle=DIST):
        root = _private_dir(Path(data))
        endpoint = Path(endpoint)
        runtime = _private_dir(endpoint.parent)
        if runtime == root or root in runtime.parents:
            raise ValueError("运行目录和数据目录必须分开")
        self.endpoint = runtime / endpoint.name
        self._signature = None
        self._lock = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(self._lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.store = DSHStore(root)
            self.ledger_service = LedgerService(self.store)
            self.bundle = bundle
            self.jobs = JobService(self.store, isolated=True)
            _remove_stale(self.endpoint)
            super().__init__(str(self.endpoint), DSHHandler, bind_and_activate=False)
        except BaseException:
            os.close(self._lock)
            raise
        try:
            self.server_bind()
            self._signature = self.endpoint.lstat()
            self.endpoint.chmod(0o600)
            self.server_activate()
            self.jobs.start()
        except BaseException:
            self.server_close()
            raise

    def get_request(self):
        sock, _ = super().get_request()
        # AF_UNIX peers usually have no address. BaseHTTPRequestHandler expects a pair.
        return sock, ("localhost", 0)

    def server_close(self):
        if self._lock is None:
            return
        try:
            super().server_close()  # Wait for active requests before stopping workers.
            self.jobs.stop()
            if self._signature is not None:
                try:
                    if os.path.samestat(self.endpoint.lstat(), self._signature):
                        self.endpoint.unlink()
                except FileNotFoundError:
                    pass
        finally:
            os.close(self._lock)
            self._lock = None


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description="DSH 工作台 Unix 服务")
    parser.add_argument("--data", required=True, type=Path)
    parser.add_argument("--socket", required=True, type=Path)
    args = parser.parse_args()
    stopping = False

    def stop(*_):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        with DSHServer(args.data, args.socket) as server:
            # shutdown() cannot safely be called from serve_forever's own thread.
            server.timeout = 0.25
            while not stopping:
                server.handle_request()
    except (OSError, ValueError, RuntimeError) as e:
        parser.error(str(e))


if __name__ == "__main__":
    main()
