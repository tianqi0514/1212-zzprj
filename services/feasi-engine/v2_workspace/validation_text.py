"""Text-level review checks. Uncertain handwritten quantities remain review items."""
from __future__ import annotations

import json
import re
import unicodedata
from decimal import Decimal

from v2_publish.gate import Block
from . import documents


def normalized(value):
    return re.sub(r"[\s\u200b\ufeff]+", "", unicodedata.normalize("NFC", value or ""))


def compare_quote(edition, quote, source_edition, source_text, *,
                  clause=None, source_clause=None, role=None, source_role=None):
    """Compare an exact sentence or an explicitly isolated anchor, not a fuzzy substring."""
    if not edition or edition != source_edition:
        return {"alert": True, "code": "EDITION_UNKNOWN"}
    if clause != source_clause or role != source_role:
        return {"alert": True, "code": "CLAUSE_MISMATCH"}
    haystack, needle = normalized(source_text), normalized(quote)
    # Be conservative about truncated context. '不得…' must not prove '得…'.
    if not needle or not re.search(r"(?:^|[。！？；])" + re.escape(needle) +
                                   ("" if needle[-1] in "。！？；" else r"(?=$|[。！？；])"), haystack):
        return {"alert": True, "code": "QUOTE_MISMATCH"}
    return {"alert": False}


_DIGITS = dict(zip("零一二三四五六七八九",range(10)), 两=2, 〇=0)
_RADIX = {"十":10,"百":100,"千":1000,"万":10000}
_NUMBER = re.compile(
    r"(?P<number>[0-9０-９]+(?:[,，][0-9０-９]{3})*(?:[.．][0-9０-９]+)?|[零〇一二两三四五六七八九十百千万]+)"
    r"\s*(?P<unit>人[/／]班|㎡[/／]生|元[/／]㎡|万元|个学位|平方米|学位|班|栋|层|名|人|个|㎡|m²|m2|元|亩|[%％])", re.I
)
_BOUNDARY = re.compile(r"[。！？；\n]")
_CLAUSE = re.compile(r"[，,、：:](?![0-9０-９]{3}(?:[,，.．]|\s*[个㎡元]))")
_SIGNAL = re.compile(r"比选|备选|候选|替代方案|原方案|原任务书|调整前|原为|历史|曾为|旧版|本次|确认|采用|采纳|现按|调整为|最终")
_UNITS = {"个学位":"个","学位":"个","m²":"㎡","m2":"㎡","平方米":"㎡","名":"人","％":"%"}


def _value(raw):
    token = unicodedata.normalize("NFKC",raw).replace(",","")
    if len(token)>36:
        return None
    if token[0].isdigit():
        n=Decimal(token)
        return int(n) if n == n.to_integral_value() else float(n)
    if all(c in _DIGITS for c in token):
        return int("".join(str(_DIGITS[c]) for c in token))
    total=part=pending=0
    for char in token:
        if char in _DIGITS:
            pending=_DIGITS[char]
        elif char=="万":
            total += (part + pending or 1)*10000
            pending=part=0
        else:
            part+=(pending or 1)*_RADIX[char]
            pending=0
    return total+part+pending


def _role(prefix):
    signal = _SIGNAL.findall(_CLAUSE.split(prefix)[-1])
    if not signal:
        return "current"
    if signal[-1] in ("比选","备选","候选","替代方案"):
        return "alternative"
    if signal[-1] in ("原方案","原任务书","调整前","原为","历史","曾为","旧版"):
        return "history"
    return "current"


def _key(specs, unit, prefix):
    if unit == "人" and re.search("每班|班额",prefix):
        unit="人/班"
    by_unit = [k for k,v in specs.items() if v["unit"]==unit]
    if len(by_unit)==1:
        return by_unit[0]
    matches=[k for k in by_unit if specs[k]["label"] in prefix]
    return max(matches,key=lambda k:prefix.rfind(specs[k]["label"]),default=None)


def manual_findings(text, specs=None):
    """Return literal ranges only. The caller replaces each structured atom with one U+FFFC."""
    result=[]
    start=0
    for end in [m.end() for m in _BOUNDARY.finditer(text)]+[len(text)]:
        sentence=text[start:end]
        for match in _NUMBER.finditer(sentence):
            prefix=sentence[:match.start()]
            token=match["unit"].replace("／","/")
            unit=_UNITS.get(token,token)
            if (unit=="条" or (unit=="班" and re.search(r"第\s*$",prefix))
                    or (unit=="个" and sentence[match.end():].startswith(("项目","章节","条款")))):
                continue
            field=_key(specs or {},unit,prefix)
            result.append(dict(start=start+match.start(),end=start+match.end(),text=match[0],
                               value=_value(match["number"]),unit=unit,field=field,role=_role(prefix),
                               sentence=sentence.replace("\ufffc","").strip()))
        start=end
    return result


def check_prose(text, approved, alternative=None, source_bound=False):
    wrong=[]
    unsupported=[]
    for item in manual_findings(text):
        if item["unit"]!="班":
            continue
        number=item["value"]
        if item["role"] in ("history","alternative"):
            if not source_bound or (alternative is not None and number!=alternative):
                unsupported.append(item)
        elif number!=approved:
            wrong.append(item)
        elif not source_bound:
            unsupported.append(item)
    return {"contradiction": bool(wrong), "conflicts": wrong, "unverified": unsupported}


def body_kind(node):
    if node.get("type") in ("orderedList","bulletList","table"):
        kinds={body_kind(p) for p,_ in documents.paragraphs(node)}
        return "body" if "body" in kinds else "citation" if "citation" in kinds else "empty"
    if node.get("type")!="paragraph":
        return "empty"
    inline=node.get("content") or []
    if any(p.get("type")=="metric" and p.get("attrs",{}).get("field") for p in inline):
        return "body"
    text="".join(p.get("text","") for p in inline if p.get("type")=="text")
    prose=re.sub(r"〔\s*\d+\s*〕","",text)
    if any(c.isalnum() for c in prose):
        return "body"
    return "citation" if any(p.get("type")=="source" for p in inline) or prose!=text else "empty"


def can_promote(blocks, errors, requested="FULL"):
    """Content precondition only. Final issue still requires the independent server gate."""
    if requested not in ("SKELETON","CORE","FULL") or not blocks:
        return False
    for err in errors:
        if not isinstance(err, dict) or err.get("severity") not in ("info","warn","block"):
            return False
        if err["severity"]=="block" or "generation" in err.get("stages", ()):
            return False
        if requested=="FULL" and "final" in err.get("stages", ()):
            return False
    good=False
    for b in blocks:
        if isinstance(b,Block):
            if b.stale or (requested=="FULL" and not b.rendered.strip()):
                return False
            b=json.loads(b.source)
        if not isinstance(b, dict) or b.get("type") not in tuple(documents.BLOCK_KINDS):
            return False
        if requested=="FULL" and any(n["type"]=="blank" for n in documents.inline_nodes(b)):
            return False
        good |= body_kind(b)=="body"
    return good
