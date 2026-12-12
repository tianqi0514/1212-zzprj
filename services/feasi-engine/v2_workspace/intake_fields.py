"""Conservative local candidate extraction. A match is never a fact decision."""
from __future__ import annotations

from decimal import Decimal
import json
from pathlib import Path
import re

from .packs import load_pack

_TAIL = r"(?:暂定|暂按|拟按|拟设|设置在|设在|位于|确定为|调整为|共计|计划|采用|设计为|定为|为|按|拟|取|达|约|是|共|计|在|至|第|[:：=]){0,4}"
_TRANSLATE = str.maketrans("０１２３４５６７８９，．", "0123456789,.")
_DIGITS = "零一二三四五六七八九"
_NUMBERS = re.compile(
    r"(?<![\d.负第+\-－～~])(?:\d{1,3}(?:,\d{3}){1,3}|\d{1,10})(?:\.\d{1,6})?(?!\d|\.\d)"
    r"|(?<=第)(?:\d{1,3})(?!\d)|[一二三四五六七八九十百零两]{1,7}"
)
_EXCLUSION = re.compile(r"不得|严禁|不应|不少于|不超过|超过|上限|下限|至多|至少|不可|不低于|未采用|[<>≤≥～~－]")
_DATE = re.compile(r"(?:19|20)\d\d[-年/.]\d{1,2}[-月/.]\d{1,2}日?")
_LIMIT = 2000


def _choices(words):
    """Only literal labels and units are accepted, longest first."""
    if not words or any(not isinstance(w, str) or not w for w in words):
        raise ValueError("提取词表不能为空")
    return "(?:" + "|".join(map(re.escape, sorted(words, key=len, reverse=True))) + ")"


def _load_profiles(directory):
    """Installed sidecars are separate from the immutable project pack digest."""
    profiles, vocabulary = {}, set()
    for file in sorted(directory.glob("*.json")):
        if file.is_symlink():
            raise ValueError("提取配置不能使用符号链接")
        pack = load_pack(file.stem)
        profile = json.loads(file.read_text("utf-8"))
        if profile["version"] != pack["version"]:
            raise ValueError("提取配置与行业包版本不符")
        for key, rule in profile["fields"].items():
            spec = pack["fields"].get(key)
            if (
                not spec
                or rule["unit"] != spec["unit"]
                or rule["type"] not in ("integer", "decimal", "percent")
                or (rule["type"] == "integer") != spec["integer"]
            ):
                raise ValueError(f"提取字段、单位或类型与行业包不符：{key}")
            scales = {}
            for factor, words in profile["units"][rule["unit"]].items():
                if not re.fullmatch(r"[1-9][0-9]{0,11}", factor):
                    raise ValueError("提取单位倍率无效")
                for word in words:
                    word = word.lower()
                    if word in scales:
                        raise ValueError("提取单位别名重复")
                    scales[word] = int(factor)
            if scales.get(spec["unit"].lower()) != 1:
                raise ValueError("缺少原值单位")
            vocabulary.update(scales)
            rule["scales"] = scales
        if nouns := profile.get("objects"):
            profile["object"] = re.compile(
                r"(?:[A-Za-z\d一二三四五六七八九]+(?:号|#)?)?" + _choices(nouns)
            )
        profiles[file.stem] = profile

    # Recognize even out-of-scope units so a different quantity cannot be
    # accepted as a unitless integer. Manual evidence uses this vocabulary too.
    units = _choices(sorted(vocabulary)) if vocabulary else "(?!)"
    for profile in profiles.values():
        for rule in profile["fields"].values():
            label = _choices(rule["aliases"])
            rule["text"] = re.compile(rf"{label}(?:[（(]({units})[）)])?{_TAIL}$", re.I)
            rule["table"] = re.compile(rf"{label}(?:[（(/]({units})[）)]?)?$", re.I)
    return profiles, re.compile(units, re.I)


_PROFILES, _UNIT = _load_profiles(Path(__file__).parent / "industry" / "intake")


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


def _unit_value(field, unit, number, *, rule=None):
    if number is None:
        return None
    if rule is None:
        # Legacy manual selections have a field and a unit, but no pack ID.
        # Reject ambiguous conversions rather than guessing an industry.
        matches = [
            p["fields"][field]
            for p in _PROFILES.values()
            if field in p["fields"] and unit.lower() in p["fields"][field]["scales"]
        ]
        if (
            len({(r["type"], r["unit"], r["scales"][unit.lower()]) for r in matches})
            != 1
        ):
            return None
        rule = matches[0]
    kind = rule["type"]
    if unit or kind != "integer":
        scale = rule["scales"].get(unit.lower())
        if not scale:
            return None
        number *= scale
    if kind == "percent":
        if not 0 <= number <= 100:
            return None
    elif number <= 0 or number > 10 ** 12:
        return None
    elif kind == "integer" and (number % 1 or number > 9999):
        return None
    return int(number) if number == int(number) else float(number)


def _fallback(fields, left, unit, after):
    for key, rule in fields.items():
        check = rule.get("fallback")
        if not check or unit.lower() not in check["units"]:
            continue
        if check.get("before") and not left.endswith(tuple(check["before"])):
            continue
        if left.endswith(tuple(check.get("except_before", ()))):
            continue
        if check.get("after") and not after.startswith(tuple(check["after"])):
            continue
        return key
    return None


def _text_candidates(text, profile, hint=None):
    """Match normalized text but give offsets into the unmodified anchor."""
    fields = profile["fields"]
    indices = [i for i, c in enumerate(text) if not c.isspace()]
    compact = "".join(text[i] for i in indices).translate(_TRANSLATE)
    for m in _NUMBERS.finditer(compact):
        left = compact[max(0, m.start() - 55) : m.start()]
        right = compact[m.end() : m.end() + 24]
        clause = re.split("[,。；;!?！？]", left)[-1]
        if (
            _EXCLUSION.search(clause)
            or re.match(r"[-－～~至到]\d", right)
            or re.search(rf"\d{_UNIT.pattern}?[至到]$", left, re.I)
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
                *profile.get("exclude_suffixes", ()),
            )
        ):
            continue
        field, inferred = None, None
        for key, rule in fields.items():
            label = rule["text"].search(left)
            if label:
                field, inferred = key, label[1]
                break
        if not field and hint and not left.strip("第") and not after:
            field, inferred = hint
        if not field:
            field = _fallback(fields, left, unit, after)
        if not field or (not unit and after and after[0] not in ",。；;）)"):
            continue
        rule = fields[field]
        if any(word in clause for word in rule.get("exclude", ())):
            continue
        if not unit and left.endswith(tuple(rule.get("require_explicit_after", ()))):
            continue
        value = _unit_value(field, unit or inferred or "", _number(m[0]), rule=rule)
        if value is None:
            continue
        start, end = indices[m.start()], indices[m.end() + len(unit) - 1] + 1
        result = dict(
            field=field,
            value=value,
            unit=rule["unit"],
            raw=text[start:end],
            start=start,
            end=end,
            status="proposed",
        )
        if "假设" in clause or "暂按" in clause or "暂定" in clause:
            result["assumed"] = True
        if "备选" in clause or "比选" in clause or "建议" in clause:
            result["alternative"] = True
        subject = profile.get("object") and profile["object"].search(clause)
        if subject:
            result["object"] = subject[0]
        yield result


def _table_candidates(anchor, headers, profile, *, extract=True):
    """Keep cell coordinates and evidence of any header supplying the unit or label."""
    cells = [c for c in anchor["cells"] if not c.get("manual") and c["value"].strip()]
    labels, units = {}, {}
    spans = {cell["column"]: cell.get("span", 1) for cell in cells}
    for cell in cells:
        content = "".join(cell["value"].split())
        if _EXCLUSION.search(content):
            continue
        for key, rule in profile["fields"].items():
            if any(word in content for word in rule.get("exclude", ())):
                continue
            match = rule["table"].search(content)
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
        re.search(r"[0-9０-９]", _UNIT.sub("", c["value"])) for c in cells
    ):
        headers.clear()
        headers.update({col: (hint, anchor["id"]) for col, hint in labels.items()})
        anchor["header"] = True
        return
    if headers:
        anchor["header_anchor"] = next(iter(headers.values()))[1]
    if not extract:
        return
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
        for item in _text_candidates(cell["value"], profile, hint):
            item["start"] += cell["start"]
            item["end"] += cell["start"]
            item["cell"] = cell["ref"]
            if col in headers:
                item["header_anchor"] = headers[col][1]
                if len(headers[col]) > 2:
                    item["unit_anchor"] = headers[col][2]
            yield item


def candidates(anchors, warnings, pack_id="edu-school", *, extract=True):
    profile = _PROFILES.get(pack_id)
    if not profile:
        if extract:
            warnings.append("行业包未配置候选提取，请手工核对原文")
        return []
    result, values, tables = [], {}, {}
    for anchor in anchors:
        if anchor.get("manual"):
            continue
        rows = (
            _table_candidates(
                anchor, tables.setdefault(anchor["table_id"], {}), profile, extract=extract
            )
            if "cells" in anchor
            else (_lines(anchor["text"], profile) if extract else ())
        )
        date = _DATE.search(anchor["text"])
        for candidate in rows:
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


def _lines(text, profile):
    pos = 0
    for line in text.splitlines(keepends=True):
        for item in _text_candidates(line, profile):
            item["start"] += pos
            item["end"] += pos
            yield item
        pos += len(line)
