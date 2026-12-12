"""Synthetic K01 file formats and local ranking. This is not a quality benchmark."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from . import knowledge_batch as batch, test_weknora, weknora
from .storage import digest, encode


class OfflineBatch(unittest.TestCase):
    def setUp(self):
        suite = self.suite = test_weknora.EvaluationContract().sample()

        def document(sid, text):
            return dict(
                source_id=sid,
                kind="standard",
                name=f"{sid}.txt",
                edition="v1",
                anchors=[dict(id="a1", label="第一行", text=text, text_sha256=digest(text.encode()))],
            )

        self.corpus = dict(
            release="fixture", documents=[document("doc", "保留人工段落"), document("elsewhere", "无权访问的段落"),]
        )
        suite["cases"][0]["question"] = "保留人工"
        self.policy = dict(
            release="fixture",
            grants={c["id"]: dict(kind="standard", sources=["doc"], augment=True) for c in suite["cases"]},
        )
        self.policy["grants"]["negative_0"]["sources"] = []
        self.policy["grants"]["exact_0"]["augment"] = False
        suite.update(corpus_sha256=digest(self.corpus), policy_sha256=digest(self.policy))
        self.vectors = dict(
            suite_sha256=digest(suite),
            embedding=suite["embedding"],
            anchors={"doc:a1": [1, 1], "elsewhere:a1": [1, 0]},
            questions={
                k: [1, 0]
                for k, grant in self.policy["grants"].items()
                if grant["augment"] and grant["sources"]
            },
        )
        self.replies = dict(
            suite_sha256=digest(suite),
            rows=[dict(id=c["id"], sidecar="empty", latency_ms=1, results=[]) for c in suite["cases"]],
        )

    def collect(self):
        with patch("socket.socket.connect", side_effect=AssertionError("禁止联网")):
            return batch.collect(self.suite, self.corpus, self.policy, self.vectors, self.replies)

    def test_batch_scopes_first_and_leaves_human_assessment_blank(self):
        raw = self.collect()
        a, b, c = [raw["runs"][k] for k in "ABC"]
        self.assertEqual([len(a), len(b), len(c)], [150] * 3)
        self.assertEqual(a[0]["ranked"], ["doc:a1"])
        self.assertEqual(a[40]["ranked"], [])
        self.assertEqual(b[40]["ranked"], ["doc:a1"])
        self.assertEqual(b[120]["ranked"], [])
        self.assertIsNone(a[40]["manual_seconds"])
        self.assertIsNone(c[40]["formal"])
        self.assertIsNone(c[40]["affirmative"])
        self.assertNotIn("人工段落", encode(raw))
        self.assertNotIn("elsewhere", encode(raw))
        self.assertEqual(weknora.evaluate(self.suite, raw)["state"], "pending")

    def test_local_vectors_use_cosine_and_exclude_disallowed_anchors_before_top_five(self):
        anchors = {f"doc:a{k}": [1, k] for k in range(1, 7)}
        anchors.update({"elsewhere:a1": [1, 0], "doc:opposite": [-100, 0], "doc:zero": [0, 1]})
        model = batch.Vectors(
            {**self.vectors, "anchors": anchors},
            self.suite,
            digest(self.suite),
            self.policy["grants"],
            {"all": list(anchors)},
        )
        result = model.nearest("semantic_0", (key for key in anchors if key.startswith("doc:")))
        self.assertEqual(result, {f"doc:a{k}" for k in range(1, 6)})

    def test_reject_drift_in_acl_corpus_vectors_embeddings_or_external_run(self):
        for v in [[], [1], [0, 0], [True, 0], [float("nan"), 2]]:
            with self.subTest(v=v), self.assertRaises(ValueError):
                original = self.vectors["anchors"]["doc:a1"]
                self.vectors["anchors"]["doc:a1"] = v
                try:
                    self.collect()
                finally:
                    self.vectors["anchors"]["doc:a1"] = original
        for data, key in [
            (self.policy, "release"),
            (self.corpus, "release"),
            (self.vectors, "embedding"),
            (self.vectors, "suite_sha256"),
            (self.replies, "suite_sha256"),
        ]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                old = data[key]
                data[key] = "wrong"
                try:
                    self.collect()
                finally:
                    data[key] = old

    def test_unavailable_or_missing_channel_not_disguised_as_success(self):
        self.replies["rows"][40]["sidecar"] = "disabled"
        self.replies["rows"][41]["sidecar"] = "timeout"
        self.replies["rows"][42]["results"] = [dict(source_id="elsewhere", anchor_id="a1")]
        rows = self.collect()["runs"]["C"]
        self.assertEqual([r["status"] for r in rows[40:42]], ["disabled", "timeout"])
        self.assertEqual(rows[42]["ranked"], ["elsewhere:a1"])
        self.vectors = self.replies = None
        raw = self.collect()
        self.assertEqual(set(raw["runs"]), {"A"})
        self.assertEqual(weknora.evaluate(self.suite, raw)["state"], "pending")

    def test_cli_never_overwrites_or_exports_source_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "results.json"
            cmd = []
            for key in ["suite", "corpus", "policy", "vectors", "replies"]:
                path = Path(tmp) / (key + ".json")
                path.write_text(encode(getattr(self, key)), encoding="utf8")
                cmd.extend(["--" + key, str(path)])
            cmd.extend(["--output", str(dest)])
            with patch("builtins.print"):
                self.assertEqual(batch.main(cmd), 0)
                self.assertEqual(batch.main(cmd), 2)
            self.assertEqual(dest.stat().st_mode & 0o077, 0)
            self.assertEqual(len(json.loads(dest.read_bytes())["runs"]["B"]), 150)
            self.assertNotIn("保留人工段落", dest.read_text(encoding="utf8"))
