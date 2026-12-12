"""Synthetic sources only. Run: python3.11 -B -m unittest v2_workspace.test_intake -v"""
import hashlib
import io
import json
import shutil
import sys
import unittest
import zipfile
from unittest.mock import patch

from . import intake, intake_pages
from .intake import parse_source

try:
    from PIL import Image
except ImportError:
    Image = None


def _bundle(parts):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for path, content in parts.items():
            z.writestr(path, content)
    return data.getvalue()


def _office(path, kind):
    content_type = f"application/vnd.openxmlformats-officedocument.{kind}.main+xml"
    return {
        "[Content_Types].xml": f"""<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
        <Override PartName="/{path}" ContentType="{content_type}"/></Types>""",
        "_rels/.rels": f"""<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
        <Relationship Id="rId1" Target="{path}"
        Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"/>
        </Relationships>""",
    }


def _docx():
    parts = _office("word/document.xml", "wordprocessingml.document")
    parts[
        "word/document.xml"
    ] = """<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
    <w:body><w:p><w:r><w:t>建设规模 </w:t></w:r><w:r><w:t>21 班</w:t></w:r>
    <w:del><w:r><w:t>19班</w:t></w:r></w:del></w:p>
    <w:tbl><w:tr><w:tc><w:tcPr><w:gridSpan w:val="2"/><w:vMerge w:val="restart"/></w:tcPr>
    <w:p><w:r><w:t>用地面积</w:t></w:r></w:p></w:tc>
    <w:tc><w:p><w:r><w:t>3.15</w:t></w:r></w:p></w:tc>
    <w:tc><w:p><w:r><w:t>公顷</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
    <w:p><w:r><w:t>方案二，24 班。</w:t></w:r><w:r><w:footnoteReference w:id="2"/></w:r></w:p>
    </w:body></w:document>"""
    parts[
        "word/footnotes.xml"
    ] = """<w:footnotes xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
    <w:footnote w:id="2"><w:p><w:r><w:t>旧有 30 班</w:t></w:r></w:p></w:footnote></w:footnotes>"""
    return parts


def _xlsx():
    parts = _office("xl/workbook.xml", "spreadsheetml.sheet")
    parts[
        "xl/workbook.xml"
    ] = """<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
    <sheets><sheet name="校舍表" sheetId="1" r:id="sheet9"/></sheets></workbook>"""
    parts[
        "xl/_rels/workbook.xml.rels"
    ] = """<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
    <Relationship Id="sheet9" Target="/xl/worksheets/sheet3.xml"
    Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"/></Relationships>"""
    parts[
        "xl/sharedStrings.xml"
    ] = """<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
        <si><r><t>地上建筑</t></r><r><t>面积（㎡）</t></r></si>
        <si><t>班数</t></si></sst>"""
    parts[
        "xl/worksheets/sheet3.xml"
    ] = """<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
    <sheetData>
      <row r="1"><c r="A1" t="inlineStr"><is><t>注：仅适用于初中</t></is></c></row>
      <row r="3">
        <c r="A3" t="s"><v>1</v></c><c r="B3" t="inlineStr"><is><t>班额（人/班）</t></is></c>
        <c r="C3" t="s"><v>0</v></c><c r="D3" t="inlineStr"><is><t>建安单价（元/㎡）</t></is></c>
      </row>
      <row r="5"><c r="A5"><v>32</v></c><c r="B5"><v>42</v></c><c r="C5"><v>22222.25</v></c>
        <c r="D5"><f>1+2</f><v>9999</v></c></row>
      <row r="6" hidden="1"><c r="A6"><v>97</v></c></row>
      <row r="7"><c r="A7"><v>28</v></c><c r="D7"><v>4630</v></c></row>
    </sheetData>
    <mergeCells><mergeCell ref="A1:D1"/></mergeCells></worksheet>"""
    return parts


def _pdf():
    # One text page, then one blank scan placeholder, using a real xref.
    data = bytearray(b"%PDF-1.4\n")
    offsets = []
    stream = b"BT /F1 16 Tf 12 135 Td (TASK 1) Tj ET"
    pages = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R 4 0 R] /Count 2 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 250] /Contents 5 0 R /Resources << /Font << /F1 6 0 R >> >> >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 250] /Resources << >> >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for index, obj in enumerate(pages, 1):
        offsets.append(len(data))
        data.extend(b"%d 0 obj\n%s\nendobj\n" % (index, obj))
    start = len(data)
    data.extend(b"xref\n0 7\n0000000000 65535 f \n")
    for offset in offsets:
        data.extend(b"%010d 00000 n \n" % offset)
    data.extend(b"trailer\n<< /Size 7 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % start)
    return bytes(data)


class IntakeTests(unittest.TestCase):
    def parse(self, filename, data):
        if isinstance(data, str):
            data = data.encode()
        result = parse_source(filename, data)
        json.dumps(result, allow_nan=False)
        anchors = {a["id"]: a for a in result["anchors"]}
        self.assertEqual(len(anchors), len(result["anchors"]))
        for candidate in result["candidates"]:
            self.assertEqual(candidate["status"], "proposed")
            anchor = anchors[candidate["anchor_id"]]
            self.assertEqual(
                anchor["text"][candidate["start"] : candidate["end"]], candidate["raw"]
            )
            self.assertEqual(
                anchor["text_sha256"],
                hashlib.sha256(anchor["text"].encode()).hexdigest(),
            )
        return result

    def test_every_field_and_original_spans(self):
        text = (
            "🏫 建设规模 ３２ 班，每班按 42 人，地上建筑面积 2.235 万平方米，规划用地面积3.2公顷。\n"
            "建安单价假设：0.48万元/㎡；建筑总层数为六层，主要教学用房最高所在层为第4层。"
        )
        result = self.parse("建设任务书.TXT", text)
        self.assertEqual(
            [(c["field"], c["value"], c["unit"]) for c in result["candidates"]],
            [
                ("classes", 32, "班"),
                ("size", 42, "人/班"),
                ("area", 22350, "㎡"),
                ("land", 32000, "㎡"),
                ("price", 4800, "元/㎡"),
                ("total_floors", 6, "层"),
                ("highest_teaching_floor", 4, "层"),
            ],
        )
        self.assertTrue(result["candidates"][4]["assumed"])
        self.assertEqual(result["candidates"][0]["raw"], "３２ 班")

    def test_conflict_preserves_every_mention(self):
        t = "原拟 36 班，建议调整至 48 班。\n2026-11-10 复核原 36 班。"
        r = self.parse("会议纪要.txt", t.encode("gb18030"))
        self.assertEqual([c["value"] for c in r["candidates"]], [36, 48, 36])
        self.assertTrue(all(c["conflict"] for c in r["candidates"]))
        self.assertEqual(r["candidates"][-1]["date_hint"], "2026-11-10")

    def test_no_seed_and_no_implied_technical_conclusions(self):
        text = (
            "总建筑面积2万平方米，地下建筑面积5000㎡，生均地上建筑面积18㎡。\n"
            "教学用房在4层；建筑总层数不超过6层。36到48班，至少40班。\n班数为0。"
        )
        self.assertEqual(self.parse("将台乡-案例.txt", text)["candidates"], [])
        result = self.parse("方案.txt", "教学楼共 6 层。")
        self.assertEqual([c["field"] for c in result["candidates"]], ["total_floors"])

    def test_docx_table_merge_order_and_footnotes(self):
        result = self.parse("任务书.docx", _bundle(_docx()))
        self.assertEqual([c["value"] for c in result["candidates"]], [21, 31500, 24])
        self.assertEqual(
            [a["kind"] for a in result["anchors"]],
            ["paragraph", "table", "paragraph", "footnote"],
        )
        self.assertEqual(result["candidates"][1]["cell"], "R1C3")
        self.assertEqual(result["anchors"][1]["cells"][0]["vertical_merge"], "restart")
        self.assertIn("旧有", result["anchors"][-1]["text"])

    def test_xlsx_formula_cache_and_hidden_row_are_not_facts(self):
        result = self.parse("估算.xlsx", _bundle(_xlsx()))
        self.assertEqual(
            [c["value"] for c in result["candidates"]], [32, 42, 22222.25, 28, 4630]
        )
        first, header, row, last = result["anchors"]
        self.assertEqual(first["cells"][0]["merge"], "A1:D1")
        self.assertEqual(row["sheet"], "校舍表")
        self.assertEqual(row["row"], 5)
        self.assertEqual(last["row"], 7)
        self.assertEqual(row["header_anchor"], header["id"])
        self.assertEqual(row["cells"][-1]["cached"], "9999")
        self.assertEqual(result["candidates"][-1]["cell"], "D7")
        self.assertTrue(any("公式" in warning for warning in result["warnings"]))

    def test_invalid_filenames_formats_and_limits(self):
        for name, data in [
            ("../bad.txt", b"x"),
            ("x.py", b"print(1)"),
            ("empty.txt", b" "),
            ("x.docx", b"malformed"),
            ("x.xlsx", _bundle(_docx())),
            ("x.txt", b"\0"),
            ("x.txt", _pdf()),
            ("x.pdf", b"%PDF-a"),
            ("a.jpg", b"not an image"),
        ]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                parse_source(name, data)
        with patch.object(intake, "MAX_BYTES", 2), self.assertRaises(ValueError):
            parse_source("a.txt", b"abc")

    def test_reject_dtd_path_macro_and_expansion(self):
        for extra in [
            {"word/document.xml": "<!DOCTYPE doc><doc />"},
            {"../outside.xml": "abc"},
            {"word/vbaProject.bin": b"test"},
            {"word/stored.xml": b"a" * 1_500_000},
        ]:
            with self.subTest(path=next(iter(extra))), self.assertRaises(ValueError):
                parse_source("a.docx", _bundle({**_docx(), **extra}))

    @unittest.skipUnless(Image, "需要 Pillow")
    def test_image_manual_low_confidence_and_offline_recognition(self):
        b = io.BytesIO()
        Image.new("RGB", (31, 27), "white").save(b, "PNG")
        with self.assertRaises(ValueError):
            parse_source("a.jpg", b.getvalue())
        with patch.object(
            intake_pages, "_recognize", return_value=("拟建 27 班", 0.5, "test")
        ):
            low = self.parse("a.png", b.getvalue())
            self.assertTrue(low["anchors"][0]["manual"])
            self.assertEqual(low["candidates"], [])
        with patch.object(
            intake_pages, "_recognize", return_value=("拟建 27 班", 0.95, "test")
        ):
            high = self.parse("a.png", b.getvalue())
            self.assertEqual(high["candidates"][0]["value"], 27)
        with patch.object(intake_pages, "_recognize", side_effect=TimeoutError):
            off = self.parse("a.png", b.getvalue())
            self.assertTrue(off["warnings"])
            self.assertTrue(off["anchors"][0]["manual"])

    @unittest.skipUnless(
        Image and sys.platform == "darwin" and shutil.which("swift"),
        "需要 macOS Vision 和 Swift",
    )
    def test_local_vision_on_synthetic_scanned_chinese_page(self):
        from PIL import ImageDraw, ImageFont

        if not all(shutil.which(exe) for exe in ("pdfinfo", "pdftotext", "pdftoppm")):
            self.skipTest("需要 Poppler")
        try:
            font = ImageFont.truetype("STHeiti Light.ttc", 60)
        except OSError:
            self.skipTest("本机缺少中文字体")
        image = Image.new("RGB", (1200, 300), "white")
        ImageDraw.Draw(image).text(
            (65, 100), "建设规模 32 班，每班 41 人。", font=font, fill="black"
        )
        file = io.BytesIO()
        image.save(file, "PDF")
        result = self.parse("扫描.pdf", file.getvalue())
        anchor = result["anchors"][0]
        self.assertEqual(anchor["page"], 1)
        self.assertEqual(anchor["ocr"], "macOS Vision")
        self.assertIn("32", anchor["text"])
        if anchor["manual"]:
            self.assertEqual(result["candidates"], [])

    @unittest.skipUnless(
        all(shutil.which(exe) for exe in ("pdfinfo", "pdftotext", "pdftoppm")),
        "需要 Poppler",
    )
    def test_real_pdf_page_and_blank_scan_anchors(self):
        with patch.object(
            intake_pages, "_recognize", return_value=("", None, "")
        ) as ocr:
            result = self.parse("设计图.pdf", _pdf())
            self.assertTrue(ocr.call_args.args[0].startswith(b"\x89PNG"))
            self.assertIn("TASK 1", result["anchors"][0]["text"])
            self.assertEqual(result["anchors"][1]["page"], 2)
            self.assertTrue(result["anchors"][1]["manual"])


if __name__ == "__main__":
    unittest.main()
