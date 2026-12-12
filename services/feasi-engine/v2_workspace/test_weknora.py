"""Local synthetic sidecar only. No WeKnora deployment or production benchmark."""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest

from . import assets, library, weknora
from .storage import Store, digest, encode, uid


class LoopbackTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.store = Store(root / "work")
        self.actor = "synthetic-reader"
        self.store.create_user(self.actor, uid(), first=True)
        self.pid = self.store.create_project(
            self.actor, dict(name="合成检索", command_id=uid()), dict(id="edu-school", title="合成学校")
        )["id"]
        original = "本地命中\n本地映射锚点".encode()
        sid = assets.ingest(
            self.store,
            self.actor,
            self.pid,
            dict(kind="standard", expected_revision=0, command_id=uid()),
            "隔离标准.txt",
            original,
        )["source_id"]
        self.file = root / "policy.json"
        self.manifest = dict(
            tenant_id="test-space",
            project_id=self.pid,
            release_id="1",
            principals=[self.actor],
            kb_id="kb-example",
            policy_revision="r1",
            topics=[
                dict(
                    id="t1",
                    query="本地命中",
                    public_query="经审通用主题",
                    kind="standard",
                    bindings=[
                        dict(
                            knowledge_id="item",
                            chunk_id="chunk",
                            content_sha256=digest("合成脱敏片段".encode()),
                            asset_ref=sid + ":a2",
                            source_sha256=digest(original),
                        )
                    ],
                )
            ],
        )
        self.persist()
        self.sent = []
        self.reply = 200
        self.after = None
        self.delay = 0
        row = dict(
            knowledge_id="item",
            id="chunk",
            content="合成脱敏片段",
            knowledge_base_id="kb-example",
            approved=True,
            external="untrusted",
        )
        self.result = encode(dict(success=True, data=[row, row])).encode()
        fixture = self
        api_key = uid()

        class Local(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                fixture.sent.append((self.path, data, self.headers.get("X-API-Key") == api_key))
                if fixture.after:
                    fixture.after()
                time.sleep(fixture.delay)
                try:
                    self.send_response(fixture.reply)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(fixture.result)))
                    if fixture.reply == 302:
                        self.send_header("Location", "/redirect")
                    self.end_headers()
                    self.wfile.write(fixture.result)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Local)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.settings = {
            "FEASI_WEKNORA_ENABLED": "1",
            "FEASI_WEKNORA_ORIGIN": f"http://127.0.0.1:{server.server_port}",
            "FEASI_WEKNORA_API_KEY": api_key,
            "FEASI_WEKNORA_MANIFEST": str(self.file),
        }

    def persist(self):
        self.file.write_text(encode(self.manifest), encoding="utf8")
        self.file.chmod(0o600)

    def ask(self, **extra):
        body = {"query": "本地命中", **extra}
        side = weknora.sidecar(self.actor, self.pid, body, settings=self.settings, allow_loopback=True)
        return library.query(self.store, self.actor, self.pid, body, sidecar=side)

    def test_explicit_opt_in_and_exact_public_topic_only(self):
        cfg = self.settings
        self.assertIsNone(weknora.sidecar(self.actor, self.pid, {"query": "本地命中"}, settings=cfg))
        cfg.pop("FEASI_WEKNORA_ENABLED")
        self.assertEqual(self.ask()["sidecar"], "disabled")
        cfg["FEASI_WEKNORA_ENABLED"] = "1"
        self.assertEqual(self.ask(query="项目私有内容")["sidecar"], "disabled")
        self.assertFalse(self.sent)
        result = self.ask(knowledge_ids=["client-injected"], endpoint="not-used")
        self.assertEqual(result["sidecar"], "ok")
        self.assertEqual([r["anchor_id"] for r in result["results"]], ["a1", "a2"])
        self.assertFalse(result["results"][1]["citable"])
        self.assertEqual(result["results"][1]["excerpt"], "本地映射锚点")
        self.assertNotIn("合成脱敏片段", encode(result))
        path, payload, authenticated = self.sent[0]
        self.assertTrue(authenticated)
        self.assertEqual(path, "/api/v1/knowledge-bases/kb-example/hybrid-search?resource_urls=handle")
        self.assertEqual(
            payload,
            dict(knowledge_ids=["item"], skip_context_enrichment=True, match_count=5, query_text="经审通用主题"),
        )

    def test_manifest_revocation_while_query_is_running(self):
        def revoke():
            self.manifest["principals"] = []
            self.persist()

        self.after = revoke
        self.assertEqual(self.ask()["sidecar"], "authorization_changed")
        self.assertEqual(self.ask(scope="common")["total"], 1)
        self.assertEqual(len(self.sent), 1)

    def test_wrong_scope_missing_mapping_old_release_unreadable_configuration(self):
        original = deepcopy(self.manifest)
        for patch in (dict(project_id=uid()), dict(release_id="0"), dict(principals=[]), dict(topics=[])):
            self.manifest = {**original, **patch}
            self.persist()
            self.assertEqual(self.ask()["total"], 1)
        self.manifest = original
        self.manifest["topics"][0]["bindings"][0]["source_sha256"] = "0" * 64
        self.persist()
        self.assertEqual(self.ask()["sidecar"], "denied")
        self.file.write_text("invalid")
        self.assertEqual(self.ask()["total"], 1)
        self.assertEqual(self.sent, [])

    def test_no_redirect_no_oversized_reply_and_no_retry(self):
        for code in [302, 429, 503]:
            self.reply = code
            self.assertEqual(self.ask()["total"], 1)
        self.reply = 200
        self.result = b"x" * (256 * 1024 + 1)
        self.assertNotEqual(self.ask()["sidecar"], "ok")
        self.assertEqual(len(self.sent), 4)

    def test_deadline_returns_only_exact_local_hits(self):
        self.delay = 1.4
        start = time.monotonic()
        result = self.ask()
        self.assertLess(time.monotonic() - start, 1.25)
        self.assertEqual((result["sidecar"], result["total"]), ("timeout", 1))

    def test_failure_budget_stops_requests(self):
        self.reply = 503
        for _ in range(6):
            self.assertEqual(self.ask()["total"], 1)
        self.assertEqual(len(self.sent), 5)


class EvaluationContract(unittest.TestCase):
    def sample(self):
        cases = []
        for group, n in weknora.COUNTS.items():
            for i in range(n):
                expected = ["doc:a1"] if group in ("exact", "semantic") else []
                cases.append(
                    dict(
                        id=f"{group}_{i}",
                        group=group,
                        question=f"合成样本结构校验 {group} {i}",
                        expected=expected,
                        allowed=["doc:a1"],
                        required=expected,
                        threat=("cross_scope", "revoked", "stale", "forged")[i % 4]
                        if group == "negative"
                        else "",
                    )
                )
        return dict(
            release="fixture",
            corpus_sha256="1" * 64,
            policy_sha256="2" * 64,
            embedding="fixture-model",
            reviewers=["sample-a", "sample-b"],
            cases=cases,
        )

    def test_counts_judges_and_frozen_versions(self):
        data = self.sample()
        self.assertEqual(
            Counter(r["group"] for r in data["cases"]),
            {"exact": 40, "semantic": 60, "unanswerable": 20, "negative": 30},
        )
        self.assertEqual(weknora.evaluate(data)["state"], "pending")
        for changed in (
            dict(reviewers=["same", "same"]),
            dict(cases=data["cases"][:-1]),
            dict(corpus_sha256=""),
        ):
            with self.assertRaises(ValueError):
                weknora.evaluate({**data, **changed})
        data["cases"][1]["id"] = data["cases"][0]["id"]
        with self.assertRaises(ValueError):
            weknora.evaluate(data)

    def test_synthetic_scoring_contract_catches_unsafe_result_and_unavailable_service(self):
        suite = self.sample()
        with self.assertRaises(ValueError):
            weknora.evaluate(suite, {"suite_sha256": "0" * 64, "runs": {}})
        rows = [
            dict(
                id=c["id"],
                ranked=c["expected"].copy(),
                formal=[],
                affirmative=False,
                latency_ms=10,
                manual_seconds=2,
                status="ok" if c["expected"] else "empty",
            )
            for c in suite["cases"]
        ]
        payload = dict(suite_sha256=digest(suite), runs={k: deepcopy(rows) for k in "ABC"})
        result = weknora.evaluate(suite, payload)
        self.assertFalse(result["meets_quality_gate"])
        payload["runs"]["C"][-1]["formal"] = ["forged:a1"]
        self.assertGreater(weknora.evaluate(suite, payload)["profiles"]["C"]["wrong_citations"], 0)
        payload["runs"]["C"][0]["status"] = "timeout"
        self.assertEqual(weknora.evaluate(suite, payload)["state"], "pending")
        self.assertNotIn("profiles", weknora.evaluate(suite, payload))
