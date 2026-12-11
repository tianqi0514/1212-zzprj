from __future__ import annotations

import base64
import json
import logging
import os
import re
import socket
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

from db import DEFAULT_DB_PATH, get_conn, utc_now

_VISION_400_WARNED = False

VALID_304_SECTIONS = {
    "sec.01", "sec.02", "sec.03", "sec.04", "sec.05",
    "sec.05.2.1", "sec.05.2.2", "sec.05.2.3", "sec.05.2.4", "sec.05.2.5",
    "sec.05.2.6", "sec.05.2.7", "sec.05.2.8", "sec.05.2.9",
    "sec.06", "sec.07", "sec.08", "sec.09", "sec.10",
}

VALID_PARAM_TYPES = {
    "mandatory_clause",
    "numeric_limit",
    "process_rule",
    "repeal_notice",
    "scope_boundary",
}

ENTITY_KEYS = (
    "org_names",
    "campus_and_centers",
    "buildings",
    "districts_and_plots",
    "nearby_schools",
    "roads",
)


def load_deepseek_key() -> str:
    dsh_home = os.environ.get("DSH_HOME", "/data/tianqi-1209-写作/dsh-home")
    cred_path = Path(dsh_home) / ".credentials.yaml"
    if not cred_path.exists():
        cred_path = Path("/data/tianqi-1209-写作/dsh-home/.credentials.yaml")
    if cred_path.exists():
        doc = yaml.safe_load(cred_path.read_text("utf-8")) or {}
        key = (doc.get("refs") or {}).get("DEEPSEEK_API_KEY")
        if key:
            return str(key).strip()
    return os.environ.get("DEEPSEEK_API_KEY", "").strip()


def _strip_json_fences(raw: str) -> str:
    s = (raw or "").strip()
    if not s:
        return ""
    fence = re.search(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", s, flags=re.IGNORECASE)
    if fence:
        return fence.group(1).strip()
    if s.startswith("{") and s.endswith("}") and not s.startswith("{{"):
        return s
    # Prefer opening `{"` to avoid matching Jinja `{{ facts.xxx }}` in any preamble
    m_obj = re.search(r'\{\s*"', s)
    first = m_obj.start() if m_obj else s.find("{")
    last = s.rfind("}")
    if first != -1 and last != -1 and last > first:
        return s[first : last + 1]
    return s


def _extract_valid_json_obj(raw: str) -> Optional[Dict[str, Any]]:
    s = (raw or "").strip()
    if not s:
        return None
    # 1. Try fenced json blocks first (last block wins if reasoning precedes final answer)
    fences = re.findall(r"```(?:json)?\s*([\s\S]*?)```", s, flags=re.IGNORECASE)
    for blk in reversed(fences):
        blk = blk.strip()
        if blk.startswith("{"):
            try:
                obj = json.loads(blk)
                if isinstance(obj, dict):
                    return obj
            except Exception:
                pass
    # 2. Direct parse if clean JSON object
    if s.startswith("{") and not s.startswith("{{"):
        try:
            obj = json.loads(s)
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
    # 3. Scan every `{"` using raw_decode so Jinja `{{ facts.x }}` never breaks parsing
    dec = json.JSONDecoder()
    starts = [m.start() for m in re.finditer(r'\{\s*"', s)]
    for pos in reversed(starts):
        try:
            obj, _ = dec.raw_decode(s, pos)
            if isinstance(obj, dict):
                return obj
        except Exception:
            continue
    return None


def _parse_json_response(data: Dict[str, Any]) -> Dict[str, Any]:
    choices = data.get("choices") or []
    if not choices:
        raise ValueError("LLM 响应缺少 choices")
    msg = choices[0].get("message") or {}
    content = (msg.get("content") or "").strip()
    if content:
        obj = _extract_valid_json_obj(content)
        if obj is not None:
            return obj
    reasoning = (msg.get("reasoning_content") or "").strip()
    if reasoning:
        obj = _extract_valid_json_obj(reasoning)
        if obj is not None:
            return obj
    if not content:
        raise ValueError("LLM 返回内容为空")
    cleaned = _strip_json_fences(content)
    return json.loads(cleaned)


def _post_chat_completions(
    payload: Dict[str, Any],
    timeout: int = 120,
    retries: int = 3,
    model_cfg: Optional[Dict[str, Any]] = None,
    token_counter: Optional[Dict[str, int]] = None,
) -> Dict[str, Any]:
    eff_payload = dict(payload)
    if model_cfg is not None:
        api_key = str(model_cfg.get("effective_api_key") or model_cfg.get("api_key") or "").strip()
        if not api_key and not model_cfg.get("is_free_local"):
            api_key = load_deepseek_key()
        if not api_key and not model_cfg.get("is_free_local"):
            raise RuntimeError(f"模型 {model_cfg.get('display_name') or model_cfg.get('model_id')} 未配置 API Key")
        api_base = str(model_cfg.get("base_url") or "https://api.deepseek.com/v1").rstrip("/")
        eff_payload["model"] = str(model_cfg.get("model_id") or eff_payload.get("model") or "deepseek-chat")
    else:
        api_key = load_deepseek_key()
        if not api_key:
            raise RuntimeError("未配置 DEEPSEEK_API_KEY")
        api_base = os.environ.get("DEEPSEEK_API_BASE", "https://api.deepseek.com").rstrip("/")

    model_name_lower = str(eff_payload.get("model") or "").lower()
    if "reasoner" in model_name_lower:
        eff_payload.pop("response_format", None)
        eff_payload.pop("temperature", None)
    elif "deepseek-flash" in model_name_lower and "thinking" not in eff_payload:
        # Disable hidden reasoning tokens by default on deepseek-flash so strict JSON calls never exhaust max_tokens on thinking
        eff_payload["thinking"] = {"type": "disabled"}
    elif model_cfg and model_cfg.get("is_free_local") and "frequency_penalty" not in eff_payload:
        eff_payload["frequency_penalty"] = 0.03

    url = f"{api_base}/chat/completions"
    timeout_sec = max(int(timeout), 30)
    headers: Dict[str, str] = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    last_err: Optional[Exception] = None
    stripped_rf = False
    for attempt in range(retries):
        req = urllib.request.Request(
            url,
            data=json.dumps(eff_payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
                raw_body = resp.read().decode("utf-8")
            data = json.loads(raw_body)
            if token_counter is not None:
                token_counter["calls"] = int(token_counter.get("calls", 0)) + 1
                if isinstance(data.get("usage"), dict):
                    u = data["usage"]
                    pt = int(u.get("prompt_tokens") or 0)
                    ct = int(u.get("completion_tokens") or 0)
                    tt = int(u.get("total_tokens") or (pt + ct))
                    token_counter["prompt_tokens"] = int(token_counter.get("prompt_tokens", 0)) + pt
                    token_counter["completion_tokens"] = int(token_counter.get("completion_tokens", 0)) + ct
                    token_counter["total_tokens"] = int(token_counter.get("total_tokens", 0)) + tt
                    budget = int(token_counter.get("budget_limit") or 0)
                    if budget > 0 and token_counter["total_tokens"] > budget:
                        raise RuntimeError(f"超出模型 Token 预算上限 ({token_counter['total_tokens']} > {budget})")
            return _parse_json_response(data)
        except urllib.error.HTTPError as e:
            last_err = e
            body = ""
            try:
                body = e.read().decode("utf-8", errors="ignore")[:300]
            except Exception:
                pass
            if e.code == 400 and not stripped_rf and ("response_format" in eff_payload or "temperature" in eff_payload):
                # Retry once without response_format for OpenAI-compat servers that disallow json_object
                eff_payload.pop("response_format", None)
                stripped_rf = True
                continue
            if e.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                time.sleep(1.5 * (2 ** attempt))
                continue
            raise RuntimeError(f"LLM HTTP {e.code}: {body}") from e
        except (urllib.error.URLError, TimeoutError, socket.timeout, json.JSONDecodeError, ValueError) as e:
            last_err = e
            if attempt < retries - 1:
                time.sleep(1.5 * (2 ** attempt))
                continue
            raise RuntimeError(f"LLM 请求失败: {e}") from e
    raise RuntimeError(f"LLM 请求失败: {last_err}")


def call_deepseek_json(
    system_prompt: str,
    user_prompt: str,
    max_tokens: int = 4096,
    model: str = "deepseek-chat",
    timeout: int = 120,
    retries: int = 3,
    model_cfg: Optional[Dict[str, Any]] = None,
    token_counter: Optional[Dict[str, int]] = None,
    temperature: float = 0.0,
) -> Dict[str, Any]:
    if token_counter is not None:
        budget = int(token_counter.get("budget_limit") or 0)
        if budget > 0 and int(token_counter.get("total_tokens", 0)) >= budget:
            raise RuntimeError(f"已达模型 Token 预算上限 ({token_counter.get('total_tokens', 0)} >= {budget})")
    eff_model = str(model_cfg["model_id"]) if model_cfg else model
    payload: Dict[str, Any] = {
        "model": eff_model,
        "temperature": float(temperature),
        "max_tokens": max(int(max_tokens), 256),
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    return _post_chat_completions(
        payload,
        timeout=timeout,
        retries=retries,
        model_cfg=model_cfg,
        token_counter=token_counter,
    )


def call_deepseek_vision_json(
    system_prompt: str,
    user_text: str,
    image_paths: List[str],
    max_tokens: int = 4096,
    model: str = "deepseek-chat",
    timeout: int = 150,
    retries: int = 3,
    model_cfg: Optional[Dict[str, Any]] = None,
    token_counter: Optional[Dict[str, int]] = None,
    temperature: float = 0.0,
) -> Dict[str, Any]:
    if token_counter is not None:
        budget = int(token_counter.get("budget_limit") or 0)
        if budget > 0 and int(token_counter.get("total_tokens", 0)) >= budget:
            raise RuntimeError(f"已达模型 Token 预算上限 ({token_counter.get('total_tokens', 0)} >= {budget})")
    # Never send image_url when target model does not support vision
    if model_cfg is not None and not bool(model_cfg.get("supports_vision")):
        return call_deepseek_json(
            system_prompt,
            user_text,
            max_tokens=max_tokens,
            model=str(model_cfg.get("model_id") or model),
            timeout=timeout,
            retries=retries,
            model_cfg=model_cfg,
            token_counter=token_counter,
            temperature=temperature,
        )

    content: List[Dict[str, Any]] = [{"type": "text", "text": user_text}]
    valid_images = 0
    for img_path in image_paths:
        p = Path(img_path)
        if not p.exists() or not p.is_file():
            continue
        b64 = base64.b64encode(p.read_bytes()).decode("ascii")
        content.append(
            {
                "type": "image_url",
                "image_url": {"url": f"data:image/png;base64,{b64}"},
            }
        )
        valid_images += 1
    if valid_images == 0:
        return call_deepseek_json(
            system_prompt,
            user_text,
            max_tokens=max_tokens,
            model=model,
            timeout=timeout,
            retries=retries,
            model_cfg=model_cfg,
            token_counter=token_counter,
            temperature=temperature,
        )

    eff_model = str(model_cfg["model_id"]) if model_cfg else model
    payload: Dict[str, Any] = {
        "model": eff_model,
        "temperature": float(temperature),
        "max_tokens": max(int(max_tokens), 512),
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": content},
        ],
    }
    try:
        return _post_chat_completions(
            payload,
            timeout=timeout,
            retries=retries,
            model_cfg=model_cfg,
            token_counter=token_counter,
        )
    except Exception as exc:
        err_msg = str(exc)
        if "HTTP 400" in err_msg or (isinstance(getattr(exc, "__cause__", None), urllib.error.HTTPError) and exc.__cause__.code == 400):
            global _VISION_400_WARNED
            if not _VISION_400_WARNED:
                logging.warning("Vision endpoint returned HTTP 400; falling back to text-only JSON mode: %s", err_msg[:180])
                _VISION_400_WARNED = True
            return call_deepseek_json(
                system_prompt,
                user_text,
                max_tokens=max_tokens,
                model=eff_model if model_cfg else "deepseek-chat",
                timeout=timeout,
                retries=retries,
                model_cfg=model_cfg,
                token_counter=token_counter,
            )
        if model_cfg is None and model != "deepseek-chat":
            payload["model"] = "deepseek-chat"
            return _post_chat_completions(
                payload,
                timeout=timeout,
                retries=retries,
                model_cfg=model_cfg,
                token_counter=token_counter,
            )
        raise


def _sanitize_chapters(raw_chapters: Any) -> List[str]:
    if not isinstance(raw_chapters, list):
        return []
    out: List[str] = []
    for item in raw_chapters:
        s = str(item or "").strip()
        if s in VALID_304_SECTIONS and s not in out:
            out.append(s)
    return out


def infer_accurate_param_chapters(
    param_key: str,
    param_val: str,
    clause_ref: str,
    std_name: str,
    raw_chaps: list,
    extra_chapter_rules: Optional[List[Dict[str, Any]]] = None,
) -> list:
    """Deterministic guard fixing LLM chapter mis-tags (e.g. HVAC/seismic/approval dumped into sec.05.2.3)."""
    txt = f"{param_key} {param_val} {clause_ref}"
    inferred: List[str] = []

    if extra_chapter_rules:
        from extractor_engine import eval_rule
        ctx = {"param_name": param_key, "clause_text": f"{param_val} {clause_ref}", "doc_title": std_name, "text": txt}
        for rule in extra_chapter_rules:
            if not isinstance(rule, dict):
                continue
            if eval_rule(rule, ctx):
                tgt = str((rule.get("then") or {}).get("target") or "")
                for ch in re.split(r"[,，\s]+", tgt):
                    ch = ch.strip()
                    if ch in VALID_304_SECTIONS and ch not in inferred:
                        inferred.append(ch)

    if any(k in txt for k in ("核准", "备案", "项目申请报告", "项目申请书", "审批", "转送时限", "评估时限", "延期开工", "行政许可", "境外投资者并购", "成文日期", "发文字号", "编写内容调整", "主要目的", "报告性质")):
        inferred.extend(["sec.01", "sec.02"])
    if any(k in txt for k in ("经济安全", "宏观经济", "产业安全", "行业目录", "资源利用效率", "能效水平", "节能审查", "碳排放")):
        inferred.append("sec.08")
    if any(k in txt for k in ("社会影响", "社会评价", "征地拆迁", "受影响机构", "外部性", "公共性")):
        inferred.append("sec.08")
    if any(k in txt for k in ("社会稳定风险", "社稳", "风险防范", "风险评估")):
        inferred.append("sec.09")
    if any(k in txt for k in ("市场前景", "经济效益", "资金来源", "投资估算", "工程建设其他费", "预备费", "取费", "收费标准", "咨询费", "设计费", "勘察费")):
        inferred.append("sec.07")
    if any(k in txt for k in ("冷水机组", "COP", "IPLV", "SCOP", "冷负荷", "热负荷", "空调", "供暖", "采暖", "通风", "热源", "冷源", "制冷", "锅炉", "热泵", "暖通")):
        inferred.extend(["sec.05.2.6", "sec.08"])
    if any(k in txt for k in ("抗震", "地震", "剪力系数", "特征周期", "液化", "地基", "承载力", "扭转不规则", "危险地段", "不利地段", "设防烈度", "结构")):
        inferred.append("sec.05.2.4")
        if any(k in txt for k in ("场地地段", "不利地段", "危险地段", "液化", "选址")):
            inferred.append("sec.04")
    if any(k in txt for k in ("体形系数", "传热系数", "窗墙比", "屋面", "外墙", "外窗", "遮阳", "气密性", "围护结构", "热工", "无障碍", "疏散")):
        inferred.extend(["sec.05.2.3", "sec.08"])
    if any(k in txt for k in ("给水", "排水", "生活热水", "用水定额", "雨水", "中水")):
        inferred.append("sec.05.2.5")
    if any(k in txt for k in ("照明", "功率密度", "LPD", "变压器", "配电", "防雷", "接地", "电气")):
        inferred.append("sec.05.2.8")
    if any(k in txt for k in ("可再生能源", "光伏", "地源热泵", "太阳能")):
        inferred.append("sec.05.2.7")
    if any(k in txt for k in ("既有建筑改造", "强制性工程建设规范执行", "总纲", "总则")):
        if "抗震" in (std_name or ""):
            inferred.extend(["sec.05.2.1", "sec.05.2.4"])
        else:
            inferred.append("sec.05.2.1")

    cleaned_raw = _sanitize_chapters(raw_chaps)
    if inferred:
        is_bldg = any(k in txt for k in ("体形系数", "传热系数", "屋面", "外墙", "外窗", "窗墙比", "遮阳", "无障碍", "防火分区", "疏散", "围护结构", "建筑热工"))
        merged = list(dict.fromkeys(inferred))
        for c in cleaned_raw:
            if c == "sec.05.2.3" and not is_bldg:
                continue
            if c == "sec.05.2.4" and "社会" in txt and "抗震" not in txt and "结构" not in txt:
                continue
            if c not in merged and len(merged) < 4:
                merged.append(c)
        return merged[:4]
    if any(k in (std_name or "") for k in ("核准", "备案", "申请报告")):
        return ["sec.01", "sec.02"]
    if "抗震" in (std_name or ""):
        return ["sec.05.2.4", "sec.04"]
    if "节能" in (std_name or ""):
        return ["sec.05.2.3", "sec.05.2.6", "sec.08"]
    return cleaned_raw[:4] if cleaned_raw else ["sec.01"]


def clean_redundant_unit(limit_str: str, unit_str: str) -> tuple:
    lim = (limit_str or "").strip()
    u = (unit_str or "").strip()
    if not u:
        return lim, ""
    if not lim:
        return "", ""
    if u in lim or lim.endswith(u):
        return lim, ""
    if u in ("个工作日", "年/个工作日", "工作日") and "工作日" in lim:
        return lim, ""
    if u == "度" and "度" in lim:
        return lim, ""
    if u == "%" and "%" in lim:
        return lim, ""
    if u == "s" and re.search(r"\d\s*s\b", lim):
        return lim, ""
    return lim, u


def _resolve_param_page_and_excerpt(
    item: Dict[str, Any],
    batch: List[Dict[str, Any]],
) -> tuple:
    try:
        spage = int(item.get("source_page") or 0)
    except Exception:
        spage = 0
    excerpt = str(item.get("excerpt") or "").strip()[:220]
    cref = str(item.get("clause_ref") or "").strip()
    pkey = str(item.get("param_key") or "").strip()

    # Match against batch pages if page is missing/zero or excerpt is empty
    matched_pg = None
    if spage > 0:
        for pg in batch:
            if int(pg.get("page") or 0) == spage:
                matched_pg = pg
                break
    if matched_pg is None:
        clause_num = re.search(r"\d+(?:\.\d+){1,3}", cref)
        probes = [x for x in (clause_num.group(0) if clause_num else "", pkey, excerpt[:20]) if x]
        for pg in batch:
            ptxt = pg.get("text") or ""
            if any(pr in ptxt for pr in probes):
                matched_pg = pg
                spage = int(pg.get("page") or 0)
                break
    if spage <= 0 and batch:
        matched_pg = batch[0]
        spage = max(1, int(batch[0].get("page") or 1))
    if not excerpt and matched_pg:
        ptxt = (matched_pg.get("text") or "").strip()
        if ptxt:
            excerpt = ptxt[:220]
    return max(1, spage) if batch else spage, excerpt


def infer_standard_metadata_with_ai(
    file_name: str,
    text_excerpt: str,
    image_paths: Optional[List[str]] = None,
    model_cfg: Optional[Dict[str, Any]] = None,
    token_counter: Optional[Dict[str, int]] = None,
    prompt_override: str = "",
) -> Dict[str, Any]:
    sys_prompt = (
        "你是中国工程建设标准规范与投资政策文件档案审核专家。"
        "请根据给定的文件名、前部页面原文以及必要时的页面图像，精确核定该规范/文件的档案元信息。\n"
        "严格要求：\n"
        "1. 若文档是国家标准、行业标准、地方标准或行政法规/部委规章（例如《建筑与市政工程抗震通用规范》即使PDF缺封面页，其权威国标号也是 GB 55002-2021，发布日期 2021-04-09，实施日期 2022-01-01，发布机构 中华人民共和国住房和城乡建设部），请准确补全标准编号、日期与发布机构；\n"
        "2. 若文档确属无标准文号的政策编写说明或通用文本附件（例如《关于〈项目申请报告通用文本〉的说明》系国家发展改革委发布），code 填 \"—\"，但仍须准确补全发布机构 issuer（如 国家发展改革委）及 investment_type，切勿把正文中引用的其他文件文号误作本文文号；\n"
        "3. 日期统一格式化为 YYYY-MM-DD（如无日期则留空 \"\"）；\n"
        "4. supersedes 仅填写【本标准声明废止或替代的旧版标准文号】（如 GB 50189-2005）；superseded_by 仅填写【替代本标准的新版标准】（若本标准现行有效则留空 \"\"）；\n"
        "5. applicable_chapters 仅选择最核心相关的 1~5 个 304 章节ID（切忌全选十章），严格按对照表精准匹配：sec.01(第1章概述/审批核准备案/编制依据)、sec.02(第2章项目背景和建设必要性/产业政策)、sec.03(第3章需求分析与产出方案/规模面积定额)、sec.04(第4章项目选址与要素保障/场址地质抗震区划/市政条件)、sec.05(第5章建设方案总述/招标/工期/数字化/建设管理)、sec.05.2.1(5.2.1设计总说明)、sec.05.2.2(5.2.2总平面设计/防火间距/消防车道/日照)、sec.05.2.3(5.2.3建筑设计/围护热工K值/体形系数/窗墙比/防火疏散/无障碍)、sec.05.2.4(5.2.4结构设计/抗震设防/地震作用/剪力系数/地基承载力/液化判别)、sec.05.2.5(5.2.5给排水设计/用水定额/排水雨水/消防给水)、sec.05.2.6(5.2.6暖通设计/冷热负荷/冷水机组COP/IPLV/SCOP/供暖空调通风)、sec.05.2.7(5.2.7能源系统方案/地源热泵/可再生能源)、sec.05.2.8(5.2.8电气设计/变配电/照明LPD/防雷接地)、sec.05.2.9(5.2.9室外工程/综合管网/道路绿化)、sec.06(第6章运营方案/运营组织/消防与劳动安全卫生)、sec.07(第7章投融资与财务方案/投资估算/二类费/资金筹措)、sec.08(第8章影响效果分析/生态环境/节能节水评估/社会影响/经济安全)、sec.09(第9章风险管控方案/社会稳定风险/工程与资金风险)、sec.10(第10章研究结论及建议)；\n"
        "6. summary 用 1-2 句简洁准确的工程语言概括本规范的适用范围与核心作用（不含占位词或上传提示语）。\n"
        "输出严格 JSON："
        "{\"name\":\"\",\"code\":\"\",\"issuer\":\"\",\"publish_date\":\"\",\"effective_date\":\"\","
        "\"status\":\"active\",\"supersedes\":\"\",\"superseded_by\":\"\","
        "\"industry\":\"\",\"region\":\"全国\",\"investment_type\":\"通用\","
        "\"applicable_chapters\":[],\"summary\":\"\"}"
    )
    if prompt_override and prompt_override.strip():
        sys_prompt = prompt_override.strip() + "\n" + sys_prompt
    usr_prompt = (
        f"文件名：{file_name}\n"
        f"前部与尾部文本内容：\n{(text_excerpt or '')[:5500]}"
    )
    try:
        use_img = bool(image_paths) and (model_cfg is None or bool(model_cfg.get("supports_vision")))
        if use_img and image_paths:
            res = call_deepseek_vision_json(
                sys_prompt, usr_prompt, image_paths[:4],
                max_tokens=4096, timeout=150, model_cfg=model_cfg, token_counter=token_counter,
            )
        else:
            res = call_deepseek_json(
                sys_prompt, usr_prompt,
                max_tokens=4096, timeout=120, model_cfg=model_cfg, token_counter=token_counter,
            )
        if not isinstance(res, dict):
            return {}
        res["applicable_chapters"] = _sanitize_chapters(res.get("applicable_chapters"))
        return res
    except Exception:
        return {}


def extract_standard_rules_with_ai(
    standard_meta: Dict[str, Any],
    targeted_pages: List[Dict[str, Any]],
    use_vision_for_tables: bool = True,
    model_cfg: Optional[Dict[str, Any]] = None,
    token_counter: Optional[Dict[str, int]] = None,
    prompt_override: str = "",
    chapter_rules: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    if not targeted_pages:
        return {"params": [], "applicable_chapters": [], "summary": "", "warnings": ["无可用规范正文页面"]}

    sys_prompt = (
        "你是工程咨询可研报告编写与合规校核专家。请基于给定规范元信息及精确定位的核心条文/数值限值表页面，"
        "抽取可直接用于可研编制硬指标校核与合规引用的结构化条文规则（每批 4~10 条，优先抽取强制性条文、关键数值限值表、核准/备案程序与时限、适用边界及废止声明）。\n"
        "严格要求：\n"
        "1. 所有数字、条文号（如 第3.3.1条 表3.3.1-1、第十条）、单位与条件必须严格忠实于给定原文/图像，绝不编造；\n"
        "2. param_type 必须为以下之一：mandatory_clause（强制性条文）、numeric_limit（数值限值）、process_rule（程序/时限/边界规则）、repeal_notice（废止/替代规则）、scope_boundary（适用范围约束）；\n"
        "3. numeric_limit 尽量给出结构化数学表达（如 K <= 0.28、COP >= 5.20、>= 6度、<= 20个工作日、63.2%/50年），无数值则留空 \"\"；\n"
        "4. 每条规则的 applicable_chapters 必须依据条文专业内容从 304 章节对照表中精准选择 1~3 个最相关章节ID（严禁全部笼统填 sec.05.2.3）：sec.01(第1章概述/审批核准备案/编制依据)、sec.02(第2章项目背景和建设必要性/产业政策)、sec.03(第3章需求分析与产出方案/规模面积定额)、sec.04(第4章项目选址与要素保障/场址地质抗震区划/市政条件)、sec.05(第5章建设方案总述/招标/工期/数字化/建设管理)、sec.05.2.1(5.2.1设计总说明)、sec.05.2.2(5.2.2总平面设计/防火间距/消防车道/日照)、sec.05.2.3(5.2.3建筑设计/围护热工K值/体形系数/窗墙比/防火疏散/无障碍)、sec.05.2.4(5.2.4结构设计/抗震设防/地震作用/剪力系数/地基承载力/液化判别)、sec.05.2.5(5.2.5给排水设计/用水定额/排水雨水/消防给水)、sec.05.2.6(5.2.6暖通设计/冷热负荷/冷水机组COP/IPLV/SCOP/供暖空调通风)、sec.05.2.7(5.2.7能源系统方案/地源热泵/可再生能源)、sec.05.2.8(5.2.8电气设计/变配电/照明LPD/防雷接地)、sec.05.2.9(5.2.9室外工程/综合管网/道路绿化)、sec.06(第6章运营方案/运营组织/消防与劳动安全卫生)、sec.07(第7章投融资与财务方案/投资估算/二类费/资金筹措)、sec.08(第8章影响效果分析/生态环境/节能节水评估/社会影响/经济安全)、sec.09(第9章风险管控方案/社会稳定风险/工程与资金风险)、sec.10(第10章研究结论及建议)。例如：核准备案/审批时限->sec.01/sec.02；社会影响/经济安全->sec.08；社稳风险->sec.09；建筑热工/体形系数/传热系数->sec.05.2.3/sec.08；冷水机组COP/IPLV/SCOP/空调通风->sec.05.2.6/sec.08；抗震/地震作用/剪力系数/地基液化->sec.05.2.4/sec.04；给排水->sec.05.2.5；电气照明->sec.05.2.8；\n"
        "5. source_page 必须填写对应 [第P页] 的整数页码 P；unit 仅填纯单位，若 numeric_limit 已含单位则 unit 留空避免重复显示；\n"
        "6. 若给定页面仅包含封面、扉页、版权页或目录而无任何实质性技术条文/程序规定，请诚实返回 \"params\": []，严禁凭记忆或猜测编造条文。\n"
        "输出严格 JSON："
        "{\"summary\":\"一句话适用边界摘要\",\"applicable_chapters\":[\"sec.01\"],"
        "\"params\":[{\"param_key\":\"...\",\"param_type\":\"mandatory_clause\",\"param_val\":\"...\","
        "\"numeric_limit\":\"...\",\"unit\":\"...\",\"clause_ref\":\"...\",\"applicable_chapters\":[\"...\"],"
        "\"applicable_stage\":\"可研编制\",\"effective_status\":\"active\",\"source_page\":1,\"excerpt\":\"...\"}]}"
    )
    if prompt_override and prompt_override.strip():
        sys_prompt = prompt_override.strip() + "\n" + sys_prompt

    supports_vision = True if model_cfg is None else bool(model_cfg.get("supports_vision"))
    use_vis_chunks = bool(use_vision_for_tables and supports_vision and any(pg.get("image_path") for pg in targeted_pages))
    max_imgs_per_batch = 1
    max_batches = 4 if use_vis_chunks else 3

    batches: List[List[Dict[str, Any]]] = []
    cur_batch: List[Dict[str, Any]] = []
    cur_chars = 0
    cur_imgs = 0
    for pg in targeted_pages:
        txt = pg.get("text") or ""
        has_img = bool(use_vis_chunks and pg.get("image_path"))
        need_split = bool(cur_batch) and (
            cur_chars + len(txt) > 5800
            or len(cur_batch) >= 6
            or (has_img and cur_imgs >= max_imgs_per_batch)
        )
        if need_split:
            batches.append(cur_batch)
            cur_batch = []
            cur_chars = 0
            cur_imgs = 0
            if len(batches) >= max_batches:
                break
        cur_batch.append(pg)
        cur_chars += len(txt)
        if has_img:
            cur_imgs += 1
    if cur_batch and len(batches) < max_batches:
        batches.append(cur_batch)

    collected: List[Dict[str, Any]] = []
    all_chapters: List[str] = []
    summary = ""
    warnings: List[str] = []

    meta_header = (
        f"标准名称：{standard_meta.get('name', '')}\n"
        f"文号：{standard_meta.get('code', '')}\n"
        f"发布机构：{standard_meta.get('issuer', '')}\n"
        f"状态：{standard_meta.get('status', 'active')}\n"
        f"废止旧版：{standard_meta.get('supersedes', '')}\n"
    )

    for b_idx, batch in enumerate(batches):
        chunks = []
        img_paths: List[str] = []
        for pg in batch:
            pno = int(pg.get("page") or 0)
            reasons = ",".join(pg.get("reasons") or [])
            chunks.append(f"[第{pno}页 | 线索:{reasons}]\n{(pg.get('text') or '')[:2400]}")
            if use_vision_for_tables and supports_vision and pg.get("image_path"):
                img_paths.append(pg["image_path"])

        usr_prompt = f"{meta_header}\n--- 批次第 {b_idx + 1} 定位页面原文 ---\n" + "\n\n".join(chunks)
        try:
            if img_paths:
                res = call_deepseek_vision_json(
                    sys_prompt, usr_prompt, img_paths[:max_imgs_per_batch],
                    max_tokens=2400, timeout=150, retries=1, model_cfg=model_cfg, token_counter=token_counter,
                )
            else:
                res = call_deepseek_json(
                    sys_prompt, usr_prompt,
                    max_tokens=4096, timeout=120, retries=2, model_cfg=model_cfg, token_counter=token_counter,
                )
        except Exception as e:
            warnings.append(f"批次{b_idx + 1} AI 抽取降级：{e}")
            continue

        if not summary and res.get("summary"):
            summary = str(res.get("summary") or "").strip()[:300]
        for ch in _sanitize_chapters(res.get("applicable_chapters")):
            if ch not in all_chapters:
                all_chapters.append(ch)

        for item in res.get("params") or []:
            if not isinstance(item, dict):
                continue
            pkey = str(item.get("param_key") or "").strip()[:80]
            pval = str(item.get("param_val") or "").strip()[:320]
            if not pkey or not pval:
                continue
            p_cref_raw = str(item.get("clause_ref") or "原文").strip()[:60]
            # Filter out cover/copyright metadata mistakenly emitted as normative rules on cover-only PDFs
            if p_cref_raw in ("封面", "封面页", "扉页", "版权页") and pkey in ("标准编号", "发布机构", "发布单位", "实施日期", "发布日期", "废止旧版", "标准名称"):
                continue
            if "无明确废止" in pval or "未明确废止" in pval or "无废止声明" in pval:
                continue
            ptype = str(item.get("param_type") or "numeric_limit").strip()
            if ptype not in VALID_PARAM_TYPES:
                ptype = "numeric_limit"
            eff_st = str(item.get("effective_status") or standard_meta.get("status") or "active").strip()
            if eff_st not in ("active", "partial", "repealed"):
                eff_st = "active"
            spage, p_excerpt = _resolve_param_page_and_excerpt(item, batch)
            p_cref = str(item.get("clause_ref") or "原文").strip()[:60]
            chaps = infer_accurate_param_chapters(
                pkey, pval, p_cref, standard_meta.get("name", ""),
                item.get("applicable_chapters") or [],
                extra_chapter_rules=chapter_rules,
            )
            p_lim, p_unit = clean_redundant_unit(str(item.get("numeric_limit") or "").strip()[:80], str(item.get("unit") or "").strip()[:40])
            for ch in chaps:
                if ch not in all_chapters:
                    all_chapters.append(ch)
            collected.append(
                {
                    "param_key": pkey,
                    "param_type": ptype,
                    "param_val": pval,
                    "numeric_limit": p_lim,
                    "unit": p_unit,
                    "clause_ref": p_cref,
                    "applicable_chapters": chaps,
                    "applicable_stage": str(item.get("applicable_stage") or "可研编制").strip()[:40],
                    "effective_status": eff_st,
                    "source_page": spage,
                    "excerpt": p_excerpt,
                }
            )

    deduped: List[Dict[str, Any]] = []
    seen = set()
    for p in collected:
        k = (p["clause_ref"], p["param_key"])
        if k in seen:
            continue
        seen.add(k)
        deduped.append(p)

    return {
        "params": deduped[:20],
        "applicable_chapters": all_chapters,
        "summary": summary,
        "warnings": warnings,
    }


def refine_standard_params_with_ai(standard_id: str, db_path: str = DEFAULT_DB_PATH) -> Dict[str, Any]:
    conn = get_conn(db_path)
    row = conn.execute("SELECT * FROM standards WHERE id = ?", (standard_id,)).fetchone()
    if not row:
        conn.close()
        raise ValueError("标准不存在")

    from model_registry import resolve_effective_model
    model_cfg, _, _ = resolve_effective_model(conn, "local_qwen_vl")

    targeted_pages: List[Dict[str, Any]] = []
    fpath = row["file_path"] or ""
    if fpath and Path(fpath).exists():
        if fpath.lower().endswith(".pdf"):
            from pdf_extractor import extract_targeted_sections
            ext = extract_targeted_sections(fpath, max_pages=20, include_vision_ocr=True, model_cfg=model_cfg)
            targeted_pages = ext.get("targeted_pages") or []
        else:
            from standards_engine import extract_file_preview
            prev = extract_file_preview(fpath, max_chars=6000)
            txt = (prev.get("text") or "").strip()
            if txt:
                targeted_pages = [{"page": 1, "text": txt, "reasons": ["正文预览"]}]

    meta = dict(row)
    tok_counter: Dict[str, int] = {"total_tokens": 0}
    res = extract_standard_rules_with_ai(
        meta, targeted_pages, use_vision_for_tables=False, model_cfg=model_cfg, token_counter=tok_counter
    )
    params = res.get("params") or []
    now = utc_now()

    with conn:
        conn.execute("DELETE FROM standard_params WHERE standard_id=? AND param_key='原件来源'", (standard_id,))
        conn.execute("DELETE FROM standard_params WHERE standard_id=? AND source_tier='tier3_ai' AND confirmed=0", (standard_id,))
        for idx, p in enumerate(params):
            pid = f"{standard_id}-ai-{idx}"
            existing_cf = conn.execute("SELECT confirmed FROM standard_params WHERE id=?", (pid,)).fetchone()
            if existing_cf and existing_cf["confirmed"] == 1:
                continue
            conn.execute(
                """
                INSERT OR REPLACE INTO standard_params (
                    id, standard_id, param_key, param_type, param_val,
                    numeric_limit, unit, clause_ref, applicable_chapters_json,
                    applicable_stage, effective_status, excerpt, source_page,
                    confirmed, source_tier, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 'tier3_ai', ?)
                """,
                (
                    pid,
                    standard_id,
                    p["param_key"],
                    p["param_type"],
                    p["param_val"],
                    p["numeric_limit"],
                    p["unit"],
                    p["clause_ref"],
                    json.dumps(p["applicable_chapters"], ensure_ascii=False),
                    p["applicable_stage"],
                    p["effective_status"],
                    p["excerpt"],
                    int(p["source_page"] or 1),
                    now,
                ),
            )
        chaps = res.get("applicable_chapters") or []
        summary = res.get("summary") or ""
        model_used = (model_cfg or {}).get("display_name") or (model_cfg or {}).get("model_id") or ""
        if not row["manual_locked"]:
            cur_chaps = json.loads(row["applicable_chapters_json"] or "[]")
            merged_chaps = list(dict.fromkeys([*cur_chaps, *chaps]))
            new_sum = row["summary"] or summary
            conn.execute(
                "UPDATE standards SET refined=1, applicable_chapters_json=?, summary=?, ai_status='done', ai_model_used=?, ai_tokens_used=?, updated_at=? WHERE id=?",
                (json.dumps(merged_chaps, ensure_ascii=False), new_sum, model_used, tok_counter["total_tokens"], now, standard_id),
            )
        else:
            conn.execute(
                "UPDATE standards SET refined=1, ai_status='done', ai_model_used=?, ai_tokens_used=?, updated_at=? WHERE id=?",
                (model_used, tok_counter["total_tokens"], now, standard_id),
            )
    conn.close()
    return {
        "ok": True,
        "added": len(params),
        "confirmed": False,
        "warnings": res.get("warnings") or [],
    }


def extract_report_entities_with_ai(
    report_name: str,
    excerpts: List[str],
    model_cfg: Optional[Dict[str, Any]] = None,
    token_counter: Optional[Dict[str, int]] = None,
    prompt_override: str = "",
) -> Dict[str, List[str]]:
    joined = "\n\n---\n\n".join(str(x or "").strip() for x in (excerpts or []) if str(x or "").strip())
    if not joined:
        return {}
    sys_prompt = (
        "你是可研报告敏感专名实体识别（NER）专家。请从给定可研报告片段中抽取需要去实体化脱敏的全部专有实体，严格按 6 类输出 JSON：\n"
        "1. org_names: 建设单位、高校/大学/学院、委托/编制咨询单位、主管机关/政府部门（如 上海财经大学、统计与管理学院、北京市朝阳区教育服务保障中心、中咨海外咨询有限公司）\n"
        "2. campus_and_centers: 校区、研究中心、研究院、实验室、片区名（如 中山北一路校区、大数据研究中心、亮马J片区）\n"
        "3. buildings: 具体建筑单体或既有楼宇名称（如 原有第五教学楼、第五教学楼、1#教学楼）\n"
        "4. districts_and_plots: 省市、区县、乡镇、街道、地块编号（如 北京市、上海市、朝阳区、虹口区、将台乡、1016-031地块、1016-031）\n"
        "5. nearby_schools: 周边学校/幼儿园名称（如 北京市日坛中学东润分校）\n"
        "6. roads: 周边道路、街巷、河道水系名称（如 驼房营路、酒仙桥南街、中山北一路、坝河）\n"
        "严禁包含通用行业名词（如 '可行性研究报告'、'公共建筑'、'地下车库'）。"
        "输出严格 JSON：{\"org_names\":[],\"campus_and_centers\":[],\"buildings\":[],\"districts_and_plots\":[],\"nearby_schools\":[],\"roads\":[]}"
    )
    if prompt_override and prompt_override.strip():
        sys_prompt = prompt_override.strip() + "\n" + sys_prompt
    usr_prompt = f"报告标题：{report_name}\n\n关键章节摘要：\n{joined[:7500]}"
    try:
        res = call_deepseek_json(
            sys_prompt, usr_prompt,
            max_tokens=4096, timeout=120, model_cfg=model_cfg, token_counter=token_counter,
        )
    except Exception:
        return {}
    if not isinstance(res, dict):
        return {}
    out: Dict[str, List[str]] = {}
    for k in ENTITY_KEYS:
        vals = res.get(k) or []
        cleaned: List[str] = []
        if isinstance(vals, list):
            for v in vals:
                s = str(v or "").strip()
                if len(s) >= 2 and s not in cleaned:
                    cleaned.append(s)
        out[k] = cleaned
    extra_orgs = list(out.get("org_names") or [])
    for alt_key in ("entities", "entity_map", "sensitive_entities"):
        alt = res.get(alt_key)
        if isinstance(alt, dict):
            for ak, av in alt.items():
                if ak in ENTITY_KEYS and isinstance(av, list):
                    cur = list(out.get(ak) or [])
                    for item in av:
                        s = str(item or "").strip()
                        if len(s) >= 2 and s not in cur:
                            cur.append(s)
                    out[ak] = cur
                else:
                    s = str(ak or "").strip()
                    if len(s) >= 2 and s not in extra_orgs:
                        extra_orgs.append(s)
        elif isinstance(alt, list):
            for item in alt:
                if isinstance(item, dict):
                    s = str(item.get("entity") or item.get("name") or item.get("text") or "").strip()
                else:
                    s = str(item or "").strip()
                if len(s) >= 2 and s not in extra_orgs:
                    extra_orgs.append(s)
    out["org_names"] = extra_orgs
    return out


def distill_reference_chunk_with_ai(
    title: str,
    canonical_section: str,
    sanitized_text: str,
    tables: List[str],
    model_cfg: Optional[Dict[str, Any]] = None,
    token_counter: Optional[Dict[str, int]] = None,
    prompt_override: str = "",
) -> Dict[str, Any]:
    sys_prompt = (
        "你是政府投资项目可研报告智库资产提纯专家。请对给定章节文本进行深度去实体化脱敏与写作骨架提纯：\n"
        "1. sanitized_text: 彻底清除任何残留的项目专名、高校/单位名、区县/地名/路名、特征建筑/景观名及非规范通用常数的项目具体规模数值（替换为 <建设单位>、<所在区县>、<项目地块>、<总建筑面积>、<金额> 等语义占位符），保留流畅的工程咨询智库句式与法定通用标准参数；\n"
        "2. structure: 3~5 项【微观论证结构】，描述行文推理与段落组织步骤（如 \"1. 核心事实与指标锚定 -> 2. 边界约束与规范依据展开 -> 3. 方案比选或测算论证 -> 4. 小结与下章衔接\"）；\n"
        "3. dimensions: 3~6 项【专业覆盖维度】，描述本节必须回应的工程/合规/经济具体要素清单（不含编号前缀，且绝对不能与 structure 内容机械重复）；\n"
        "4. tables: 1~3 项建议配表表头/三线表名称；\n"
        "5. wording_patterns: 2~4 项可复用的工程咨询标准表达句式。\n"
        "输出严格 JSON：{\"sanitized_text\":\"\",\"structure\":[],\"dimensions\":[],\"tables\":[],\"wording_patterns\":[]}"
    )
    if prompt_override and prompt_override.strip():
        sys_prompt = prompt_override.strip() + "\n" + sys_prompt
    tbl_str = "；".join(str(t) for t in (tables or []) if t)
    usr_prompt = (
        f"标准章节：{canonical_section}\n"
        f"子章节标题：{title}\n"
        f"已有表头线索：{tbl_str}\n"
        f"待提纯正文：\n{(sanitized_text or '')[:3800]}"
    )
    try:
        res = call_deepseek_json(
            sys_prompt, usr_prompt,
            max_tokens=4096, timeout=120, model_cfg=model_cfg, token_counter=token_counter,
        )
    except Exception:
        return {}
    if not isinstance(res, dict):
        return {}

    def _str_list(v: Any) -> List[str]:
        if not isinstance(v, list):
            return []
        return [str(x).strip() for x in v if str(x or "").strip()]

    st = _str_list(res.get("structure"))
    dm = _str_list(res.get("dimensions"))
    tb = _str_list(res.get("tables"))
    wp = _str_list(res.get("wording_patterns"))
    if st and dm and set(st) == set(dm):
        dm = [re.sub(r"^\d+[\.、\s]+", "", x) + "要素" for x in dm]

    return {
        "sanitized_text": str(res.get("sanitized_text") or sanitized_text or "").strip(),
        "structure": st,
        "dimensions": dm,
        "tables": tb if tb else list(tables or []),
        "wording_patterns": wp,
    }


def refine_reference_chunk_with_ai(chunk_id: str, db_path: str = DEFAULT_DB_PATH) -> Dict[str, Any]:
    conn = get_conn(db_path)
    row = conn.execute("SELECT * FROM reference_chunks WHERE id = ?", (chunk_id,)).fetchone()
    if not row:
        conn.close()
        raise ValueError("参考切片不存在")

    from model_registry import resolve_effective_model
    model_cfg, _, _ = resolve_effective_model(conn, "local_qwen_vl")

    old_tables = json.loads(row["tables_json"] or "[]")
    res = distill_reference_chunk_with_ai(
        title=row["title"],
        canonical_section=row["canonical_section"],
        sanitized_text=row["sanitized_text"],
        tables=old_tables,
        model_cfg=model_cfg,
    )
    if not res:
        conn.close()
        return {"ok": False, "chunk_id": chunk_id, "refined": False, "ai_warning": "AI 提纯服务暂不可用，已保留原结果"}

    now = utc_now()
    with conn:
        conn.execute(
            """
            UPDATE reference_chunks
            SET sanitized_text=?, structure_json=?, dimensions_json=?, tables_json=?,
                wording_patterns_json=?, refined=1, confirmed=0, updated_at=?
            WHERE id=?
            """,
            (
                res.get("sanitized_text") or row["sanitized_text"],
                json.dumps(res.get("structure") or json.loads(row["structure_json"]), ensure_ascii=False),
                json.dumps(res.get("dimensions") or json.loads(row["dimensions_json"]), ensure_ascii=False),
                json.dumps(res.get("tables") or old_tables, ensure_ascii=False),
                json.dumps(res.get("wording_patterns") or [], ensure_ascii=False),
                now,
                chunk_id,
            ),
        )
    conn.close()
    return {"ok": True, "chunk_id": chunk_id, "refined": True}


def extract_derivation_rules_with_ai(
    report_name: str,
    excerpts: List[str],
    pending_rules: List[Dict[str, Any]],
    model_cfg: Optional[Dict[str, Any]] = None,
    token_counter: Optional[Dict[str, int]] = None,
    prompt_override: str = "",
) -> Dict[str, Dict[str, Any]]:
    """Refine missing ('待提取') parameters/conditions/formulas strictly grounded in the current report's text."""
    if not pending_rules:
        return {}
    joined_excerpts = "\n\n---\n\n".join(str(x or "").strip() for x in (excerpts or []) if str(x or "").strip())
    if not joined_excerpts:
        return {}
    if model_cfg is None and not load_deepseek_key():
        return {}

    pending_brief = []
    valid_codes = set()
    for r in pending_rules:
        rc = str(r.get("rule_code") or "").strip()
        if not rc:
            continue
        valid_codes.add(rc)
        pending_brief.append(
            {
                "rule_code": rc,
                "name": r.get("name") or "",
                "formula_expr": r.get("formula_expr") or "",
                "condition_expr": r.get("condition_expr") or "",
                "extracted_params": r.get("extracted_params") or {},
                "source_excerpt": (r.get("source_excerpt") or "")[:240],
            }
        )
    if not pending_brief:
        return {}

    sys_prompt = (
        "你是政府投资项目可研报告工程造价与设计指标规则提纯专家。\n"
        "给定一份具体可研报告的节选文本与初步抽取的待提纯规则（部分参数标注为“待提取”），"
        "请严格依据【当前报告原文】补全或精炼每条规则的 extracted_params、condition_expr 和 formula_expr。\n"
        "严格约束：\n"
        "1. 严禁编造或套用其他项目/样例（如24班、21447、18373、91.1、60.2等）的数值；\n"
        "2. 若当前报告原文未提及某参数，必须继续保持为 \"待提取\"；\n"
        "3. 公式与条件中保留通用结构，并仅填入当前报告真实出现的参数值与单位；\n"
        "4. 仅输出 JSON 对象，顶层 key 为规则编号（如 \"R01\", \"R07\"），每个对象包含 extracted_params（dict）、condition_expr（str）、formula_expr（str）。\n"
        "示例：{\"R07\":{\"extracted_params\":{\"班数档位\":\"12班\",\"主要教学用房\":\"8811㎡\"},\"condition_expr\":\"...\",\"formula_expr\":\"...\"}}"
    )
    if prompt_override and prompt_override.strip():
        sys_prompt = prompt_override.strip() + "\n" + sys_prompt
    usr_prompt = (
        f"报告名称：{report_name}\n\n"
        f"待提纯规则：\n{json.dumps(pending_brief, ensure_ascii=False)}\n\n"
        f"当前报告相关章节摘录：\n{joined_excerpts[:7500]}"
    )

    try:
        res = call_deepseek_json(
            sys_prompt, usr_prompt,
            max_tokens=4096, timeout=120, model_cfg=model_cfg, token_counter=token_counter,
        )
    except Exception:
        return {}
    if not isinstance(res, dict):
        return {}

    raw_map = res.get("rules") if isinstance(res.get("rules"), dict) else res
    out: Dict[str, Dict[str, Any]] = {}
    for rc, val in raw_map.items():
        if rc not in valid_codes or not isinstance(val, dict):
            continue
        ep = val.get("extracted_params")
        if not isinstance(ep, dict):
            ep = {}
        cleaned_ep: Dict[str, str] = {}
        for k, v in ep.items():
            ks = str(k or "").strip()
            vs = str(v if v is not None else "").strip()
            if ks:
                cleaned_ep[ks] = vs or "待提取"
        out[rc] = {
            "extracted_params": cleaned_ep,
            "condition_expr": str(val.get("condition_expr") or "").strip(),
            "formula_expr": str(val.get("formula_expr") or "").strip(),
        }
    return out
