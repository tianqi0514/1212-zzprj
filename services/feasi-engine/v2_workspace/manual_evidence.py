"""Append a user transcription with its immutable source-page or exact text location.

A manual candidate participates in the existing conflict and selection machinery.
Only a separate fact decision can publish it. No external OCR, network or active content.
"""
from __future__ import annotations
from io import BytesIO
from pathlib import PurePath
import json
import math
import re
import subprocess
import time

from . import assets, intake_fields, intake_pages
from .packs import load_pack, _validate_value, _json_number
from .storage import Problem, access, encode, digest, identifier, require, uid

MAX_EDGE = 1800
MAX_PNG = 12_000_000
PAGED = ("image", "pdf")


def _png(name, raw, number):
    try:
        from PIL import Image, ImageOps
    except ImportError:
        raise Problem(503, "缺少本地图片组件，请下载原件核对") from None
    ext = PurePath(name).suffix.lower()
    if ext == ".pdf":
        raw = intake_pages._run(
            [
                "pdftoppm",
                "-f",
                str(number),
                "-l",
                str(number),
                "-singlefile",
                "-scale-to",
                str(MAX_EDGE),
                "-png",
                "-",
            ],
            raw,
            time.monotonic() + 10,
            MAX_PNG,
        )
        fmt, index = "PNG", 0
    else:
        require(ext in intake_pages.IMAGE_EXTENSIONS, "仅提供图片和 PDF 页图")
        fmt, index = intake_pages._FORMATS[ext], number - 1
    try:
        with Image.open(BytesIO(raw), formats=[fmt]) as image:
            image.seek(index)
            require(image.width * image.height <= intake_pages.MAX_PIXELS, "原图像素超限")
            view = ImageOps.exif_transpose(image).convert("RGBA")
            view.thumbnail((MAX_EDGE, MAX_EDGE))
            # Flatten onto the same white page as the browser. Never forward EXIF/ICC metadata.
            clean = Image.new("RGB", view.size, "white")
            clean.paste(view, mask=view.getchannel("A"))
            png = BytesIO()
            clean.save(png, format="PNG")
            require(0 < png.tell() <= MAX_PNG, "预览图过大，请下载原件")
            return png.getvalue()
    except Image.DecompressionBombError:
        raise ValueError from None


def page(store, actor, pid, source_id, page_no):
    """Render one archived page after access, page index and file digest checks."""
    sid = identifier(source_id)
    require(type(page_no) is int and 1 <= page_no <= intake_pages.MAX_PAGES, "页码无效")
    with store.tx() as db:
        access(db, actor, pid)
        row = db.execute(
            """SELECT 1 FROM v2_anchors WHERE project_id=? AND source_id=?
           AND json_extract(content,'$.kind') IN ('image','pdf')
           AND json_extract(content,'$.page')=? LIMIT 1""",
            (pid, sid, page_no),
        ).fetchone()
        require(row, "原件中没有该页", 404)
    name, raw = assets.download(store, actor, pid, sid)
    try:
        result = _png(name, raw, page_no)
    except (
        OSError,
        EOFError,
        ValueError,
        IndexError,
        SyntaxError,
        OverflowError,
        subprocess.SubprocessError,
    ):
        raise Problem(422, "无法生成页图，请下载原件核对") from None
    with store.tx() as db:
        access(db, actor, pid)
    return result


def _position(anchor, body, quote):
    aid = anchor["id"]
    location = dict(parent_id=aid, parent_text_sha256=anchor["text_sha256"])
    if anchor.get("kind") in PAGED:
        page_no = body.get("page")
        require(
            type(page_no) is int and page_no == anchor.get("page") and "start" not in body, "页码与原件位置不符"
        )
        box = body.get("box")
        require(
            type(box) is list
            and len(box) == 4
            and all(type(n) in (int, float) and 0 <= n <= 1 and math.isfinite(n) for n in box),
            "请在原件上框出取值范围",
        )
        x, y, w, h = box
        require(w > 0 and h > 0 and x + w <= 1 and y + h <= 1, "选框为空或超出页面")
        location.update(page=page_no, box=box)
    else:
        require("page" not in body and "box" not in body, "纯文字材料不支持页图坐标")
        text = anchor["text"]
        if text.strip():
            start = body.get("start")
            require(
                type(start) is int and start >= 0 and text[start : start + len(quote)] == quote,
                "选中文字与归档原文不符，请重新选取",
            )
            end = start + len(quote)
            for pos in (start, end):
                if 0 < pos < len(text):
                    require(not (text[pos - 1].isdigit() and text[pos].isdigit()), "请完整选取原始数值")
            location.update(origin_start=start, origin_end=end)
            for cell in anchor.get("cells", []):
                if cell["start"] <= start and end <= cell["start"] + len(cell["value"]):
                    location.update(cell=cell["ref"])
                    break
        else:
            require(anchor.get("manual") and "start" not in body, "需要原件定位")
    return location


def _matches(anchor, position, quote, field, unit, value):
    """Use the intake number/unit vocabulary, never substring-match 48 inside 148."""
    # Match against the uncut source when it exists. A selection cannot hide
    # the decimal part, a multiplier or the unit to change a fact.
    start = position.get("origin_start", 0)
    text = (anchor["text"] if "origin_start" in position else quote).translate(intake_fields._TRANSLATE)
    for match in intake_fields._NUMBERS.finditer(text):
        if match.start() < start or match.end() > start + len(quote):
            continue
        raw_unit = intake_fields._UNIT.match(text[match.end() : match.end() + 40].lstrip())
        original = raw_unit[0] if raw_unit else unit
        if intake_fields._unit_value(field, original, intake_fields._number(match[0])) == value:
            return True
    return False


def record(store, actor, pid, body):
    require(type(body) is dict, "请提交人工摘录")

    def write(ctx):
        require(
            not set(body)
            - {
                "command_id",
                "expected_revision",
                "source_id",
                "source_sha256",
                "anchor_id",
                "anchor_sha256",
                "field",
                "value",
                "quote",
                "page",
                "box",
                "start",
            },
            "人工摘录包含未知字段",
        )
        db = ctx.db
        sid = identifier(body.get("source_id"))
        aid = identifier(body.get("anchor_id"))
        field = identifier(body.get("field"))
        asset = db.execute(assets._ASSET + " AND a.source_id=?", (pid, sid)).fetchone()
        require(asset and asset["kind"] == "client", "只能从当前项目资料摘录", 404)
        require(
            assets.is_current(db, pid, sid) and body.get("source_sha256") == asset["sha256"],
            "材料版本已变化，请重新定位",
            409,
        )
        original = db.execute(
            "SELECT content FROM v2_anchors WHERE project_id=? AND source_id=? AND anchor_id=?",
            (pid, sid, aid),
        ).fetchone()
        require(original, "没有对应原件位置", 404)
        anchor = json.loads(original[0])
        require(
            anchor["id"] == aid
            and not anchor.get("manual_entry")
            and body.get("anchor_sha256") == anchor["text_sha256"] == digest(anchor["text"].encode()),
            "原文位置已失效，请选择原始材料",
            409,
        )
        try:
            with assets._folder(store, pid) as folder:
                assets._read(folder, asset["sha256"], asset["size"])
        except OSError:
            raise Problem(409, "原件缺失，无法绑定证据") from None
        spec = load_pack(ctx.project["pack_id"])["fields"].get(field)
        require(spec and type(body.get("value")) in (int, float), "请选择项目输入字段并填写数值")
        try:
            value = _json_number(_validate_value(spec, body["value"]))
        except ValueError as exc:
            raise Problem(422, str(exc)) from None
        quote = body.get("quote")
        require(
            type(quote) is str
            and quote.strip()
            and len(quote) <= 600
            and not re.search(r"[\x00-\x08\x0b-\x0c\x0e-\x1f\x7f\ud800-\udfff]", quote),
            "请录入 1 至 600 字的原文摘录",
        )
        position = _position(anchor, body, quote)
        unit = spec["unit"]
        require(_matches(anchor, position, quote, field, unit, value), "摘录未包含对应数值或单位不匹配，请核对原件")
        # Keep original anchor and file bytes untouched. The annotation is independently citable by ID.
        cid = uid()
        new_id = f"{aid}.m{ctx.revision}"
        sha = digest(quote.encode())
        position.update(
            manual_entry=True,
            source_sha256=asset["sha256"],
            source_version=asset["version"],
            recorded_by=ctx.actor,
            work_revision=ctx.revision,
        )
        label = anchor["label"] + " · 人工摘录"
        annotated = dict(
            id=new_id, kind="transcript", label=label, text=quote, text_sha256=sha, **position
        )
        locator = dict(anchor_id=new_id, raw=quote, start=0, end=len(quote), object=label, **position)
        if any(term in quote for term in ("假设", "暂按", "暂定")):
            locator["assumed"] = True
        if any(term in quote for term in ("比选", "建议", "备选")):
            locator["alternative"] = True
        db.execute("INSERT INTO v2_anchors VALUES(?,?,?,?)", (pid, sid, new_id, encode(annotated)))
        db.execute(
            "INSERT INTO v2_candidates VALUES(?,?,?,?,?,?,?,?,?)",
            (pid, field, cid, sid, encode(locator), sha, encode(value), unit, "manual-selection-v1"),
        )
        assets._record_decisions(ctx, None, {field: {cid: (value, unit)}})
        candidate = dict(source_id=sid, candidate_id=cid, field=field, value=value, unit=unit, **locator)
        return dict(anchor=annotated, candidate=candidate)

    return store.command(actor, pid, "manual-evidence", body, write)
