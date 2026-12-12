"""Loopback HTTP tests, including a real restart against one isolated database."""
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import quote
from copy import deepcopy
import json
import unittest

from .httpd import Server
from .storage import Store, uid, encode


class Live(unittest.TestCase):
    def start(self):
        self.store = Store(self.home)
        self.server = Server(self.store)
        self.thread = Thread(
            target=self.server.serve_forever, args=(0.02,), daemon=True
        )
        self.thread.start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)

    def request(
        self, route, body=None, status=200, *, method=None, cookie=None, headers=None
    ):
        connection = HTTPConnection("127.0.0.1", self.server.server_port, timeout=8)
        path = "/v2/" + (route[1:] if route.startswith("/") else self.base + route)
        h = {
            "Content-Type": "application/json",
            "X-Workbench": "v2",
            "Cookie": self.cookie if cookie is None else cookie,
            **(headers or {}),
        }
        data = (
            body if isinstance(body, bytes) or body is None else encode(body).encode()
        )
        connection.request(
            method or ("POST" if body is not None else "GET"), path, data, h
        )
        response = connection.getresponse()
        received = response.read()
        connection.close()
        if new := response.headers.get("Set-Cookie"):
            self.assertIn("HttpOnly", new)
            self.cookie = new.split(";")[0]
        if response.headers.get_content_type() == "application/json":
            received = json.loads(received)
        self.assertEqual(response.status, status, (route, str(received)[:240]))
        return received

    def setUp(self):
        home = TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = Path(home.name)
        self.cookie = ""
        self.start()
        self.addCleanup(self.stop)
        self.password = uid()
        self.assertTrue(self.request("/session")["setup"])
        self.request("/setup", dict(user="writer", password=self.password))
        project = self.request(
            "/projects", dict(name="合成项目", pack_id="edu-school", command_id=uid()), 201
        )
        self.base = "projects/" + project["id"] + "/"

    def upload(self, name, text, revision, status=200):
        return self.request(
            "sources",
            text.encode(),
            status,
            headers={
                "X-File-Name": quote(name),
                "X-Expected-Revision": str(revision),
                "X-Command-Id": uid(),
            },
        )

    def propose(self, revision, changes):
        data = dict(changes=changes, expected_revision=revision)
        result = self.request("simulations", data)
        return (
            dict(
                **data,
                command_id=uid(),
                note="合成材料经办人核对",
                expires=result["expires"],
                preview=result["preview"],
            ),
            result,
        )

    def test_seeded_installation_cannot_enable_model_or_supplemental_lookup(self):
        from unittest.mock import patch
        (self.home / "synthetic-v2.json").write_text('{"synthetic":true}')
        with self.assertRaises(ValueError):
            Server(self.store, models=True)
        self.stop()
        self.start()
        with patch("v2_workspace.weknora.sidecar", side_effect=AssertionError("未授权查询")) as call:
            self.assertEqual(self.request("library", {"query": "隔离"})["sidecar"], "disabled")
            call.assert_not_called()

    def test_private_and_role_changes(self):
        self.request("workspace", status=401, cookie="")
        self.request("workspace", status=401, headers={"X-Expected-User": "previous"})
        self.request("/logout", {}, 403, headers={"Origin": "http://foreign.invalid"})
        self.request("/logout", {}, 403, headers={"X-Workbench": ""})
        self.request("/session", status=403, headers={"Host": "foreign.invalid"})
        file = self.upload("任务书.txt", "办学规模36班", 0)
        path = "sources/" + file["source_id"] + "/file"
        self.assertEqual(self.request(path), "办学规模36班".encode())
        self.store.create_user("other", self.password)
        owner = self.cookie
        self.request("/login", dict(user="other", password=self.password), cookie="")
        other = self.cookie
        self.assertFalse(self.request("/projects")["projects"])
        theirs = self.request(
            "/projects", dict(pack_id="demo-park", name="第二项目", command_id=uid()), 201
        )
        for route in ("workspace", "history", path, path[:-5], "members"):
            self.request(route, status=404)
        self.request("/projects/" + theirs["id"] + "/" + path, status=404)
        self.request(
            "members",
            dict(user="other", role="reader", command_id=uid(), expected_revision=1),
            cookie=owner,
        )
        self.assertEqual(self.request(path), "办学规模36班".encode())
        self.upload("恶意越权.txt", "办学规模48班", 2, 403)
        self.request(
            "locks/classes",
            dict(
                actor="writer",
                role="owner",
                locked=True,
                command_id=uid(),
                expected_revision=2,
            ),
            403,
        )
        self.request(
            "members",
            dict(user="other", role="remove", command_id=uid(), expected_revision=2),
            cookie=owner,
        )
        self.request(path, status=404)
        self.request("/logout", {})
        self.request("/projects", status=401, cookie=other)

    def test_conflict_to_document_and_restart(self):
        name = "学校任务书.txt"
        original = "项目合成材料\n办学规模36班"
        source = self.upload(name, original, 0)["source_id"]
        self.upload("比选意见.txt", "办学规模48班", 1)
        before = self.request("workspace")
        self.assertIsNone(before["draft"])
        self.assertEqual(before["facts"]["classes"]["state"], "conflict")
        self.assertIsNone(before["working"]["values"]["classes"])
        ids = {c["value"]: c["candidate_id"] for c in before["candidates"]}
        self.assertEqual(set(ids), {36, 48})
        body, trial = self.propose(
            2,
            [dict(field="classes", candidate_id=ids[36])]
            + [
                dict(field=k, value=v)
                for k, v in dict(size=50, area=28000, land=32000, price=5500).items()
            ],
        )
        self.assertEqual(before, self.request("workspace"))
        values = trial["after"]["values"]
        self.assertEqual(
            (values["seats"], values["per"], values["cost"]), (1800, 15.56, 15400)
        )
        self.request("ledgers", {**body, "expires": 0}, 410)
        self.request("ledgers", {**body, "changes": []}, 409)
        self.assertEqual(self.request("ledgers", body), self.request("ledgers", body))
        saved = self.request("workspace")
        self.assertTrue(saved["current"])
        draft = saved["draft"]
        section = next(s for s in draft["sections"] if s["id"] == "sec.03")
        content = deepcopy(section["content"])
        proof = next(
            node["attrs"]
            for b in content["content"]
            for node in b["content"]
            if node["type"] == "source"
        )
        self.assertEqual(proof["sourceId"], source)
        content["content"].append(
            {"type": "paragraph", "content": [{"type": "text", "text": "保留总工手改意见。"}]}
        )
        patch = dict(
            draft_version=draft["version"],
            command_id=uid(),
            expected_revision=3,
            content=content,
        )
        self.request("documents/main/sections/sec.03", patch, method="PATCH")
        self.request(
            "documents/main/sections/sec.03",
            {**patch, "command_id": uid()},
            409,
            method="PATCH",
        )
        self.request("cursor", dict(section="sec.03", offset=4))
        self.request(
            "contracts",
            dict(
                expected_revision=4,
                command_id=uid(),
                ledger_sha256=saved["ledger"]["sha256"],
            ),
        )
        self.assertTrue(self.request("workspace")["confirmed"])
        self.stop()
        self.start()
        reopened = self.request("workspace")
        self.assertEqual(reopened["cursor"]["offset"], 4)
        self.assertIn("保留总工", encode(reopened["draft"]))
        self.assertIn("36班", encode(self.request("sources/" + source)))
        self.assertEqual(original.encode(), self.request("sources/" + source + "/file"))
        body, trial = self.propose(5, [dict(field="classes", candidate_id=ids[48])])
        self.assertEqual(reopened, self.request("workspace"))
        values = trial["after"]["values"]
        self.assertEqual(
            (values["seats"], values["per"], values["cost"]), (2400, 11.67, 15400)
        )
        self.assertNotIn("cost", trial["changed"])
        self.assertEqual(self.request("ledgers", body)["version"], 2)
        self.assertEqual(self.request("ledgers", body)["version"], 2)
        updated = self.request("workspace")
        self.assertFalse(updated["confirmed"])
        self.assertIn("保留总工", encode(updated["draft"]))
        self.assertEqual(self.request("ledgers/1")["facts"]["classes"]["value"], 36)
        self.assertEqual(
            self.request("drafts/1"), draft,
        )
        self.assertEqual(len(self.request("history")["versions"]), 2)
        change, trial = self.propose(6, [dict(field="price", value=5600)])
        self.assertEqual(trial["after"]["values"]["cost"], 15680)
        self.request("ledgers", change)
        self.assertEqual(
            self.request("workspace")["ledger"]["calculation"]["values"]["cost"], 15680
        )

    def test_locks_and_assumptions(self):
        self.request(
            "locks/price", dict(locked=True, command_id=uid(), expected_revision=0)
        )
        changes = [dict(field="price", state="assumed", value=5500)]
        self.request("simulations", dict(changes=changes, expected_revision=1), 409)
        self.request(
            "locks/price", dict(locked=False, command_id=uid(), expected_revision=1)
        )
        decision, trial = self.propose(2, changes)
        self.assertEqual(trial["after"]["assumptions"], ["price"])
        self.request("decisions", decision)
        self.assertIsNone(self.request("workspace")["ledger"])
        publish, _ = self.propose(3, [])
        self.request("ledgers", publish)
        clear, _ = self.propose(4, [dict(field="price", state="missing")])
        self.request("ledgers", clear)
        self.assertIsNone(self.request("workspace")["facts"]["price"]["value"])
        for invalid in (0, -1, 1.5, "36", None, True):
            self.request(
                "simulations",
                dict(
                    changes=[dict(field="classes", value=invalid)], expected_revision=5
                ),
                422,
            )

    def test_worker_audit_download_and_feedback(self):
        from .test_ooxml import feedback_fixture, WATERMARK
        from .artifacts import _record
        from io import BytesIO
        from zipfile import ZipFile
        from time import monotonic, sleep

        body, _ = self.propose(
            0,
            [
                dict(field=k, value=v)
                for k, v in dict(
                    classes=36, size=50, area=28000, price=5500, land=32000
                ).items()
            ],
        )
        result = self.request("ledgers", body)
        self.request(
            "contracts",
            dict(expected_revision=1, command_id=uid(), ledger_sha256=result["sha256"]),
        )
        task = self.request(
            "jobs",
            dict(expected_revision=2, command_id=uid(), kind="check", scope="full"),
            202,
        )
        uri = "jobs/" + task["job_id"]
        deadline = monotonic() + 15
        while monotonic() < deadline:
            state = self.request(uri)
            if state["status"] not in ("queued", "running"):
                break
            sleep(0.05)
        self.assertEqual(state["status"], "blocked")
        self.assertTrue(
            any(
                t["status"] == "blocked" and not t["recalculated"]
                for t in state["tasks"]
            )
        )
        for i, sid in enumerate(("sec.02", "sec.09")):
            self.request(
                "documents/main/sections/" + sid,
                dict(
                    expected_revision=3 + i,
                    command_id=uid(),
                    draft_version=i + 1,
                    content={
                        "type": "doc",
                        "content": [
                            {
                                "type": "paragraph",
                                "content": [{"type": "text", "text": "合成资料仅用于联调。"}],
                            }
                        ],
                    },
                ),
                method="PATCH",
            )
        task = self.request(
            "jobs",
            dict(expected_revision=5, command_id=uid(), kind="check", scope="full"),
            202,
        )
        uri = "jobs/" + task["job_id"]
        deadline = monotonic() + 15
        while monotonic() < deadline:
            state = self.request(uri)
            if state["status"] not in ("queued", "running"):
                break
            sleep(0.05)
        self.assertEqual(
            state["status"],
            "completed",
            [(t["section_id"], t["error"]) for t in state["tasks"] if t["error"]],
        )
        self.assertEqual({t["wave"] for t in state["tasks"]}, {1, 2, 3})
        self.assertEqual(
            [],
            self.request(uri + "/events?after=" + str(state["events"][-1]["seq"]))[
                "events"
            ],
        )
        data = self.request("workspace")
        self.assertEqual(self.request("audit"), data["audit"])
        stamp = dict(
            expected_revision=6,
            command_id=uid(),
            draft_sha256=data["draft"]["sha256"],
            audit_sha256=data["audit"]["sha256"],
        )
        self.request("exports", dict(**stamp, kind="final"), 409)
        made = self.request("exports", dict(**stamp, kind="review"), 201)
        eid = made["export_id"]
        file = self.request("exports/" + eid + "/file")
        with ZipFile(BytesIO(file)) as z:
            self.assertIn(WATERMARK, z.read("word/document.xml").decode())
        with self.store.tx() as db:
            _, mapping = _record(db, data["project"]["id"], eid)
        contents = feedback_fixture(file, mapping)
        for rev, n in [(7, 4), (8, 0)]:
            received = self.request(
                "exports/" + eid + "/feedback",
                contents,
                headers={"X-Expected-Revision": str(rev), "X-Command-Id": uid()},
            )
            self.assertEqual(received["added"], n)
        updated = self.request("workspace")
        self.assertEqual(updated["audit"]["pending"], 4)
        self.assertEqual(updated["draft"], data["draft"])
        located = next(
            f for f in updated["feedback"] if f["status"] == "located" and f["block"]
        )
        self.request(
            "feedback",
            dict(
                expected_revision=9,
                command_id=uid(),
                decision="resolved",
                note="已核原文",
                block_id=located["block"],
                fingerprint=located["fingerprint"],
                draft_sha256=updated["draft"]["sha256"],
            ),
        )
        self.assertEqual(self.request("workspace")["audit"]["pending"], 3)
