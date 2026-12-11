from __future__ import annotations

import json
import os
import re
import socket
import sqlite3
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml

from db import utc_now


def load_credential_ref(ref_name: str) -> str:
    ref = str(ref_name or "").strip()
    if not ref:
        return ""
    dsh_home = os.environ.get("DSH_HOME", "/data/tianqi-1209-写作/dsh-home")
    cred_path = Path(dsh_home) / ".credentials.yaml"
    if not cred_path.exists():
        cred_path = Path("/data/tianqi-1209-写作/dsh-home/.credentials.yaml")
    if cred_path.exists():
        try:
            doc = yaml.safe_load(cred_path.read_text("utf-8")) or {}
            key = (doc.get("refs") or {}).get(ref)
            if key:
                return str(key).strip()
        except Exception:
            pass
    return os.environ.get(ref, "").strip()


def load_deepseek_key() -> str:
    return load_credential_ref("DEEPSEEK_API_KEY")


def mask_api_key(raw_key: str) -> str:
    k = str(raw_key or "").strip()
    if not k:
        return ""
    if len(k) <= 4:
        return "****"
    if len(k) <= 8:
        return k[:2] + "****" + k[-2:]
    return k[:4] + "****" + k[-4:]


def resolve_effective_api_key(row: Any) -> str:
    row_d = dict(row)
    custom = str(row_d.get("api_key") or "").strip()
    if custom:
        return custom
    ref = str(row_d.get("api_key_ref") or "").strip()
    if ref:
        return load_credential_ref(ref)
    return ""


def format_model_row(row: Any) -> Dict[str, Any]:
    d = dict(row)
    raw_custom = str(d.pop("api_key", "") or "").strip()
    ref = str(d.get("api_key_ref") or "").strip()
    eff_key = raw_custom or (load_credential_ref(ref) if ref else "")
    return {
        "id": d["id"],
        "display_name": d["display_name"],
        "model_id": d["model_id"],
        "provider": d.get("provider") or "openai_compat",
        "base_url": d["base_url"],
        "api_key_ref": d.get("api_key_ref") or "",
        "api_key_masked": mask_api_key(eff_key),
        "has_api_key": bool(eff_key),
        "has_custom_api_key": bool(raw_custom),
        "supports_vision": bool(d.get("supports_vision")),
        "is_free_local": bool(d.get("is_free_local")),
        "max_context": int(d.get("max_context") or 65536),
        "is_enabled": bool(d.get("is_enabled")),
        "is_default": bool(d.get("is_default")),
        "is_builtin": bool(d.get("is_builtin")),
        "last_test_status": d.get("last_test_status") or "",
        "last_test_message": d.get("last_test_message") or "",
        "last_tested_at": d.get("last_tested_at") or "",
        "created_at": d.get("created_at") or "",
        "updated_at": d.get("updated_at") or "",
    }


def list_models(conn: sqlite3.Connection, enabled_only: bool = False) -> Dict[str, Any]:
    sql = "SELECT * FROM model_configs"
    if enabled_only:
        sql += " WHERE is_enabled = 1"
    sql += " ORDER BY is_default DESC, is_builtin DESC, created_at ASC, id ASC"
    rows = conn.execute(sql).fetchall()
    items = [format_model_row(r) for r in rows]
    default_id = ""
    for item in items:
        if item["is_default"] and item["is_enabled"]:
            default_id = item["id"]
            break
    if not default_id and items:
        for item in items:
            if item["is_enabled"]:
                default_id = item["id"]
                break
    return {"items": items, "default_model_id": default_id}


def _validate_base_url(url: str) -> str:
    u = str(url or "").strip().rstrip("/")
    if not (u.startswith("http://") or u.startswith("https://")):
        raise ValueError("接口地址 base_url 仅允许 http:// 或 https:// 协议")
    if len(u) < 10:
        raise ValueError("接口地址 base_url 格式无效")
    return u


def save_model(conn: sqlite3.Connection, body: Dict[str, Any]) -> Dict[str, Any]:
    raw_id = str(body.get("id") or "").strip()
    display_name = str(body.get("display_name") or "").strip()
    model_id = str(body.get("model_id") or "").strip()
    provider = str(body.get("provider") or "openai_compat").strip() or "openai_compat"
    base_url = _validate_base_url(str(body.get("base_url") or ""))

    if not display_name:
        raise ValueError("显示名称 display_name 不能为空")
    if not model_id:
        raise ValueError("模型标识 model_id 不能为空")

    try:
        max_context = int(body.get("max_context") or 65536)
    except Exception:
        raise ValueError("上下文上限 max_context 必须为整数")
    if max_context < 1024:
        max_context = 1024

    supports_vision = 1 if body.get("supports_vision") else 0
    is_free_local = 1 if body.get("is_free_local") else 0
    is_enabled = 1 if body.get("is_enabled", True) else 0
    is_default = 1 if body.get("is_default") else 0
    now = utc_now()

    existing = conn.execute("SELECT * FROM model_configs WHERE id=?", (raw_id,)).fetchone() if raw_id else None
    if existing:
        ex_d = dict(existing)
        if is_default and not is_enabled:
            raise ValueError("不能将已停用的模型设为默认模型")
        if ex_d["is_default"] and not is_enabled:
            raise ValueError("不能停用当前默认模型，请先切换其他启用模型为默认")

        if body.get("clear_api_key"):
            new_api_key = ""
        elif "api_key" in body and body["api_key"] is not None and str(body["api_key"]).strip():
            cand = str(body["api_key"]).strip()
            # Ignore accidental re-submission of masked value
            if "****" in cand and cand == mask_api_key(resolve_effective_api_key(existing)):
                new_api_key = ex_d.get("api_key") or ""
            else:
                new_api_key = cand
        else:
            new_api_key = ex_d.get("api_key") or ""

        api_key_ref = str(body["api_key_ref"]).strip() if "api_key_ref" in body and body["api_key_ref"] is not None else (ex_d.get("api_key_ref") or "")

        with conn:
            if is_default:
                conn.execute("UPDATE model_configs SET is_default=0 WHERE id != ?", (raw_id,))
            conn.execute(
                """
                UPDATE model_configs
                SET display_name=?, model_id=?, provider=?, base_url=?, api_key=?, api_key_ref=?,
                    supports_vision=?, is_free_local=?, max_context=?, is_enabled=?,
                    is_default=CASE WHEN ?=1 THEN 1 ELSE is_default END,
                    updated_at=?
                WHERE id=?
                """,
                (
                    display_name,
                    model_id,
                    provider,
                    base_url,
                    new_api_key,
                    api_key_ref,
                    supports_vision,
                    is_free_local,
                    max_context,
                    is_enabled,
                    is_default,
                    now,
                    raw_id,
                ),
            )
            if "is_default" in body and not body["is_default"] and ex_d["is_default"]:
                # Prevent leaving zero default models if others exist
                other = conn.execute("SELECT id FROM model_configs WHERE id != ? AND is_enabled=1 LIMIT 1", (raw_id,)).fetchone()
                if not other:
                    raise ValueError("至少需要保留一个启用的默认模型")
                conn.execute("UPDATE model_configs SET is_default=0 WHERE id=?", (raw_id,))
                conn.execute("UPDATE model_configs SET is_default=1 WHERE id=?", (other["id"],))

        row = conn.execute("SELECT * FROM model_configs WHERE id=?", (raw_id,)).fetchone()
        return {"ok": True, "model": format_model_row(row)}

    # Create new custom model
    if raw_id:
        clean_id = re.sub(r"[^a-zA-Z0-9_\-]", "_", raw_id).strip("_")
        if not clean_id:
            clean_id = f"mdl-{uuid.uuid4().hex[:8]}"
    else:
        clean_id = f"mdl-{uuid.uuid4().hex[:8]}"

    if is_default and not is_enabled:
        raise ValueError("不能将已停用的模型设为默认模型")

    api_key = str(body.get("api_key") or "").strip()
    api_key_ref = str(body.get("api_key_ref") or "").strip()

    with conn:
        if is_default:
            conn.execute("UPDATE model_configs SET is_default=0")
        conn.execute(
            """
            INSERT INTO model_configs (
                id, display_name, model_id, provider, base_url, api_key, api_key_ref,
                supports_vision, is_free_local, max_context, is_enabled, is_default,
                is_builtin, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
            """,
            (
                clean_id,
                display_name,
                model_id,
                provider,
                base_url,
                api_key,
                api_key_ref,
                supports_vision,
                is_free_local,
                max_context,
                is_enabled,
                is_default,
                now,
                now,
            ),
        )
    row = conn.execute("SELECT * FROM model_configs WHERE id=?", (clean_id,)).fetchone()
    return {"ok": True, "model": format_model_row(row)}


def toggle_model(conn: sqlite3.Connection, model_key: str, is_enabled: Optional[bool] = None) -> Dict[str, Any]:
    if not model_key:
        raise ValueError("缺少模型 id")
    row = conn.execute("SELECT * FROM model_configs WHERE id=?", (model_key,)).fetchone()
    if not row:
        raise ValueError("模型配置不存在")
    target = (not bool(row["is_enabled"])) if is_enabled is None else bool(is_enabled)
    if not target and row["is_default"]:
        raise ValueError("不能停用当前默认模型，请先将其他启用模型设为默认")
    now = utc_now()
    with conn:
        conn.execute("UPDATE model_configs SET is_enabled=?, updated_at=? WHERE id=?", (1 if target else 0, now, model_key))
    updated = conn.execute("SELECT * FROM model_configs WHERE id=?", (model_key,)).fetchone()
    return {"ok": True, "model": format_model_row(updated)}


def set_default_model(conn: sqlite3.Connection, model_key: str) -> Dict[str, Any]:
    if not model_key:
        raise ValueError("缺少模型 id")
    row = conn.execute("SELECT * FROM model_configs WHERE id=?", (model_key,)).fetchone()
    if not row:
        raise ValueError("模型配置不存在")
    if not row["is_enabled"]:
        raise ValueError("请先启用该模型后再设为默认")
    now = utc_now()
    with conn:
        conn.execute("UPDATE model_configs SET is_default=0")
        conn.execute("UPDATE model_configs SET is_default=1, updated_at=? WHERE id=?", (now, model_key))
    updated = conn.execute("SELECT * FROM model_configs WHERE id=?", (model_key,)).fetchone()
    return {"ok": True, "model": format_model_row(updated)}


def delete_model(conn: sqlite3.Connection, model_key: str) -> Dict[str, Any]:
    if not model_key:
        raise ValueError("缺少模型 id")
    row = conn.execute("SELECT * FROM model_configs WHERE id=?", (model_key,)).fetchone()
    if not row:
        raise ValueError("模型配置不存在")
    if row["is_builtin"]:
        raise ValueError("内置预置模型不可删除，仅支持编辑或停用")
    if row["is_default"]:
        raise ValueError("不能删除当前默认模型，请先切换其他模型为默认")
    with conn:
        conn.execute("DELETE FROM model_configs WHERE id=?", (model_key,))
    return {"ok": True, "id": model_key}


def resolve_effective_model(conn: sqlite3.Connection, model_ref: str = "") -> Tuple[Optional[Dict[str, Any]], bool, str]:
    """Resolve model_ref to an enabled model config dict (including effective_api_key), falling back to enabled default."""
    ref = str(model_ref or "").strip()
    row = None
    if ref:
        row = conn.execute("SELECT * FROM model_configs WHERE id=? OR model_id=? LIMIT 1", (ref, ref)).fetchone()
    if row and row["is_enabled"]:
        d = dict(row)
        d["effective_api_key"] = resolve_effective_api_key(row)
        return d, False, ""

    fallback = conn.execute("SELECT * FROM model_configs WHERE is_default=1 AND is_enabled=1 LIMIT 1").fetchone()
    if not fallback:
        fallback = conn.execute(
            "SELECT * FROM model_configs WHERE is_enabled=1 ORDER BY is_free_local DESC, is_builtin DESC, created_at ASC LIMIT 1"
        ).fetchone()
    if fallback:
        d = dict(fallback)
        d["effective_api_key"] = resolve_effective_api_key(fallback)
        warn = f"模型 {ref or '(未指定)'} 已停用或不存在，已自动回退至默认模型 {d['display_name']}"
        return d, bool(ref), warn

    return None, True, "全库无可用已启用模型，请在「模型配置」中至少启用一个模型"


def _http_probe(url: str, headers: Dict[str, str], payload: Optional[Dict[str, Any]], timeout: int) -> Tuple[int, str]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if payload is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return int(resp.status), resp.read().decode("utf-8", errors="ignore")
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", errors="ignore")[:300]
        except Exception:
            pass
        return int(e.code), body


def test_model_connectivity(conn: sqlite3.Connection, model_key: str, timeout: int = 12) -> Dict[str, Any]:
    if not model_key:
        raise ValueError("缺少模型 id")
    row = conn.execute("SELECT * FROM model_configs WHERE id=?", (model_key,)).fetchone()
    if not row:
        raise ValueError("模型配置不存在")

    base_url = str(row["base_url"] or "").strip().rstrip("/")
    model_id = str(row["model_id"] or "").strip()
    eff_key = resolve_effective_api_key(row)
    now = utc_now()

    if not eff_key and not row["is_free_local"]:
        msg = "未配置有效 API Key"
        with conn:
            conn.execute(
                "UPDATE model_configs SET last_test_status='error', last_test_message=?, last_tested_at=?, updated_at=? WHERE id=?",
                (msg, now, now, model_key),
            )
        updated = conn.execute("SELECT * FROM model_configs WHERE id=?", (model_key,)).fetchone()
        return {"ok": False, "status": "error", "message": msg, "latency_ms": 0, "tested_at": now, "model": format_model_row(updated)}

    headers: Dict[str, str] = {"Content-Type": "application/json"}
    if eff_key:
        headers["Authorization"] = f"Bearer {eff_key}"

    chat_url = f"{base_url}/chat/completions"
    t0 = time.monotonic()
    status_str = "error"
    msg = ""

    try:
        payload: Dict[str, Any] = {
            "model": model_id,
            "messages": [{"role": "user", "content": "ping"}],
            "max_tokens": 1,
            "temperature": 0,
        }
        code, body_txt = _http_probe(chat_url, headers, payload, timeout=timeout)
        if code == 400:
            # Reasoning models (e.g. deepseek-reasoner) may reject max_tokens=1 or temperature=0
            payload2 = {
                "model": model_id,
                "messages": [{"role": "user", "content": "ping"}],
                "max_tokens": 16,
            }
            code, body_txt = _http_probe(chat_url, headers, payload2, timeout=timeout)

        if code == 200:
            parsed = json.loads(body_txt or "{}")
            if isinstance(parsed, dict) and parsed.get("choices"):
                status_str = "ok"
                latency_ms = max(1, int((time.monotonic() - t0) * 1000))
                msg = f"连通成功 ({latency_ms}ms)"
            else:
                msg = f"接口返回 200 但响应缺少 choices: {body_txt[:120]}"
        elif code in (404, 405):
            # Fallback probe GET /models
            m_code, m_body = _http_probe(f"{base_url}/models", headers, None, timeout=timeout)
            if m_code == 200:
                parsed = json.loads(m_body or "{}")
                if isinstance(parsed, dict) and isinstance(parsed.get("data"), list):
                    status_str = "ok"
                    latency_ms = max(1, int((time.monotonic() - t0) * 1000))
                    msg = f"/models 探测成功 ({latency_ms}ms)"
                else:
                    msg = f"/models 返回格式异常: {m_body[:120]}"
            else:
                msg = f"HTTP {code}: {body_txt[:140]}"
        else:
            msg = f"HTTP {code}: {body_txt[:160]}"
    except (urllib.error.URLError, TimeoutError, socket.timeout, OSError, ValueError) as e:
        msg = f"连接失败: {e}"

    latency_ms = max(1, int((time.monotonic() - t0) * 1000))
    with conn:
        conn.execute(
            "UPDATE model_configs SET last_test_status=?, last_test_message=?, last_tested_at=?, updated_at=? WHERE id=?",
            (status_str, msg, now, now, model_key),
        )
    updated = conn.execute("SELECT * FROM model_configs WHERE id=?", (model_key,)).fetchone()
    return {
        "ok": status_str == "ok",
        "status": status_str,
        "message": msg,
        "latency_ms": latency_ms,
        "tested_at": now,
        "model": format_model_row(updated),
    }
