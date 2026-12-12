"""Synthetic tests. UTF-8 bytes here are test units, NOT real model tokens."""
import json
import sys
import unittest
from dataclasses import replace
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from v2_harness import LIMITS, TOTAL, ContextError, SectionInput, Snippet, plan_section


def fake_count(pair):
    # Synthetic role labels + per-message headers + assistant generation marker.
    return 7 + sum(3 + len(m.role) + len(m.content.encode("utf-8")) for m in pair)


class TestSectionContext(unittest.TestCase):
    def setUp(self):
        self.data = SectionInput(
            project_id="demo", ledger_version=2, ledger_sha256="a" * 64,
            section_id="sec.03", task="说明规模", charter="只用核实材料",
            frozen_facts="班额 50", cross_section_contract="与第 7 章共用口径",
            required_clause_ids=("S@1#1",), clauses=(Snippet("S@1#1", '测试引句\n“甲”与"乙"'),),
            examples=(Snippet("ex", "已脱敏示例"),), evidence=(Snippet("ev", "已核事实"),),
        )

    def plan(self, **changes):
        return plan_section(replace(self.data, **changes), count_tokens=fake_count)

    def test_limits_and_whole_message_overhead(self):
        self.assertEqual(list(LIMITS.values()), [1200, 3500, 1500, 6500, 6000, 3000, 6300])
        self.assertEqual(sum(LIMITS.values()), TOTAL)
        p = self.plan()
        self.assertEqual(p.input_tokens, fake_count(p.messages))
        self.assertEqual(sum(dict(p.allocation).values()), p.input_tokens + 6300)
        self.assertEqual(p.reserved_tokens, 6300)
        self.assertGreater(dict(p.allocation)["charter"], len(self.data.charter.encode()))

    def test_exact_boundary_and_one_extra_unit(self):
        spare = {k: LIMITS[k] - v for k, v in self.plan().allocation}
        def fill(items, key):
            return (replace(items[0], text=items[0].text + "x" * spare[key]),)
        d = self.data
        full = dict(charter=d.charter + "x"*spare["charter"],
                    frozen_facts=d.frozen_facts + "x"*spare["facts"],
                    cross_section_contract=d.cross_section_contract + "x"*spare["contract"],
                    clauses=fill(d.clauses, "clauses"), examples=fill(d.examples, "examples"),
                    evidence=fill(d.evidence, "evidence"))
        p = self.plan(**full)
        self.assertEqual(p.input_tokens, 21700)
        self.assertEqual(dict(p.allocation), dict(LIMITS))
        self.assertEqual(p.omitted, ())
        full["charter"] += "x"
        with self.assertRaisesRegex(ContextError, "charter/over_limit"):
            self.plan(**full)

    def test_missing_or_invalid_inputs(self):
        for change in [
            dict(project_id=" "), dict(ledger_version=0), dict(ledger_version=True),
            dict(ledger_sha256="bad"), dict(section_id=""), dict(task=" "),
            dict(charter=""), dict(frozen_facts=""), dict(cross_section_contract=""),
            dict(clauses=()), dict(clauses=(Snippet("S@1#1", " "),)),
            dict(required_clause_ids=("S@1#1", "S@1#2")),
            dict(clauses=self.data.clauses * 2), dict(required_clause_ids=("S@1#1",)*2),
            dict(required_clause_ids=()), dict(required_clause_ids=(), clauses=()),
            dict(no_clause_reason="不适用"),
        ]:
            with self.subTest(change=change), self.assertRaises(ContextError):
                self.plan(**change)

    def test_explicit_empty_scope(self):
        p = self.plan(required_clause_ids=(), clauses=(), no_clause_reason="已复核本节无适用强条")
        self.assertIn("已复核本节无适用强条", p.messages[1].content)

    def test_required_items_never_truncated(self):
        for field, slot in [("frozen_facts", "facts"), ("cross_section_contract", "contract"),
                            ("clauses", "clauses")]:
            large = "x" * LIMITS[slot]
            value = (Snippet("S@1#1", large),) if field == "clauses" else large
            with self.subTest(slot=slot), self.assertRaisesRegex(ContextError, slot + "/over_limit"):
                self.plan(**{field: value})
        lines = [json.loads(x) for x in self.plan().messages[1].content.splitlines()]
        self.assertEqual(lines[2]["text"], self.data.clauses[0].text)
        self.assertEqual(lines[0]["ledger_version"], 2)
        self.assertEqual(lines[0]["project_id"], "demo")
        self.assertEqual(lines[1]["section_id"], "sec.03")

    def test_optional_items_are_atomic_stable_and_auditable(self):
        items = (Snippet("z", "Z", -1), Snippet("b", "B"), Snippet("a", "A"),
                 Snippet("large", "never included"*600, -2))
        p = self.plan(examples=items, evidence=items)
        self.assertEqual(p, self.plan(examples=items[::-1], evidence=items[::-1]))
        self.assertEqual([i for k, i in p.included if k == "examples"], ["z", "a", "b"])
        self.assertEqual([o.slot for o in p.omitted], ["examples", "evidence"])
        self.assertTrue(all(o.attempted_slot_tokens > o.limit for o in p.omitted))
        self.assertNotIn("never included", p.messages[1].content)

    def test_prefix_is_shared_only_for_same_inputs(self):
        p = self.plan()
        other = self.plan(section_id="sec.07")
        self.assertEqual(other.prefix_sha256, p.prefix_sha256)
        self.assertNotEqual(other.request_sha256, p.request_sha256)
        for change in [dict(project_id="other"), dict(ledger_version=3), dict(ledger_sha256="b"*64),
                       dict(charter="another"), dict(frozen_facts="changed")]:
            self.assertNotEqual(self.plan(**change).prefix_sha256, p.prefix_sha256)

    def test_tokenizer_failures(self):
        for bad in [True, -1, 0, 2.5]:
            with self.assertRaisesRegex(ContextError, "invalid_count"):
                plan_section(self.data, count_tokens=lambda _: bad)
        with self.assertRaisesRegex(ContextError, "negative_increment"):
            plan_section(self.data, count_tokens=lambda pair: 1 if pair[1].content else 2)
        values = iter(range(1, 20))
        with self.assertRaisesRegex(ContextError, "unstable_count"):
            plan_section(self.data, count_tokens=lambda _: next(values))


if __name__ == "__main__":
    unittest.main()
