"""Backend-hosted LLM client with hard daily caps and rate limiting (Phase 2B-1).

Only the research question (and optional preset terms) is ever sent to the
LLM. The shared key stays inside this process and is redacted from every
error message. All persistence uses the llm_usage table in SQLite.
"""

from __future__ import annotations

import json
import re
import sqlite3
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from . import db
from .keyvault import Settings, cost_usd
from .security import RateLimiter

Transport = Callable[[str, Dict[str, str], Dict[str, Any], int], Dict[str, Any]]


class LlmError(RuntimeError):
    """Sanitized LLM failure; message never contains the API key."""

    def __init__(self, code: str, message: str, status: int = 502):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


class LlmBudgetError(LlmError):
    """Daily cap or rate limit hit."""

    def __init__(self, code: str, message: str, retry_after: int = 0):
        super().__init__(code, message, status=429)
        self.retry_after = retry_after


class LlmUnavailable(LlmError):
    """No key configured; callers should fall back to the offline template."""

    def __init__(self, message: str = "Backend-hosted model is not configured."):
        super().__init__("not_configured", message, status=503)


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def utc_today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def sanitize(text: str, api_key: str = "") -> str:
    """Remove key-like material from any error text before it is stored or shown."""
    s = str(text or "")
    if api_key:
        s = s.replace(api_key, "[redacted]")
    s = re.sub(r"sk-[A-Za-z0-9_\-]{8,}", "[redacted]", s)
    s = re.sub(r"(?i)(authorization|bearer)\s*[:=]?\s*\S+", r"\1 [redacted]", s)
    return s[:400]


def _urllib_transport(url: str, headers: Dict[str, str], payload: Dict[str, Any], timeout: int) -> Dict[str, Any]:
    """POST JSON to an OpenAI-compatible /chat/completions endpoint."""
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - configured endpoint
            body = resp.read().decode("utf-8", errors="replace")
            return json.loads(body)
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
        except Exception:  # pragma: no cover - best effort
            detail = ""
        if exc.code == 402 or "insufficient_balance" in detail:
            raise LlmError(
                "insufficient_balance",
                "LLM 服务商返回 402：账户余额不足（insufficient_balance）。"
                "请给服务端 API Key 所在账户充值，或在部署平台换一个可用的 Key / 供应商。",
                status=402,
            )
        raise LlmError("http_error", f"LLM endpoint returned HTTP {exc.code}. {detail}", status=502)
    except urllib.error.URLError as exc:
        raise LlmError("network_error", f"Could not reach LLM endpoint: {exc.reason}", status=502)
    except TimeoutError:
        raise LlmError("timeout", "LLM endpoint timed out.", status=504)
    except json.JSONDecodeError:
        raise LlmError("bad_response", "LLM endpoint returned invalid JSON.", status=502)


def usage_today(db_path: Path | str, day: Optional[str] = None) -> Dict[str, Any]:
    """Aggregate today's usage (UTC) from the llm_usage table."""
    day = day or utc_today()
    conn = db.connect(db_path)
    try:
        row = conn.execute(
            "SELECT COUNT(*) AS calls, COALESCE(SUM(spend_usd), 0) AS spend, "
            "COALESCE(SUM(tokens_in), 0) AS tin, COALESCE(SUM(tokens_out), 0) AS tout "
            "FROM llm_usage WHERE day = ?",
            (day,),
        ).fetchone()
    finally:
        conn.close()
    return {
        "day": day,
        "calls": int(row["calls"] or 0),
        "spend_usd": round(float(row["spend"] or 0.0), 6),
        "tokens_in": int(row["tin"] or 0),
        "tokens_out": int(row["tout"] or 0),
    }


def budget_status(db_path: Path | str, settings: Settings) -> Dict[str, Any]:
    """Public, key-free budget snapshot for the frontend."""
    used = usage_today(db_path)
    return {
        "calls_today": used["calls"],
        "calls_remaining": max(0, settings.daily_call_cap - used["calls"]),
        "spend_today_usd": used["spend_usd"],
        "spend_remaining_usd": round(max(0.0, settings.daily_spend_cap - used["spend_usd"]), 6),
    }


class LlmClient:
    """Thin OpenAI-compatible client guarded by the daily cap and rate limiter."""

    def __init__(
        self,
        settings: Settings,
        db_path: Optional[Path | str] = None,
        transport: Optional[Transport] = None,
        limiter: Optional[RateLimiter] = None,
    ):
        self.settings = settings
        self.db_path = Path(db_path) if db_path is not None else None
        self.transport: Transport = transport or _urllib_transport
        self.limiter = limiter or RateLimiter(settings.rate_per_minute, 60)

    def _check_budget(self, actor: str, kind: str = "strategy") -> Optional[int]:
        if self.limiter is not None:
            allowed, retry = self.limiter.allow("llm:" + str(actor or "anon"))
            if not allowed:
                raise LlmBudgetError(
                    "rate_limited",
                    "Too many AI requests. Please wait a moment and try again.",
                    retry_after=retry,
                )
        if self.db_path is None:
            return None
        if self.settings.daily_call_cap <= 0 or self.settings.daily_spend_cap <= 0:
            raise LlmBudgetError("quota_exceeded", "The daily AI quota is disabled on this server.")
        used = usage_today(self.db_path)
        if used["calls"] >= self.settings.daily_call_cap:
            raise LlmBudgetError("quota_exceeded", "The daily AI call cap has been reached; using the offline template instead.")
        if used["spend_usd"] >= self.settings.daily_spend_cap:
            raise LlmBudgetError("quota_exceeded", "The daily AI spend cap has been reached; using the offline template instead.")
        conn = db.connect(self.db_path)
        try:
            cur = conn.execute(
                "INSERT INTO llm_usage (day, at, kind, provider, model, status) VALUES (?, ?, ?, ?, ?, 'pending')",
                (utc_today(), utc_now(), kind, self.settings.provider, self.settings.model),
            )
            conn.commit()
            return int(cur.lastrowid)
        finally:
            conn.close()

    def _finish_budget(self, row_id: Optional[int], tokens_in: int, tokens_out: int, status: str, error: str = "") -> None:
        if row_id is None or self.db_path is None:
            return
        conn = db.connect(self.db_path)
        try:
            conn.execute(
                "UPDATE llm_usage SET tokens_in = ?, tokens_out = ?, spend_usd = ?, status = ?, error = ? WHERE id = ?",
                (
                    tokens_in,
                    tokens_out,
                    cost_usd(self.settings, tokens_in, tokens_out),
                    status,
                    sanitize(error, self.settings.api_key),
                    row_id,
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def chat(
        self,
        messages: List[Dict[str, str]],
        actor: str = "anon",
        kind: str = "strategy",
        temperature: float = 0.2,
        max_tokens: int = 1400,
    ) -> Dict[str, Any]:
        """Call the chat endpoint and return content + token usage."""
        if not self.settings.enabled:
            raise LlmUnavailable()
        row_id = self._check_budget(actor, kind)
        url = self.settings.base_url.rstrip("/") + "/chat/completions"
        payload = {
            "model": self.settings.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }
        headers = {
            "Content-Type": "application/json",
            "Authorization": "Bearer " + self.settings.api_key,
        }
        tokens_in = 0
        tokens_out = 0
        try:
            data = self.transport(url, headers, payload, self.settings.timeout_seconds)
            choices = data.get("choices") or []
            content = ""
            finish_reason = ""
            if choices:
                content = ((choices[0] or {}).get("message") or {}).get("content") or ""
                finish_reason = str((choices[0] or {}).get("finish_reason") or "")
            usage = data.get("usage") or {}
            tokens_in = int(usage.get("prompt_tokens") or 0)
            tokens_out = int(usage.get("completion_tokens") or 0)
            if not content.strip():
                raise LlmError("empty_response", "The model returned an empty response.")
            self._finish_budget(row_id, tokens_in, tokens_out, "ok")
            return {
                "content": content,
                "model": str(data.get("model") or self.settings.model),
                "provider": self.settings.provider,
                "tokens_in": tokens_in,
                "tokens_out": tokens_out,
                "finish_reason": finish_reason,
            }
        except LlmError as exc:
            msg = sanitize(exc.message, self.settings.api_key)
            self._finish_budget(row_id, tokens_in, tokens_out, "error", msg)
            raise LlmError(exc.code, msg, status=exc.status) from None
        except Exception as exc:  # unexpected transport failure: sanitize and wrap
            msg = sanitize(str(exc), self.settings.api_key)
            self._finish_budget(row_id, tokens_in, tokens_out, "error", msg)
            raise LlmError("transport_error", msg)

    def public_status(self) -> Dict[str, Any]:
        """Everything the frontend may know about the backend model (no key)."""
        status = {"enabled": self.settings.enabled}
        status.update(self.settings.public_dict())
        if self.db_path is not None:
            status.update(budget_status(self.db_path, self.settings))
        return status
