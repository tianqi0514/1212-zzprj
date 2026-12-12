"""Temporary AF_UNIX integration tests, no DSH installation or network required."""
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import socket
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import time
import unittest
from urllib.parse import quote

from .dsh_server import DSHServer
from .storage import Store, Problem, uid


class UnixConnection(HTTPConnection):
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(5)
        self.sock.connect(str(self.endpoint))


class DSHTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(dir="/tmp")
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.root = self.home / "state"
        self.address = self.home / "run/service.sock"
        self.bundle = self.home / "index.html"
        self.bundle.write_text("<html><head></head><body>合成</body></html>")
        self.actor = quote("项目组+A@example.test")

    def start(self):
        self.server = DSHServer(self.root, self.address, self.bundle)
        self.thread = Thread(
            target=self.server.serve_forever, args=(0.02,), daemon=True
        )
        self.thread.start()
        self.addCleanup(self.stop)

    def stop(self):
        if self.thread.is_alive():
            self.server.shutdown()
            self.server.server_close()
            self.thread.join(2)
        self.assertFalse(self.address.exists())

    def request(
        self, path, status=200, *, who=None, body=None, method=None, headers=None
    ):
        conn = UnixConnection("localhost")
        conn.endpoint = self.address
        h = {
            "X-Feasi-Actor": who or self.actor,
            "Host": "localhost",
            "Origin": "http://localhost",
            "Content-Type": "application/json",
            "X-Workbench": "v2",
            **(headers or {}),
        }
        h = {key: val for key, val in h.items() if val is not None}
        try:
            conn.request(
                method or ("GET" if body is None else "POST"),
                path,
                None if body is None else json.dumps(body),
                h,
            )
            response = conn.getresponse()
            raw = response.read()
            self.assertEqual(response.status, status, (path, raw[:200]))
            self.assertIsNone(response.headers.get("Set-Cookie"))
            return (
                json.loads(raw)
                if response.headers.get_content_type() == "application/json"
                else raw
            )
        finally:
            conn.close()

    def test_proxy_only_and_private_socket(self):
        self.start()
        self.assertEqual(self.server.socket.family, socket.AF_UNIX)
        self.assertEqual(stat.S_IMODE(self.address.stat().st_mode), 0o600)
        self.assertIn(b'<meta name="feasi-service" content="v2">', self.request("/"))
        self.assertTrue(self.request("/v2/health")["ok"])
        self.assertIsNone(self.server.jobs.gateway)
        self.assertTrue(all(t.is_alive() for t in self.server.jobs._threads))
        for actor in (
            None,
            "",
            "a/b",
            "%FF",
            "bad%ZZ",
            "a%00b",
            "a,alice",
            "..",
            "a" * 41,
            "%2561",
            "%61",
        ):
            self.request(
                "/v2/session",
                401,
                headers={"X-Feasi-Actor": actor, "Cookie": "feasi_v2=abc"},
            )
        self.request("/v2/session", 401, headers={"x-feasi-actor": "second"})
        self.request("/v2/session", 401, headers={"X-Expected-User": "bob"})
        self.request("/v2/projects", 403, headers={"Host": "localhost:4182"})
        for entry in ("logout", "setup", "login"):
            self.request("/v2/" + entry, 403, body={"user": "admin"})
            self.request("/v2/" + entry, 403)
        for key in ("X-Workbench", "Origin"):
            for value in ("foreign", None):
                self.request("/v2/projects", 403, body={}, headers={key: value})
        self.assertFalse(self.server.store.configured())
        session = self.request(
            "/v2/session",
            headers={"Cookie": "feasi_v2=other", "X-Expected-User": self.actor},
        )
        self.assertEqual(
            session, dict(user="项目组+A@example.test", setup=False, sso=True)
        )
        with self.assertRaises(Problem):
            self.server.store.login(session["user"], "any-password")
        with self.server.store.tx() as db:
            self.assertFalse(db.execute("SELECT 1 FROM v2_sessions").fetchone())
        threads = list(self.server.jobs._threads)
        self.stop()
        self.assertFalse(any(t.is_alive() for t in threads))

    def test_authorization_survives_restart_and_account_switch(self):
        self.start()
        p = self.request(
            "/v2/projects",
            201,
            body=dict(command_id=uid(), name="合成", pack_id="edu-school"),
        )
        project = "/v2/projects/" + p["id"]
        self.assertEqual(
            self.request(project + "/workspace")["project"]["role"], "owner"
        )
        self.request(project + "/workspace", 404, who="admin")
        self.request(
            project + "/members",
            401,
            who="admin",
            body={},
            headers={"X-Expected-User": self.actor},
        )
        self.assertEqual(self.request("/v2/projects", who="admin")["projects"], [])
        self.request(
            project + "/members",
            body=dict(
                user="admin", role="reader", command_id=uid(), expected_revision=0
            ),
        )
        self.stop()
        self.start()
        self.assertEqual(
            self.request(project + "/workspace", who="admin")["project"]["role"],
            "reader",
        )
        self.request(project + "/members", 403, who="admin")
        self.assertEqual(
            self.request(project + "/library", body={"query": "合成"})["sidecar"],
            "disabled",
        )

    def test_unsafe_paths_and_local_roots_rejected(self):
        with self.assertRaises(ValueError):
            DSHServer(Path("relative"), self.address)
        self.address.parent.mkdir(mode=0o700)
        self.address.parent.chmod(0o755)
        with self.assertRaises(ValueError):
            DSHServer(self.root, self.address)
        self.address.parent.chmod(0o700)
        self.address.write_text("keep")
        with self.assertRaises(ValueError):
            DSHServer(self.root, self.address)
        self.assertEqual(self.address.read_text(), "keep")
        self.address.unlink()
        local = self.home / "local"
        Store(local).create_user("local", "local-12345")
        with self.assertRaisesRegex(ValueError, "独立"):
            DSHServer(local, self.address)
        (local / ".dsh-only-v1").touch()
        with self.assertRaisesRegex(ValueError, "本机账号"):
            DSHServer(local, self.address)
        self.assertFalse(self.address.exists())

    def test_cli_sigterm_and_stale_socket(self):
        target = self.home / "private"
        target.mkdir(mode=0o700)
        self.root.symlink_to(target, target_is_directory=True)
        self.address.parent.mkdir(mode=0o700)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as stale:
            stale.bind(str(self.address))
        sig = self.address.stat()
        process = subprocess.Popen(
            [
                sys.executable,
                "-B",
                "-m",
                "v2_workspace.dsh_server",
                "--data",
                str(self.root),
                "--socket",
                str(self.address),
            ],
            cwd=Path(__file__).resolve().parents[1],
        )
        try:
            for _ in range(200):
                self.assertIsNone(process.poll())
                if self.address.exists() and not os.path.samestat(
                    sig, self.address.stat()
                ):
                    break
                time.sleep(0.025)
            self.assertTrue(self.request("/v2/health")["ok"])
            process.terminate()
            self.assertEqual(process.wait(6), 0)
            self.assertFalse(self.address.exists())
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(5)
