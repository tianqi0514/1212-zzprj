"""Run from services/feasi-engine with python3 -B -m unittest v2_publish.test_gate."""
import sys
import unittest
from dataclasses import replace
from pathlib import Path

if not __package__:  # Also support discovery from the repository root.
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from v2_publish.gate import (
    RULES, Block, Checks, Draft, Head, PatchBasis, Section, patch_conflicts, preflight, sha256,
)


class TestPublishGate(unittest.TestCase):
    def setUp(self):
        self.a = Block("a", 1, "paragraph", "{{ count }} 班", "36 班", False)
        self.b = Block("b", 1, "table", "{{ table }}", "人数 | 1800", False)
        ledger = sha256(b"ledger-v1")
        self.s = Section("s1", "规模", 1, ledger, "FULL", "ready", (self.a,))
        self.t = replace(self.s, section_id="s2", title="附表", blocks=(self.b,))
        self.d = Draft("prj", "doc", 7, 1, ledger, sha256(b"manifest"), (self.s, self.t))
        self.h = Head("prj", "doc", 7, self.d.digest(), 1, ledger,
                      self.d.manifest_sha256, True, ("s1", "s2"))
        self.c = Checks(self.d.digest(), RULES, True, True, 0, 0, 0)
        self.p = PatchBasis("pending", self.d.digest(), "a", 1, self.a.digest())

    def evaluate(self, sections, mode="final"):
        draft = replace(self.d, sections=sections)
        return preflight(draft, replace(self.h, draft_sha256=draft.digest()),
                         replace(self.c, draft_sha256=draft.digest()), mode=mode)

    def test_valid(self):
        result = preflight(self.d, self.h, self.c, mode="final")
        self.assertTrue(result.allowed)
        self.assertEqual(result.warnings, ())
        self.assertEqual(patch_conflicts(self.d, self.h, self.p), ())

    def test_invalid_mode(self):
        with self.assertRaises(ValueError):
            preflight(self.d, self.h, self.c, mode="preview")

    def test_review_explicitly_marks_gaps(self):
        d = replace(self.d, sections=(replace(self.s, status="empty", blocks=()),))
        head = replace(self.h, draft_sha256=d.digest())
        r = preflight(d, head, None, mode="review")
        self.assertTrue(r.allowed)
        self.assertEqual(set(r.warnings), {"EMPTY_SECTION:s1", "MISSING_SECTION:s2",
                                           "INCOMPLETE:s1", "MISSING_OR_STALE_CHECKS"})
        self.assertEqual(r.warnings, preflight(d, head, None, mode="final").blockers)

    def test_full_is_not_proof(self):
        for change, reason in [
            (dict(blocks=()), "EMPTY_SECTION:s1"),
            (dict(blocks=(replace(self.a, kind="heading"),)), "EMPTY_SECTION:s1"),
            (dict(blocks=(replace(self.a, kind="blank"),)), "BLANK:a"),
            (dict(blocks=(replace(self.a, rendered="   "),)), "EMPTY_BLOCK:a"),
            (dict(blocks=(replace(self.a, stale=True),)), "STALE_BLOCK:a"),
            (dict(maturity="CORE"), "INCOMPLETE:s1"),
            (dict(status="escalated"), "INCOMPLETE:s1"),
        ]:
            with self.subTest(reason=reason):
                self.assertIn(reason, self.evaluate((replace(self.s, **change), self.t)).blockers)

    def test_inconsistent_snapshots_never_compile(self):
        for sections in [
            (), (self.s, self.s), (self.t, self.s), (self.s, replace(self.t, blocks=(self.a,))),
            (replace(self.s, ledger_version=2), self.t),
            (replace(self.s, ledger_sha256="a" * 64), self.t),
            (replace(self.s, blocks=(replace(self.a, kind="unknown"),)), self.t),
        ]:
            with self.subTest(sections=sections):
                self.assertFalse(self.evaluate(sections, mode="review").allowed)

    def test_head_drift_never_compiles(self):
        for change in [dict(project_id="other"), dict(document_id="another"), dict(draft_version=8),
                       dict(ledger_version=2), dict(ledger_sha256="b"*64), dict(manifest_sha256="a"*64),
                       dict(required_sections=())]:
            with self.subTest(change=change):
                newer = replace(self.h, **change)
                self.assertFalse(preflight(self.d, newer, self.c, mode="review").allowed)
                self.assertTrue(patch_conflicts(self.d, newer, self.p))

    def test_same_version_new_content_invalidates_checks(self):
        for b in [replace(self.a, source="{{ old_count }} 班"), replace(self.a, rendered="48 班")]:
            d = replace(self.d, sections=(replace(self.s, blocks=(b,)), self.t))
            self.assertIn("STALE_DRAFT", preflight(d, self.h, self.c, mode="review").blockers)
            h = replace(self.h, draft_sha256=d.digest())
            self.assertIn("MISSING_OR_STALE_CHECKS", preflight(d, h, self.c, mode="final").blockers)
            self.assertIn("PATCH_BLOCK_CHANGED", patch_conflicts(d, h, self.p))

    def test_live_facts_changed_without_freezing(self):
        for value in (None, False):
            h = replace(self.h, live_matches_ledger=value)
            self.assertIn("UNPUBLISHED_FACTS", preflight(self.d, h, self.c, mode="review").warnings)
            self.assertIn("UNPUBLISHED_FACTS", preflight(self.d, h, self.c, mode="final").blockers)
            self.assertIn("UNPUBLISHED_FACTS", patch_conflicts(self.d, h, self.p))

    def test_one_missing_rule_blocks_final(self):
        for rule in RULES:
            checks = replace(self.c, passed_rules=tuple(c for c in RULES if c != rule))
            self.assertEqual(preflight(self.d, self.h, checks, mode="final").blockers,
                             ("NOT_PASSED:" + rule,))

    def test_outstanding_work_or_invalid_count_blocks_final(self):
        for change in [dict(approved=False), dict(blind_review_complete=False), dict(open_blanks=1),
                       dict(unresolved_blockers=1), dict(pending_patches=1),
                       dict(pending_patches=-1), dict(open_blanks=False)]:
            with self.subTest(change=change):
                c = replace(self.c, **change)
                self.assertFalse(preflight(self.d, self.h, c, mode="final").allowed)

    def test_cannot_reapply_or_replace_later_work(self):
        for change in [dict(status="accepted"), dict(status="rejected"), dict(block_version=2),
                       dict(block_id="missing"), dict(draft_sha256="b"*64), dict(block_sha256="b"*64)]:
            with self.subTest(change=change):
                self.assertTrue(patch_conflicts(self.d, self.h, replace(self.p, **change)))


if __name__ == "__main__":
    unittest.main()
