"""Versioned local A4 style sheet and OPC writer. All variable content is XML data."""
from __future__ import annotations

from io import BytesIO
import re
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
R = "{" + REL + "}"
PACKAGE = "{http://schemas.openxmlformats.org/package/2006/relationships}"
CT = "{http://schemas.openxmlformats.org/package/2006/content-types}"
CUSTOM = "{http://schemas.openxmlformats.org/officeDocument/2006/custom-properties}"
VT = "{http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes}"
SPACE = "{http://www.w3.org/XML/1998/namespace}space"
ET.register_namespace("w", W[1:-1])
ET.register_namespace("r", REL)
ET.register_namespace("vt", VT[1:-1])
TEMPLATE = "a4-cn/2"
CLASSIC = "a4-classic/1"
COMPACT = "a4-compact/1"
PROJECT_TEMPLATES = ("default", CLASSIC, COMPACT)
WATERMARK = "仅供审阅，不得报批"
INK = "183950"
ACCENT = "236181"
WIDTH = 9070


def add(parent, tag, **attrs):
    return ET.SubElement(parent, W + tag, {W + k: str(v) for k, v in attrs.items()})


def paragraph(parent, style="Normal", *, new_page=False):
    p = add(parent, "p")
    props = add(p, "pPr")
    add(props, "pStyle", val=style)
    if new_page:
        add(props, "pageBreakBefore")
    return p


def run(p, text, *, bold=False, italic=False, color=None, superior=False):
    r = add(p, "r")
    if bold or italic or color or superior:
        style = add(r, "rPr")
        if bold:
            add(style, "b")
        if italic:
            add(style, "i")
        if color:
            add(style, "color", val=color)
        if superior:
            add(style, "vertAlign", val="superscript")
    for piece in re.split(
        r"(\n|\t)", str(text).replace("\r\n", "\n").replace("\r", "\n")
    ):
        if piece == "\n":
            add(r, "br")
        elif piece == "\t":
            add(r, "tab")
        elif piece:
            el = add(r, "t")
            el.set(SPACE, "preserve")
            el.text = piece
    return r


def field(p, code):
    add(add(p, "r"), "fldChar", fldCharType="begin")
    el = add(add(p, "r"), "instrText")
    el.set(SPACE, "preserve")
    el.text = " " + code + " "
    add(add(p, "r"), "fldChar", fldCharType="separate")


def end_field(p):
    add(add(p, "r"), "fldChar", fldCharType="end")


def _styles(layout=TEMPLATE):
    root = ET.Element(W + "styles")
    # Half-points for font size, twentieths of a point for vertical spacing.
    specs = [
        ("Normal", "Normal", 23, False, "202B34", 0, 120),
        ("Cover", "报告封面", 48, True, INK, 2650, 340),
        ("Title", "Title", 36, True, INK, 330, 270),
        ("Subhead", "副题", 24, False, ACCENT, 90, 220),
        ("Notice", "文件用途", 24, True, "984722", 220, 220),
        ("Small", "版本说明", 19, False, "536979", 60, 80),
        ("Caption", "Caption", 21, True, INK, 230, 100),
        ("Index", "目录条目", 22, False, INK, 30, 85),
        ("Cell", "表内文字", 20, False, "1C3445", 45, 45),
        ("CellHeader", "表头", 20, True, "FFFFFF", 65, 65),
        ("FootnoteText", "footnote text", 18, False, "364C5C", 0, 50),
        ("CommentText", "annotation text", 20, False, "263039", 0, 80),
        ("Header", "header", 18, False, "486379", 0, 70),
        ("Footer", "footer", 18, False, "486379", 70, 0),
    ]
    for level, size in enumerate((32, 28, 26, 24, 23, 22), 1):
        specs.append((f"Heading{level}", f"heading {level}", size, True, INK, 240, 160))
    for ident, title, size, bold, color, before, after in specs:
        # Keep the legacy default byte-for-byte. Never mutate global colors or
        # style definitions: two projects may compile different layouts at once.
        compact = layout == COMPACT
        classic = layout == CLASSIC
        if classic:
            if ident == "Normal":
                size, after = 24, 80
            if ident != "CellHeader":
                color = "191919"
        if compact:
            size = max(17, size - 2)
            before, after = before // 2, after // 2
        style = add(root, "style", type="paragraph", styleId=ident)
        if ident == "Normal":
            style.set(W + "default", "1")
        add(style, "name", val=title)
        if ident != "Normal":
            add(style, "basedOn", val="Normal")
        add(style, "next", val="Normal")
        add(style, "qFormat")
        props = add(style, "pPr")
        heading = ident.startswith("Heading")
        if heading or ident in ("Title", "Caption", "Subhead", "Cover"):
            add(props, "keepNext")
        add(props, "widowControl")
        if ident in ("Header", "Footer"):
            border = add(props, "pBdr")
            add(
                border,
                "bottom" if ident == "Header" else "top",
                val="single",
                sz=5,
                space=5,
                color="B5C9D2",
            )
        add(
            props,
            "spacing",
            before=before,
            after=after,
            line=(300 if compact else 360 if classic else 375) if ident == "Normal" else (260 if compact else 295),
            lineRule="auto",
        )
        add(props, "ind", firstLine=20 * size if ident == "Normal" else 0)
        if ident == "Footer":
            add(props, "jc", val="right" if compact else "center")
        elif classic and ident in ("Cover", "Title", "Heading1", "Header", "Subhead", "Small", "Notice"):
            add(props, "jc", val="center")
        if heading:
            add(props, "outlineLvl", val=int(ident[-1]) - 1)
        font = add(style, "rPr")
        add(
            font,
            "rFonts",
            ascii="Times New Roman",
            hAnsi="Times New Roman",
            eastAsia="黑体" if bold else "宋体",
        )
        if bold:
            add(font, "b")
        add(font, "color", val=color)
        add(font, "sz", val=size)
        add(font, "szCs", val=size)
        add(font, "lang", val="en-US", eastAsia="zh-CN")
    return root


def section_properties(parent, cover=False, *, layout=TEMPLATE):
    sect = add(parent, "sectPr")
    if not cover:
        add(sect, "headerReference", type="default").set(R + "id", "rHeader")
        add(sect, "footerReference", type="default").set(R + "id", "rFooter")
    add(sect, "type", val="nextPage")
    add(sect, "pgSz", w=11906, h=16838)
    add(
        sect,
        "pgMar",
        top=1134 if layout == COMPACT else 1474,
        right=1418,
        bottom=1134 if layout == COMPACT else 1474,
        left=1418,
        header=740,
        footer=740,
        gutter=0,
    )
    if not cover:
        add(sect, "pgNumType", start=1)
    return sect


def table(body, widths):
    el = add(body, "tbl")
    props = add(el, "tblPr")
    add(props, "tblW", w=WIDTH, type="dxa")
    borders = add(props, "tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        add(borders, side, val="single", sz=4, color="D8E2E7")
    add(props, "tblLayout", type="fixed")
    margins = add(props, "tblCellMar")
    for side in ("top", "left", "bottom", "right"):
        add(margins, side, w=75 if side in ("top", "bottom") else 120, type="dxa")
    grid = add(el, "tblGrid")
    for width in widths:
        add(grid, "gridCol", w=width)
    return el


def table_row(tbl, widths, row_no):
    row = add(tbl, "tr")
    props = add(row, "trPr")
    add(props, "cantSplit")
    if row_no == 1:
        add(props, "tblHeader")
    for width in widths:
        cell = add(row, "tc")
        props = add(cell, "tcPr")
        add(props, "tcW", w=width, type="dxa")
        add(
            props,
            "shd",
            val="clear",
            fill=INK if row_no == 1 else ("EDF4F7" if row_no % 2 else "FFFFFF"),
        )
        add(props, "vAlign", val="center")
        yield paragraph(cell, "CellHeader" if row_no == 1 else "Cell")


def _properties(mapping):
    custom = ET.Element(CUSTOM + "Properties")
    for i, key in enumerate(
        (
            "export_id",
            "project_id",
            "document_id",
            "draft_sha256",
            "ledger_sha256",
            "kind",
            *(("layout",) if mapping.get("layout_bound") else ()),
        ),
        2,
    ):
        prop = ET.SubElement(
            custom,
            CUSTOM + "property",
            fmtid="{D5CDD505-2E9C-101B-9397-08002B2CF9AE}",
            pid=str(i),
            name="feasi_" + key,
        )
        ET.SubElement(prop, VT + "lpwstr").text = mapping[key]
    return custom


def _serialize(root):
    # Some Office import filters require default OPC namespaces. Avoid
    # ET.register_namespace("", ...) which would race other concurrent exports.
    if root.tag in (PACKAGE+"Relationships", CT+"Types"):
        ns=PACKAGE if root.tag.startswith(PACKAGE) else CT
        out=ET.Element(root.tag[len(ns):],xmlns=ns[1:-1])
        for item in root:
            ET.SubElement(out,item.tag[len(ns):],item.attrib)
        root=out
    return ET.tostring(root,encoding="utf-8",xml_declaration=True)


def package(document, comments, notes, mapping, header, *, media=None, numbering=None):
    content = ET.Element(CT + "Types")
    ET.SubElement(
        content,
        CT + "Default",
        Extension="rels",
        ContentType="application/vnd.openxmlformats-package.relationships+xml",
    )
    ET.SubElement(
        content, CT + "Default", Extension="xml", ContentType="application/xml"
    )
    root_rels = ET.Element(PACKAGE + "Relationships")
    rels = ET.Element(PACKAGE + "Relationships")
    files = {
        "[Content_Types].xml": content,
        "_rels/.rels": root_rels,
        "word/_rels/document.xml.rels": rels,
    }

    def part(path, root, typ, rel_id, rel, top=False):
        files[path] = root
        ET.SubElement(
            content,
            CT + "Override",
            PartName="/" + path,
            ContentType="application/vnd.openxmlformats-officedocument." + typ + "+xml",
        )
        ET.SubElement(
            root_rels if top else rels,
            PACKAGE + "Relationship",
            Id=rel_id,
            Type=REL + "/" + rel,
            Target=path if top else path.removeprefix("word/"),
        )

    part(
        "word/document.xml",
        document,
        "wordprocessingml.document.main",
        "rMain",
        "officeDocument",
        True,
    )
    part(
        "docProps/custom.xml",
        _properties(mapping),
        "custom-properties",
        "rProperties",
        "custom-properties",
        True,
    )
    hdr, ftr, settings = (
        ET.Element(W + "hdr"),
        ET.Element(W + "ftr"),
        ET.Element(W + "settings"),
    )
    run(paragraph(hdr, "Header"), header)
    footer = paragraph(ftr, "Footer")
    run(footer, "第 ")
    field(footer, "PAGE")
    run(footer, "1")
    end_field(footer)
    run(footer, " 页")
    add(settings, "updateFields", val="true")
    parts = [
        ("styles", _styles(mapping["layout"]), "styles"),
        ("settings", settings, "settings"),
        ("header1", hdr, "header"),
        ("footer1", ftr, "footer"),
    ]
    if numbering is not None:
        parts.append(("numbering", numbering, "numbering"))
    if media:
        ET.SubElement(content, CT + "Default", Extension="png", ContentType="image/png")
        for name, data in media.items():
            path = "media/" + name + ".png"
            files["word/" + path] = data
            ET.SubElement(
                rels,
                PACKAGE + "Relationship",
                Id="r" + name,
                Type=REL + "/image",
                Target=path,
            )
    if len(comments) or mapping["kind"] == "review":
        parts.append(("comments", comments, "comments"))
    if len(notes) > 2:
        parts.append(("footnotes", notes, "footnotes"))
    for name, root, rel in parts:
        part(
            "word/" + name + ".xml",
            root,
            "wordprocessingml." + rel,
            "r" + rel.capitalize(),
            rel,
        )
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        for path, root in sorted(files.items()):
            # Fixed ZIP entry timestamps make an identical input reproducible.
            archive.writestr(
                ZipInfo(path),
                root
                if isinstance(root, bytes)
                else _serialize(root),
                compress_type=ZIP_DEFLATED,
            )
    return output.getvalue()
