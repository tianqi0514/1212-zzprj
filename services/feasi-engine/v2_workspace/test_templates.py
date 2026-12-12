"""Versioned built-in layouts on synthetic manuscripts, no external Office dependency."""
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
import unittest

from . import ooxml, test_ooxml as fixture
from .ledgers import manifest
from .ooxml_parts import W, CLASSIC, COMPACT, TEMPLATE, WATERMARK
from .storage import Store, Problem, uid


def compile_as(layout, kind="review", complete=False):
    draft, pack, ledger = fixture.snapshot(complete)
    return ooxml.compile_docx(
        draft,
        pack,
        ledger,
        project={**fixture.PROJECT, "template": layout},
        export_id="synthetic",
        issues=[],
        kind=kind,
    )


class TemplateTests(unittest.TestCase):
    def test_project_pins_layout_and_rejects_arbitrary_paths(self):
        with TemporaryDirectory() as directory:
            store = Store(directory)
            store.create_user("author", uid(), first=True)
            _, pack, _ = fixture.snapshot()
            create = lambda token: store.create_project(
                "author", dict(command_id=uid(), name="合成学校", template=token), pack
            )
            project = create(CLASSIC)
            self.assertEqual(store.projects("author")[0]["template"], CLASSIC)
            with store.tx() as db:
                self.assertNotEqual(
                    manifest(db, project, pack),
                    manifest(db, {**project, "template": COMPACT}, pack),
                )
            with self.assertRaises(Problem):
                create("../../external.docx")
            self.assertEqual(create("")["template"], "default")

    def test_effective_styles_and_old_project_fallback(self):
        normal, mapping = compile_as("default")
        self.assertEqual(mapping["layout"], TEMPLATE)
        self.assertEqual(normal, compile_as("旧版自定义文字")[0])
        for token, half_points, line, margin, footer in (
            (CLASSIC, "24", "360", "1474", "center"),
            (COMPACT, "21", "300", "1134", "right"),
        ):
            with self.subTest(layout=token):
                raw, meta = compile_as(token)
                self.assertEqual(meta["layout"], token)
                self.assertEqual(meta["body_sha256"], mapping["body_sha256"])
                self.assertEqual(meta["bookmarks"], mapping["bookmarks"])
                parts = fixture._parts(raw)
                styles = ET.fromstring(parts["word/styles.xml"])

                def style(name):
                    return styles.find(W + "style[@" + W + "styleId='" + name + "']")

                self.assertEqual(
                    style("Normal").find(W + "rPr/" + W + "sz").get(W + "val"),
                    half_points,
                )
                self.assertEqual(
                    style("Normal").find(W + "pPr/" + W + "spacing").get(W + "line"),
                    line,
                )
                self.assertEqual(
                    style("Footer").find(W + "pPr/" + W + "jc").get(W + "val"), footer
                )
                doc = ET.fromstring(parts["word/document.xml"])
                self.assertEqual(
                    {r.get(W + "top") for r in doc.iter(W + "pgMar")}, {margin}
                )
                self.assertIn(WATERMARK, parts["word/header1.xml"].decode())
                self.assertIn(token, parts["docProps/custom.xml"].decode())
                with self.assertRaises(Problem):
                    ooxml.verify_package(raw, {**meta, "layout": "wrong-version"})
                draft, _, _ = fixture.snapshot()
                self.assertEqual(ooxml.read_comments(raw, meta, draft)["comments"], [])

    def test_profiles_never_exempt_an_incomplete_final(self):
        for token in (CLASSIC, COMPACT):
            with self.assertRaises(Problem):
                compile_as(token, "final")
            for kind in ("request", "brief", "final"):
                raw, mapping = compile_as(token, kind, complete=True)
                ooxml.verify_package(raw, mapping)
                self.assertEqual(mapping["layout"], token)
