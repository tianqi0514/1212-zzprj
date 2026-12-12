"""Offline tests against the local synthetic acceptance pack. No service or original files."""
import json
import unittest
from copy import deepcopy
from pathlib import Path

from .packs import (
    calculate, impact, load_pack, lookup_quota, review_floor, reverse_index,
    switch_rule, validate_pack,
)

SUITE = json.loads(
    (Path(__file__).resolve().parents[3] / "docs/v2/acceptance-cases.json").read_text("utf-8")
)
SCENARIO = SUITE["scenario"]


def facts_for(scenario):
    return {
        k: {"value": v, "state": scenario["states"][k], "unit": scenario["units"][k]}
        for k, v in scenario["inputs"].items()
    }


def run_case(case):
    """Map actions to actual business functions, starting each row with a fresh book."""
    pack = load_pack("edu-school")
    facts = facts_for(SCENARIO)
    data = case["input"]
    action = case["action"]
    if action == "review_floor":
        for source, target in pack["floor_review"]["input_mapping"].items():
            value = data.get(source)
            facts[target] = {"value": value, "state": "confirmed" if value is not None else "missing"}
        return review_floor(pack, facts, data.get("applicable_rule"))
    if action == "switch_rule":
        return switch_rule(pack, facts, **data, isolated=True)
    if action == "decide_input":
        facts[data["field"]] = data
    elif action == "calculate":
        for key, value in data.items():
            facts[key]["value"] = value
    else:
        raise ValueError("unsupported case action")
    try:
        result = calculate(pack, facts)
    except ValueError as exc:
        if case["expect"].get("reject") and "范围" in str(exc):
            return {"reject": True}
        raise
    return {**result, **result["values"]}


def acceptance_test(case):
    def test(self):
        result = run_case(case)
        for key, expected in case["expect"].items():
            self.assertIn(key, result)
            self.assertIs(type(result[key]), type(expected))
            self.assertEqual(result[key], expected, key)
    return test


class PackAcceptance(unittest.TestCase):
    pass


for row in SUITE["cases"]:
    if row["action"] in ("calculate", "review_floor", "decide_input", "switch_rule"):
        setattr(PackAcceptance, "test_" + row["id"], acceptance_test(row))


class PackTests(unittest.TestCase):
    def setUp(self):
        self.pack = load_pack("edu-school")
        self.facts = facts_for(SCENARIO)

    def test_installed_choices_and_pilot_follow_versioned_pack(self):
        from .packs import installed, guide
        from .jobs import _schedule
        choices = {p["id"]: p for p in installed()}
        self.assertEqual(choices["edu-school"]["stage_label"], "学段")
        self.assertEqual(choices["demo-park"]["outline"], [
            s["title"] for s in load_pack("demo-park")["sections"]
        ])
        self.assertEqual([k for k, *_ in _schedule(self.pack, "pilot", None, "check")],
                         guide(self.pack)["pilot"])
        another = deepcopy(self.pack)
        another["id"] = "isolated-example"
        self.assertEqual(guide(another), {})
        self.assertEqual(len(list(_schedule(another, "pilot", None, "check"))),
                         len(another["sections"]))

    def test_empty_inputs_do_not_use_defaults(self):
        result = calculate(self.pack, {})
        self.assertTrue(all(v is None for v in result["values"].values()))
        self.assertEqual(set(result["states"].values()), {"missing"})
        self.assertFalse(result["final_allowed"])

    def test_conflict_beats_previous_value_without_contamination(self):
        self.facts["classes"].update(state="conflict", values=[36, 48])
        result = calculate(self.pack, self.facts)
        self.assertEqual(result["states"]["per"], "conflict")
        self.assertEqual(result["blocked_by"]["per"], ["classes"])
        self.assertEqual(result["states"]["cost"], "assumed")
        self.assertEqual(result["values"]["cost"], 15400)

    def test_precision_boundary_and_bad_input(self):
        self.facts["area"]["value"] = 28005
        self.facts["price"]["value"] = 5550
        self.assertEqual(calculate(self.pack, self.facts)["values"]["cost"], 15542.78)
        for key, value in (("classes", 1.5), ("size", False), ("price", float("inf")),
                           ("price", 1.001), ("price", -3), ("land", 0)):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                calculate(self.pack, {key: {"state": "confirmed", "value": value}})
        with self.assertRaises(ValueError):
            calculate(self.pack, {"price": {"state": "confirmed", "value": 3, "unit": "亩"}})
        with self.assertRaises(ValueError):
            calculate(self.pack, {"seats": {"state": "confirmed", "value": 300}})

    def test_isolated_rule_requires_every_step_and_replays_without_mutation(self):
        saved = deepcopy(self.pack)
        for missing in ("candidate_approved", "activate", "refreeze"):
            flags = dict(candidate_approved=True, activate=True, refreeze=True)
            flags[missing] = False
            result = switch_rule(self.pack, self.facts, "demo-v1", "demo-v2", isolated=True, **flags)
            self.assertEqual(result["applied"], "demo-v1")
            self.assertTrue(result["old_checks_valid"])
        with self.assertRaises(ValueError):
            calculate(self.pack, self.facts, "demo-v2")
        with self.assertRaises(ValueError):
            switch_rule(self.pack, self.facts, "demo-v1", "demo-v2", True, True, True)
        changed = calculate(self.pack, self.facts, "demo-v2", isolated=True)
        original = calculate(self.pack, self.facts)
        self.assertNotEqual(changed["formulas"]["seats"], original["formulas"]["seats"])
        self.assertEqual(original["values"]["seats"], 1800)
        self.assertEqual(self.pack, saved)

    def test_graph_scope_and_reverse_references(self):
        result = impact(self.pack, ["classes"])
        self.assertEqual(set(result["fields"]), {"classes", "seats", "per"})
        self.assertIn("sec.03", result["direct"])
        self.assertIn("sec.05.2.2", result["sections"])
        self.assertIn("sec.05.2.3", result["sections"])
        self.assertIn("sec.07", result["review"])
        self.assertIn("sec.09", result["sections"])
        self.assertNotIn("cost", result["fields"])
        self.assertIn("per", reverse_index(self.pack)["metrics"]["seats"])
        self.assertIn("sec.05.2.3", calculate(self.pack, self.facts)["section_gaps"])
        self.assertNotIn("sec.05.2.2", calculate(self.pack, self.facts)["section_gaps"])

    def test_reject_foreign_pack_invalid_units_cycle_and_unknown_operations(self):
        for key in ("../edu-school", "build", "unknown"):
            with self.assertRaises(ValueError):
                load_pack(key)
        for op in ("expression", "unknown"):
            bad = deepcopy(self.pack)
            bad["metrics"]["seats"]["op"] = op
            with self.assertRaises(ValueError):
                validate_pack(bad)
        for field, value in (("unit", "万元"), ("inputs", ["seats", "size"])):
            bad = deepcopy(self.pack)
            bad["metrics"]["seats"][field] = value
            with self.assertRaises(ValueError):
                validate_pack(bad)
        self.pack["sections"][0]["depends"] = [self.pack["sections"][0]["id"]]
        with self.assertRaises(ValueError):
            validate_pack(self.pack)

    def test_park_is_independent_and_zero_is_not_unknown(self):
        park = load_pack("demo-park")
        self.assertFalse(set(park["fields"]) & set(self.pack["fields"]))
        self.assertNotEqual(self.pack["template"], park["template"])
        facts = {k: {"value": v, "state": "confirmed"} for k, v in
                 dict(buildings=3, unit_area=1250.5, occupancy=0, unit_cost=2000).items()}
        result = calculate(park, facts)
        self.assertEqual(result["values"]["gross_area"], 3751.5)
        self.assertEqual(result["values"]["leased_area"], 0)
        self.assertEqual(result["values"]["building_cost"], 750.3)
        self.assertNotIn("cost", result["values"])
        self.assertEqual({s["wave"] for s in park["sections"]}, {1, 2, 3})
        self.assertEqual(impact(park, ["occupancy"])["fields"], ["occupancy", "leased_area"])
        facts["occupancy"]["value"] = 85
        self.assertEqual(calculate(park, facts)["values"]["leased_area"], 3188.78)

    def test_floor_boundary_and_rule_scope(self):
        self.facts["total_floors"] = {"state": "confirmed", "value": 6}
        self.facts["highest_teaching_floor"] = {"state": "confirmed", "value": 4}
        rule = self.pack["floor_review"]["test_rule"]
        for stage, isolated in (("其他学段", True), (rule["stage"], False)):
            result = review_floor(self.pack, self.facts, rule, stage, isolated=isolated)
            self.assertFalse(result["can_assert_compliance"])
        result = review_floor(self.pack, self.facts, rule, rule["stage"], isolated=True)
        self.assertEqual(result["outcome"], "不符合")
        self.facts["highest_teaching_floor"]["value"] = 7
        self.assertEqual(review_floor(self.pack, self.facts)["outcome"], "冲突")

    def test_quota_is_exact_scoped_and_replayable(self):
        scope = dict(project_id="p1", region="测试地区", stage="测试学段", nature="新建", date="2026-01-05")
        row = dict(project_id="p1", region="测试地区", stage="测试学段", nature="新建",
                   effective_from="2026-01-01", effective_to="2026-12-31",
                   revision_id="a", source_sha256="a"*64, anchor="表1!B2", approved=True, approved_by="expert",
                   input_key="classes", input_value=36, input_unit="班", output_key="area",
                   value=28000, unit="㎡", synthetic=True)
        def lookup(rows, allowed=("a",), isolated=True):
            return lookup_quota(self.pack, rows, scope, self.facts, allowed_revisions=allowed, isolated=isolated)
        self.assertEqual(lookup([row], isolated=False)["state"], "missing")
        for change in (dict(region="其他"), dict(stage="其他"), dict(approved=False), dict(approved_by=""),
                       dict(project_id="p2"), dict(effective_from="2027-01-01"), dict(input_value=48),
                       dict(input_unit="㎡"), dict(unit="万元"), dict(anchor=""), dict(source_sha256="")):
            self.assertEqual(lookup([{**row, **change}])["state"], "missing", change)
        newer = dict(row, revision_id="b", value=31001, source_sha256="b"*64)
        both = [row, newer]
        self.assertEqual(lookup(both, ())["state"], "missing")
        self.assertEqual(lookup(both, ("b",))["value"], 31001)
        self.assertEqual(lookup(both, ("a", "b"))["state"], "conflict")
        old = lookup(both)
        self.assertTrue(old["found"])
        self.assertEqual(old["value"], 28000)
        self.assertEqual(old["items"][0]["anchor"], "表1!B2")
        self.facts["area"] = old
        self.assertEqual(calculate(self.pack, self.facts)["values"]["cost"], 15400)
