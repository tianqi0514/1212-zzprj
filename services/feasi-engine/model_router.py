"""
P2 Dual-Model Router & Token Budget Guard (`model_router.py`):
- Routes 90% routine writing/patching/R1-R2 self-heal/fast-screen -> `deepseek_flash` (with `thinking: {"type": "disabled"}`)
- Routes 10% high-risk reasoning (R3 escalation, mandatory blind re-derivation, conflict adjudication, review-case LLM judge) -> `deepseek_v4_pro`
- Enforces strict external DeepSeek token budget caps (4,000,000 total; 400,000 deepseek-v4-pro)
- Records EVERY invocation into `llm_usage_logs`
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
from typing import Any, Dict, Optional, Tuple

from ai_refiner import _parse_json_response, _post_chat_completions
from model_registry import resolve_effective_model
from std_search import get_llm_usage_summary, log_llm_usage

DEFAULT_MAX_EXTERNAL_TOKENS = int(os.environ.get("FEASI_MAX_EXTERNAL_TOKENS", "4000000"))
DEFAULT_MAX_PRO_TOKENS = int(os.environ.get("FEASI_MAX_PRO_TOKENS", "400000"))

STAGE_ROUTING: Dict[str, str] = {
    "explore_pdf": "fast",
    "claim_outline": "fast",
    "chapter_drafting": "fast",
    "surgical_patch": "fast",
    "verify_self_heal_r1": "fast",
    "verify_self_heal_r2": "fast",
    "fast_style_screen": "fast",
    "data_request_polish": "fast",
    "verify_self_heal_r3": "strong",
    "blind_rederive_mandatory": "strong",
    "conflict_adjudication": "strong",
    "review_case_judge": "strong",
}

ROLE_TO_MODEL_REF: Dict[str, str] = {
    "fast": "deepseek_flash",
    "strong": "deepseek_v4_pro",
    "vision": "local_qwen_vl",
}


class BudgetExceededError(RuntimeError):
    pass


def resolve_stage_model(
    conn: sqlite3.Connection,
    stage: str,
    model_override: Optional[str] = None,
    offline_free_only: bool = False,
) -> Tuple[Dict[str, Any], str, str]:
    """Return `(model_cfg, role_tier, effective_model_ref)` for a given writing harness stage."""
    role = STAGE_ROUTING.get(stage, "fast")
    if model_override:
        ref = model_override
    elif offline_free_only:
        ref = "local_qwen_vl"
    else:
        ref = ROLE_TO_MODEL_REF.get(role, "deepseek_flash")

    mcfg, _, _ = resolve_effective_model(conn, ref)
    if mcfg is None:
        mcfg, _, _ = resolve_effective_model(conn, "local_qwen_vl")
    if mcfg is None:
        raise RuntimeError(f"无法为阶段 {stage} 解析可用模型（ref={ref}）")
    return mcfg, role, str(mcfg.get("id") or ref)


def check_token_budget(
    conn: sqlite3.Connection,
    model_cfg: Dict[str, Any],
    max_external: int = DEFAULT_MAX_EXTERNAL_TOKENS,
    max_pro: int = DEFAULT_MAX_PRO_TOKENS,
) -> None:
    """Enforce hard token caps on external DeepSeek API calls."""
    if model_cfg.get("is_free_local"):
        return
    base_url = str(model_cfg.get("base_url") or "")
    if base_url.startswith("http://127.0.0.1:") or base_url.startswith("http://localhost:"):
        return
    summary = get_llm_usage_summary(conn)
    ext_used = int(summary.get("external_deepseek_tokens") or 0)
    pro_used = int(summary.get("deepseek_v4_pro_tokens") or 0)
    if ext_used >= max_external:
        raise BudgetExceededError(f"外部 DeepSeek 总 Token 已达上限 ({ext_used} >= {max_external})")
    mid = str(model_cfg.get("model_id") or "").lower()
    if "v4-pro" in mid and pro_used >= max_pro:
        raise BudgetExceededError(f"deepseek-v4-pro Token 已达上限 ({pro_used} >= {max_pro})")


def call_routed_json(
    conn: sqlite3.Connection,
    *,
    stage: str,
    system_prompt: str,
    user_prompt: str,
    project_id: str = "",
    module: str = "writing",
    max_tokens: int = 3500,
    temperature: float = 0.15,
    model_override: Optional[str] = None,
    offline_free_only: bool = False,
    timeout: int = 120,
    mock_fn: Optional[Any] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """
    Execute a JSON-returning LLM call routed by `stage`, enforce budget, retry once on JSON error,
    and log token accounting into `llm_usage_logs`.
    """
    mcfg, role, mref = resolve_stage_model(conn, stage, model_override=model_override, offline_free_only=offline_free_only)
    mid = str(mcfg.get("model_id") or mref)

    if mock_fn is not None:
        t0 = time.time()
        out = mock_fn(stage=stage, role=role, model_id=mid, system_prompt=system_prompt, user_prompt=user_prompt)
        lat = int((time.time() - t0) * 1000)
        log_llm_usage(conn, project_id=project_id, module=module, stage=stage, model_ref=mref, model_id=mid, prompt_tokens=0, completion_tokens=0, latency_ms=lat, ok=True)
        return out, {"stage": stage, "role": role, "model_ref": mref, "model_id": mid, "tokens": 0, "latency_ms": lat}

    check_token_budget(conn, mcfg)
    eff_max_tokens = max(int(max_tokens), 6000) if "v4-pro" in mid.lower() else int(max_tokens)
    payload: Dict[str, Any] = {
        "model": mid,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": temperature,
        "max_tokens": eff_max_tokens,
        "response_format": {"type": "json_object"},
    }
    if "deepseek-flash" in mid.lower():
        payload["thinking"] = {"type": "disabled"}

    t0 = time.time()
    last_err = ""
    for attempt in range(2):
        tok_counter: Dict[str, int] = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        try:
            parsed = _post_chat_completions(payload, timeout=timeout, retries=2, model_cfg=mcfg, token_counter=tok_counter)
            if not isinstance(parsed, dict):
                raise ValueError("LLM 未返回 JSON 对象")
            lat = int((time.time() - t0) * 1000)
            log_llm_usage(
                conn,
                project_id=project_id,
                module=module,
                stage=stage,
                model_ref=mref,
                model_id=mid,
                prompt_tokens=int(tok_counter.get("prompt_tokens") or 0),
                completion_tokens=int(tok_counter.get("completion_tokens") or 0),
                latency_ms=lat,
                ok=True,
            )
            return parsed, {
                "stage": stage,
                "role": role,
                "model_ref": mref,
                "model_id": mid,
                "tokens": int(tok_counter.get("total_tokens") or 0),
                "latency_ms": lat,
            }
        except Exception as e:
            last_err = str(e)
            if attempt == 0:
                payload["messages"] = [
                    {"role": "system", "content": system_prompt + "\n请严格只输出合法 JSON 对象，不要输出任何额外说明文字。"},
                    {"role": "user", "content": user_prompt},
                ]
            else:
                lat = int((time.time() - t0) * 1000)
                log_llm_usage(
                    conn,
                    project_id=project_id,
                    module=module,
                    stage=stage,
                    model_ref=mref,
                    model_id=mid,
                    prompt_tokens=int(tok_counter.get("prompt_tokens") or 0),
                    completion_tokens=int(tok_counter.get("completion_tokens") or 0),
                    latency_ms=lat,
                    ok=False,
                    error_msg=last_err,
                )
                raise RuntimeError(f"模型调用失败[{stage}/{mid}]: {last_err}")
    raise RuntimeError(last_err)
