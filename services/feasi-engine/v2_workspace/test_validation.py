"""Synthetic tests for text checks and project-scoped V1–V7 integration."""
from dataclasses import replace
import json
from pathlib import Path
import tempfile
import unittest

from v2_publish.gate import Head, preflight
from . import documents
from .assets import ingest
from .ledgers import freeze, read_ledger
from .packs import load_pack
from .storage import Problem, Store, uid
from .validation import (can_promote, check_prose, compare_quote, gate_checks, manual_findings,
                         protected_changes, validate)

QUOTE = "测试区允许配置的最大容量为五组。"
CASES = json.loads((Path(__file__).resolve().parents[3] / "docs/v2/acceptance-cases.json").read_text("utf8"))["cases"]


def run_case(case):
    if case["action"] == "compare_quote":
        return compare_quote(**case["input"], source_edition="demo-1", source_text=QUOTE)
    if case["action"] == "check_prose":
        return check_prose(**case["input"])
    raise ValueError("unsupported text action")


class TextCases(unittest.TestCase):
    pass


def acceptance(case):
    def test(self):
        result = run_case(case)
        for field, expected in case["expect"].items():
            self.assertIn(field, result)
            self.assertIs(type(result[field]), type(expected))
            self.assertEqual(result[field], expected)
    return test


for case in CASES:
    if case["action"] in ("compare_quote", "check_prose"):
        setattr(TextCases, "test_" + case["id"], acceptance(case))


class TextTests(unittest.TestCase):
    def test_quote_negation_and_edition_are_not_fuzzy(self):
        source = "测试句。不得改为例外。"
        self.assertTrue(compare_quote("d1", "改为例外。", "d1", source)["alert"])
        self.assertFalse(compare_quote("d1", "不得改为例外。", "d1", source)["alert"])
        self.assertTrue(compare_quote("d1", "不得改为例外。", "d1", source, clause="1", source_clause="2")["alert"])
        self.assertTrue(compare_quote("d1", "不得改为例外。", "d1", source, role="条文", source_role="说明")["alert"])

    def test_locate_each_quantity_and_keep_alternatives_distinct(self):
        text = "2026 年按第 5.2.3 条复核。原方案36班，现采用四十八班，容量2,400个学位。"
        findings = manual_findings(text)
        self.assertEqual([f["text"] for f in findings], ["36班", "四十八班", "2,400个学位"])
        self.assertEqual(findings[1]["role"], "current")
        self.assertEqual(findings[1]["value"], 48)
        self.assertEqual(text[findings[2]["start"]:findings[2]["end"]], "2,400个学位")
        self.assertTrue(check_prose(text,36,48,True)["contradiction"])
        self.assertTrue(check_prose("已确认36班，本次采用48班。",36,48,True)["contradiction"])

    def test_empty_or_failed_generated_content_is_never_promoted(self):
        for blocks in ([], [{"type":"heading","content":[{"type":"text","text":"标题"}]}],
                       [{"type":"paragraph","content":[{"type":"source","attrs":{"sourceId":"s","anchorId":"a"}}]}]):
            self.assertFalse(can_promote(blocks, []))
        valid = [{"type":"paragraph","content":[{"type":"text","text":"原件载明拟建设规模。"}]}]
        self.assertFalse(can_promote(valid, ["V2"]))
        self.assertTrue(can_promote(valid, []))


class ValidationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(tmp.name)
        self.store.create_user("writer", uid(), first=True)
        self.pack = load_pack("edu-school")
        self.pid = self.store.create_project("writer",dict(command_id=uid(),name="合成测试"),self.pack)["id"]
        self.facts = {"classes":{"state":"confirmed","value":36},"size":{"state":"confirmed","value":50},
                      "area":{"state":"confirmed","value":28000},"price":{"state":"assumed","value":5500},
                      "total_floors":{"state":"confirmed","value":6}}
        self.rev = 0

    def command(self, action):
        self.store.command("writer",self.pid,"test",dict(command_id=uid(),expected_revision=self.rev),action)
        self.rev += 1

    def prepare(self):
        self.command(lambda ctx: freeze(ctx,self.pack,self.facts,"试算"))
        self.read()

    def read(self):
        with self.store.tx() as db:
            self.draft = documents.read_draft(db,self.pid)
            self.ledger = read_ledger(db,self.pid)

    def check(self, **extra):
        with self.store.tx() as db:
            return validate(db, self.pid, self.pack, self.ledger, self.draft, **extra)

    def write(self, sid, *items):
        body = {"draft_version":self.draft.draft_version,"content":{
            "type":"doc","content":[{"type":"paragraph", "content":[
                {"type":"text","text":item} if isinstance(item,str) else item for item in items]}]}}
        self.command(lambda ctx:documents.as_json(documents.edit_section(ctx,self.pack,self.ledger,sid,body)))
        self.read()

    def upload(self, content):
        ingest(self.store,"writer",self.pid,dict(command_id=uid(),expected_revision=self.rev,kind="client"),
               "资料.txt",content.encode())
        self.rev += 1
        with self.store.tx() as db:
            sid = db.execute("SELECT source_id FROM v2_assets ORDER BY version DESC LIMIT 1").fetchone()[0]
        return dict(type="source",attrs={"sourceId":sid,"anchorId":"a1"})

    def test_source_only_and_versioned_quote(self):
        ref = self.upload(QUOTE)
        self.prepare()
        self.write("sec.03",ref)
        self.assertIn("SOURCE_ONLY", [i["code"] for i in self.check()])
        self.write("sec.03","原件记载“"+QUOTE.replace("五","六")+"”",ref)
        mismatch = next(i for i in self.check() if i["code"]=="QUOTE_MISMATCH")
        self.assertEqual(mismatch["rule"],"V1")
        self.assertTrue(mismatch["block"] and mismatch["evidence"])
        self.write("sec.03","原件记载“"+QUOTE+"”",ref)
        self.assertFalse(any(i["rule"]=="V1" for i in self.check()))
        self.upload("修订稿。")
        codes = {i["code"] for i in self.check()}
        self.assertTrue({"OLD_EVIDENCE","STALE_MANIFEST"} <= codes)

    def test_evidence_not_inferred_and_location_survives_formatting(self):
        self.prepare()
        self.write("sec.05.2.3","按 ",{"type":"text","text":"36","marks":[{"type":"bold"}]}," 班复核空间。")
        self.facts["classes"]["value"]=48
        self.prepare()
        issues=self.check()
        item=next(i for i in issues if i["code"]=="MANUAL_VALUE")
        self.assertEqual(item["fields"],["classes"])
        self.assertEqual(item["sentence"],"按 36 班复核空间。")
        self.assertEqual(item["suggested_value"],48)
        self.assertEqual([item["start"],item["end"]],[2,6])
        self.assertIn("STALE_MANUAL",{i["code"] for i in issues})
        self.assertEqual(len(issues),len(set(i["id"] for i in issues)))
        self.assertEqual(issues, self.check())

    def test_final_gate_and_missing_floor(self):
        self.prepare()
        self.write("sec.05.2.3","教学用房符合规定。")
        issues=self.check()
        self.assertIn("UNSUPPORTED_VERDICT",{i["code"] for i in issues})
        self.assertIn("COVERAGE_UNREVIEWED",{i["code"] for i in issues})
        gaps={i["fields"][0] for i in issues if i["code"]=="MISSING_FACT"}
        self.assertEqual(gaps,{"highest_teaching_floor","land"})
        self.assertIn("ASSUMED_FACT",{i["code"] for i in issues})
        checks=gate_checks(self.draft,issues)
        d=self.draft
        head=Head(self.pid,d.document_id,d.draft_version,d.digest(),d.ledger_version,d.ledger_sha256,
                  d.manifest_sha256,True,tuple(s.section_id for s in d.sections))
        self.assertFalse(preflight(d,head,checks,mode="final").allowed)
        self.assertTrue(preflight(d,head,checks,mode="review").allowed)
        self.write("sec.03","新稿。")
        with self.assertRaises(Problem):
            gate_checks(self.draft,issues)

    def test_locked_prose_and_conflicting_verdicts(self):
        ref=self.upload("本条仅用于隔离测试。")
        self.prepare()
        self.write("sec.03","对象甲符合本条。",ref)
        self.write("sec.09","对象乙不符合本条。",ref)
        self.assertFalse(any(i["code"]=="VERDICT_CONFLICT" for i in self.check()))
        before=self.draft
        self.write("sec.09","对象甲不符合本条。",ref)
        self.assertTrue(any(i["code"]=="VERDICT_CONFLICT" for i in self.check()))
        self.assertTrue(protected_changes(before,self.draft))
        before=self.draft
        forged=replace(before,project_id="another")
        with self.store.tx() as db, self.assertRaises(Problem):
            validate(db,self.pid,self.pack,self.ledger,forged)

    def test_review_result_must_be_fresh_complete_and_same_draft(self):
        self.prepare()
        findings = self.check()
        for altered in ([], list(findings), findings[:-1]):
            with self.assertRaises(Problem):
                gate_checks(self.draft, altered)
        findings.clear()
        with self.assertRaises(Problem):
            gate_checks(self.draft, findings)

    def test_unrelated_numbers_do_not_prove_a_claim_and_wrong_edition_is_not_accepted(self):
        ref = self.upload("比选意见建议136班。")
        self.prepare()
        self.write("sec.03", "本次按36班计算。",ref)
        self.assertIn("MANUAL_VALUE",{i["code"] for i in self.check()})
        self.write("sec.03", "本项目引用 2025 年版“比选意见建议136班。”",ref)
        self.assertIn("EDITION_UNKNOWN",{i["code"] for i in self.check()})

    def test_held_binding_blocks_review_until_explicitly_reconciled(self):
        self.prepare()
        doc=next(s["content"] for s in documents.as_json(self.draft)["sections"] if s["id"]=="sec.03")
        doc["content"][0]["content"].append({"type":"text","text":"人工核对。"})
        def save(ctx):
            updated=documents.edit_section(ctx,self.pack,self.ledger,"sec.03",
                {"draft_version":self.draft.draft_version,"content":doc})
            return {"version":updated.draft_version}
        self.command(save)
        self.facts["classes"]["value"]=48
        self.prepare()
        retained=next(i for i in self.check() if i["code"]=="HELD_BINDING")
        self.assertIn("review",retained["stages"])
        self.assertIn("final",retained["stages"])
