"""Conservative local candidate extraction. A match is never a fact decision."""
from __future__ import annotations

from decimal import Decimal
import re

UNITS = {
    "classes": "班",
    "size": "人/班",
    "area": "㎡",
    "land": "㎡",
    "price": "元/㎡",
    "total_floors": "层",
    "highest_teaching_floor": "层",
    "buildings": "栋",
    "unit_area": "㎡/栋",
    "unit_cost": "元/㎡",
    "occupancy": "%",
}
_PARK = {"buildings", "unit_area", "unit_cost", "occupancy"}
_PACK_FIELDS = {"edu-school": UNITS.keys() - _PARK, "demo-park": _PARK}
_LABELS = {
    "buildings": r"厂房(?:栋数|数量|共)?|标准厂房数量",
    "unit_area": r"(?:每栋|单栋)(?:厂房)?(?:建筑)?面积",
    "occupancy": r"(?:预计)?出租率(?:假设)?",
    "unit_cost": r"厂房(?:建安单价|单方造价)(?:假设)?",
    "highest_teaching_floor": r"(?:主要)?教学用房(?:的)?最高(?:所在楼?层(?:数)?|设置楼?层|层数?|楼层)?",
    "total_floors": r"(?:建筑|教学楼)?总层数|(?:建筑|教学楼)层数|教学楼(?:地上)?",
    "area": r"地上(?:总)?(?:建筑)?面积",
    "land": r"(?:建设|规划|项目)?(?:总)?用地(?:总)?面积|总用地",
    "price": r"(?:地上)?(?:建筑安装工程单价|建安(?:工程费?|费)?(?:综合)?单价|(?:建安)?单方造价|单方建安费|建安费单价)(?:假设)?",
    "classes": r"(?:教学)?班(?:级)?数(?:量)?|办学规模|建设规模|教学班",
    "size": r"每班(?:学生)?(?:人数|学生数)?|班额|班均人数|每个班",
}
_AREA = r"(?:平方米|平米|㎡|m[2²])"
_COST = rf"(?:万?元[/／每]{{1}}{_AREA}|万?元)"
_SURFACE = rf"(?:万?{_AREA}|公顷|ha)"
_UNIT = re.compile(
    rf"{_COST}|{_SURFACE}(?:[/／]栋)?|栋|[%％]|(?:个)?(?:教学)?班|人(?:[/／]班)?|层", re.I
)
_TAIL = r"(?:暂定|暂按|拟按|拟设|设置在|设在|位于|确定为|调整为|共计|计划|采用|设计为|定为|为|按|拟|取|达|约|是|共|计|在|至|第|[:：=]){0,4}"
_KEYS = {
    k: re.compile(rf"(?:{v})(?:[（(]({_UNIT.pattern})[）)])?{_TAIL}$", re.I)
    for k, v in _LABELS.items()
}
_TABLE_KEYS = {
    k: re.compile(rf"(?:{v})(?:[（(/]({_UNIT.pattern})[）)]?)?$", re.I)
    for k, v in _LABELS.items()
}
_TRANSLATE = str.maketrans("０１２３４５６７８９，．", "0123456789,.")
_DIGITS = "零一二三四五六七八九"
_NUMBERS = re.compile(
    r"(?<![\d.负第+\-－～~])(?:\d{1,3}(?:,\d{3}){1,3}|\d{1,10})(?:\.\d{1,6})?(?!\d|\.\d)"
    r"|(?<=第)(?:\d{1,3})(?!\d)|[一二三四五六七八九十百零两]{1,7}"
)
_EXCLUSION = re.compile(r"不得|严禁|不应|不少于|不超过|超过|上限|下限|至多|至少|不可|不低于|未采用|[<>≤≥～~－]")
_DATE = re.compile(r"(?:19|20)\d\d[-年/.]\d{1,2}[-月/.]\d{1,2}日?")
_OBJECT = re.compile(
    r"(?:[A-Za-z\d一二三四五六七八九]+(?:号|#)?)?(?:教学楼|综合楼|实验楼|教学用房|小学部|初中部|高中部)"
)
_LIMIT = 2000


def _number(raw):
    if raw[0].isdigit():
        return Decimal(raw.replace(",", ""))
    raw = raw.replace("两", "二")
    if not re.fullmatch(r"(?:[一二三四五六七八九]百零?)?(?:[一二三四五六七八九]?十)?[一二三四五六七八九]?", raw):
        return None
    result = 0
    for marker, scale in [("百", 100), ("十", 10)]:
        if marker in raw:
            digit, raw = raw.split(marker)
            result += (_DIGITS.index(digit) if digit else 1) * scale
            raw = raw.lstrip("零")
    return Decimal(result + (_DIGITS.index(raw) if raw else 0))


def _unit_value(field, unit, number):
    if number is None:
        return None
    if field == "occupancy":
        if unit not in ("%", "％") or not 0 <= number <= 100:
            return None
        return int(number) if number == int(number) else float(number)
    if number <= 0:
        return None
    if field in ("land", "area", "unit_area"):
        if field == "unit_area":
            unit = unit.removesuffix("/栋").removesuffix("／栋")
        if not re.fullmatch(_SURFACE, unit, re.I):
            return None
        if unit.lower() in ("公顷", "ha") or unit.startswith("万"):
            number *= 10000
    elif field in ("price", "unit_cost"):
        if not re.fullmatch(_COST, unit, re.I):
            return None
        if unit.startswith("万"):
            number *= 10000
    elif number % 1 or (
        unit
        and not (
            (field == "buildings" and unit == "栋")
            or (field == "classes" and unit.endswith("班") and not unit.startswith("人"))
            or (field == "size" and unit.startswith("人"))
            or (field.endswith(("floor", "floors")) and unit == "层")
        )
    ):
        return None
    elif number > 9999:
        return None
    if number > 10 ** 12:
        return None
    return int(number) if number == int(number) else float(number)


def _text_candidates(text, hint=None):
    """Match normalized text but give offsets into the unmodified anchor."""
    indices = [i for i, c in enumerate(text) if not c.isspace()]
    compact = "".join(text[i] for i in indices).translate(_TRANSLATE)
    for m in _NUMBERS.finditer(compact):
        left = compact[max(0, m.start() - 55) : m.start()]
        right = compact[m.end() : m.end() + 24]
        clause = re.split("[,。；;!?！？]", left)[-1]
        if (
            _EXCLUSION.search(clause)
            or re.match(r"[-－～~至到]\d", right)
            or re.search(r"\d(?:班|人|层)?[至到]$", left)
        ):
            continue
        suffix = _UNIT.match(right)
        unit = suffix[0] if suffix else ""
        after = right[len(unit) :]
        if after.startswith(
            (
                "以上",
                "以下",
                "以内",
                "不少于",
                "至",
                "～",
                "~",
                "－",
                "/生",
                "／生",
                "/人",
                "／人",
                "/班",
                "／班",
            )
        ):
            continue
        field, inferred = None, None
        for key, pattern in _KEYS.items():
            label = pattern.search(left)
            if label:
                field, inferred = key, label[1]
                break
        if not field and hint and not left.strip("第") and not after:
            field, inferred = hint
        if not field and unit == "栋" and after.startswith(("厂房", "标准厂房")):
            field = "buildings"
        if (
            not field
            and unit in ("班", "教学班", "个教学班", "个班")
            and not left.endswith(("年级", "第", "每", "分为"))
        ):
            field = "classes"
        if (
            not field
            and left.endswith(("单价", "单价为", "单价假设", "单价："))
            and unit.startswith("元/")
        ):
            field = "price"
        if not field and unit in ("人/班", "人／班"):
            field = "size"
        if not field or (not unit and after and after[0] not in ",。；;）)"):
            continue
        if field in ("area", "land") and (
            "生均" in clause or "人均" in clause or "每生" in clause
        ):
            continue
        if field == "total_floors" and left.endswith("教学楼") and unit != "层":
            continue
        if not unit and field in ("area", "land", "price") and not inferred:
            continue
        value = _unit_value(field, unit or inferred or "", _number(m[0]))
        if value is None:
            continue
        start, end = indices[m.start()], indices[m.end() + len(unit) - 1] + 1
        result = dict(
            field=field,
            value=value,
            unit=UNITS[field],
            raw=text[start:end],
            start=start,
            end=end,
            status="proposed",
        )
        if "假设" in clause or "暂按" in clause or "暂定" in clause:
            result["assumed"] = True
        if "备选" in clause or "比选" in clause or "建议" in clause:
            result["alternative"] = True
        subject = _OBJECT.search(clause)
        if subject:
            result["object"] = subject[0]
        yield result


def _table_candidates(anchor, headers):
    """Keep cell coordinates and evidence of any header supplying the unit or label."""
    cells = [c for c in anchor["cells"] if not c.get("manual") and c["value"].strip()]
    labels, units = {}, {}
    spans = {cell["column"]: cell.get("span", 1) for cell in cells}
    for cell in cells:
        content = "".join(cell["value"].split())
        if _EXCLUSION.search(content) or content.startswith(("生均", "人均", "每生")):
            continue
        for key, pattern in _TABLE_KEYS.items():
            match = pattern.search(content)
            if match:
                labels[cell["column"]] = (key, match[1])
                break
        if _UNIT.fullmatch(content):
            units[cell["column"]] = content
    if headers and units and len(cells) == len(units):
        for col, unit in units.items():
            if col in headers:
                (field, _), origin, *_ = headers[col]
                headers[col] = ((field, unit), origin, anchor["id"])
        anchor["unit_row"] = True
        return
    if labels and not any(
        re.search(r"[0-9０-９]", re.sub(r"m2", "", c["value"], flags=re.I)) for c in cells
    ):
        headers.clear()
        headers.update({col: (hint, anchor["id"]) for col, hint in labels.items()})
        anchor["header"] = True
        return
    if headers:
        anchor["header_anchor"] = next(iter(headers.values()))[1]
    for cell in cells:
        col = cell["column"]
        if col in labels or col in units:
            continue
        previous = max((i for i in labels if i < col), default=None)
        hint = None
        adjacent = previous + spans[previous] if previous else None
        if previous and (
            col == adjacent or (col == adjacent + 1 and adjacent in units)
        ):
            field, inferred = labels[previous]
            hint = field, inferred or units.get(adjacent) or units.get(col + 1)
        elif col in headers:
            hint = headers[col][0]
        for item in _text_candidates(cell["value"], hint):
            item["start"] += cell["start"]
            item["end"] += cell["start"]
            item["cell"] = cell["ref"]
            if col in headers:
                item["header_anchor"] = headers[col][1]
                if len(headers[col]) > 2:
                    item["unit_anchor"] = headers[col][2]
            yield item


def candidates(anchors, warnings, pack_id="edu-school"):
    allowed = _PACK_FIELDS.get(pack_id, set())
    result, values, tables = [], {}, {}
    for anchor in anchors:
        if anchor.get("manual"):
            continue
        rows = (
            _table_candidates(anchor, tables.setdefault(anchor["table_id"], {}))
            if "cells" in anchor
            else _lines(anchor["text"])
        )
        date = _DATE.search(anchor["text"])
        for candidate in rows:
            if pack_id == "demo-park" and candidate["field"] == "price":
                candidate["field"] = "unit_cost"
            if candidate["field"] not in allowed:
                continue
            if len(result) >= _LIMIT:
                raise ValueError("候选条目过多，请拆分提交")
            candidate["anchor_id"] = anchor["id"]
            if date:
                candidate["date_hint"] = date[0]
            if anchor.get("ocr"):
                candidate["ocr"] = anchor["ocr"]
            result.append(candidate)
            values.setdefault(candidate["field"], set()).add(candidate["value"])
    for item in result:
        if len(values[item["field"]]) > 1:
            item["conflict"] = True
    if any(len(v) > 1 for v in values.values()):
        warnings.append("同一指标存在多组取值，请按对象、口径和方案分别核对")
    return result


def _lines(text):
    pos = 0
    for line in text.splitlines(keepends=True):
        for item in _text_candidates(line):
            item["start"] += pos
            item["end"] += pos
            yield item
        pos += len(line)
