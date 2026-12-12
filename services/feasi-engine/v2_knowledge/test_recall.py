"""Synthetic contract checks only. No network, project database or API keys."""
from dataclasses import replace
from hashlib import sha256
import json
import sqlite3
import unittest
from unittest.mock import Mock

from v2_knowledge import Binding, Candidate, Grant, Result, Scope, recall
from v2_knowledge.recall import MAX_RESPONSE_BYTES


def digest(value):
    return sha256(value.encode()).hexdigest()


def reply(*rows):
    return 200, json.dumps({"success": True, "data": rows}).encode()


class RecallTests(unittest.TestCase):
    def setUp(self):
        self.scope = Scope("tenant-alpha", "project-alpha", "user-alpha", "release-x")
        self.row = {
            "knowledge_base_id": "kb-a", "knowledge_id": "doc-a", "id": "chunk-1",
            "score": 0.82, "content": "合成文本，仅供索引匹配",
        }
        self.binding = Binding("doc-a", "chunk-1", digest(self.row["content"]),
                               "local-asset:v1", digest("合成原件"))
        self.grant = Grant(self.scope, "topic-7", "热源方案比较", "kb-a", "policy-1",
                           (self.binding,))
        self.resolve = Mock(return_value=self.grant)
        self.transport = Mock()
        self.transport.post.return_value = reply(self.row)

    def run_recall(self, **kwargs):
        return recall(self.scope, "topic-7", resolve=self.resolve,
                      transport=self.transport, **kwargs)

    def test_disabled_by_default(self):
        self.assertEqual(recall(self.scope, "topic-7", resolve=self.resolve), Result("disabled"))
        self.resolve.assert_not_called()

    def test_request_contract_and_only_local_references(self):
        self.transport.post.return_value = reply(
            {**self.row, "citable": True, "title": "不可信", "source_sha256": "forged"}
        )
        result = self.run_recall()
        self.transport.post.assert_called_once_with(
            "/api/v1/knowledge-bases/kb-a/hybrid-search?resource_urls=handle",
            {"query_text": "热源方案比较", "knowledge_ids": ["doc-a"],
             "match_count": 5, "skip_context_enrichment": True}, timeout_s=0.8,
        )
        self.assertEqual(self.resolve.call_count, 2)
        self.assertEqual(result, Result("ok", (Candidate("local-asset:v1", digest("合成原件")),)))
        self.assertFalse(result.candidates[0].citable)
        self.assertNotIn(self.row["content"], repr(result))

    def test_kb_omitempty_and_dedup(self):
        hit = dict(self.row)
        del hit["knowledge_base_id"]
        self.transport.post.return_value = reply(hit, hit)
        result = self.run_recall()
        self.assertEqual(result.status, "ok")
        self.assertEqual(len(result.candidates), 1)

    def test_no_authorized_scope_never_search_all(self):
        for grant in (None, replace(self.grant, bindings=()),
                      replace(self.grant, kb_id="../other"),
                      replace(self.grant, public_query=""),
                      replace(self.grant, query_id="different"),
                      replace(self.grant, bindings=(self.binding, self.binding)),
                      replace(self.grant, bindings=tuple(
                          replace(self.binding, knowledge_id=f"doc-{i}") for i in range(21)
                      ))):
            self.resolve.return_value = grant
            self.assertEqual(self.run_recall(), Result("denied"))
        self.transport.post.assert_not_called()

    def test_scope_must_match_on_all_dimensions(self):
        for field in vars(self.scope):
            other = replace(self.scope, **{field: "other"})
            self.resolve.return_value = replace(self.grant, scope=other)
            self.assertEqual(self.run_recall(), Result("denied"))
        self.transport.post.assert_not_called()

    def test_no_free_form_query_or_oversized_top_k(self):
        for count in (0, 11, True, 1.5):
            self.assertEqual(self.run_recall(match_count=count), Result("invalid_request"))
        self.assertEqual(recall(self.scope, "客户原始文本", resolve=self.resolve,
                                transport=self.transport), Result("invalid_request"))
        self.transport.post.assert_not_called()

    def test_mixed_scope_drops_entire_response(self):
        for field in ("knowledge_base_id", "knowledge_id", "id"):
            self.transport.post.return_value = reply(self.row, {**self.row, field: "other"})
            self.assertEqual(self.run_recall(), Result("scope_mismatch"))

    def test_changed_content_drops_entire_response(self):
        self.transport.post.return_value = reply(self.row, {**self.row, "content": "变更后内容"})
        self.assertEqual(self.run_recall(), Result("stale_index"))

    def test_acl_change_in_flight(self):
        for fresh in (None, replace(self.grant, policy_revision="policy-2")):
            self.resolve.side_effect = [self.grant, fresh]
            self.assertEqual(self.run_recall(), Result("authorization_changed"))

    def test_transport_failures_return_codes_only(self):
        for exc, status in ((TimeoutError("private"), "timeout"),
                            (OSError("private"), "unavailable")):
            self.transport.post.side_effect = exc
            self.assertEqual(self.run_recall(), Result(status))
        self.transport.post.side_effect = None
        for http, code in ((401, "denied"), (403, "denied"), (429, "unavailable"),
                           (503, "unavailable")):
            self.transport.post.return_value = http, b"private"
            self.assertEqual(self.run_recall(), Result(code))
        self.assertEqual(self.transport.post.call_count, 6)

    def test_bad_responses_and_empty_results(self):
        for data in (b"bad", b'{"success":false}', b'{"success":true,"data":{}}',
                     b" " * (MAX_RESPONSE_BYTES + 1), reply({})[1], reply(*[self.row] * 6)[1]):
            self.transport.post.return_value = 200, data
            self.assertEqual(self.run_recall(), Result("invalid_response"))
        self.transport.post.return_value = reply()
        self.assertEqual(self.run_recall(), Result("empty"))

    def test_local_sqlite_revocation_precedes_remote_cleanup(self):
        # Minimal host projection. These are synthetic rows, not a schema migration.
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        conn.execute("CREATE TABLE allowed (tenant, project, principal, release, asset, digest)")
        conn.execute("INSERT INTO allowed VALUES (?, ?, ?, ?, ?, ?)",
                     (*vars(self.scope).values(), self.binding.asset_ref, self.binding.source_sha256))

        def resolve(scope, query_id):
            row = conn.execute(
                "SELECT 1 FROM allowed WHERE tenant=? AND project=? AND principal=? "
                "AND release=? AND asset=? AND digest=?",
                (scope.tenant_id, scope.project_id, scope.principal_id, scope.release_id,
                 self.binding.asset_ref, self.binding.source_sha256),
            ).fetchone()
            return self.grant if row and query_id == self.grant.query_id else None

        self.resolve = resolve
        self.assertEqual(self.run_recall().status, "ok")
        conn.execute("UPDATE allowed SET digest=?", (digest("新版合成原件"),))
        self.assertEqual(self.run_recall(), Result("denied"))
        self.transport.post.assert_called_once()


if __name__ == "__main__":
    unittest.main()
