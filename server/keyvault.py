"""Server-side key vault for the backend-hosted LLM (Phase 2B-1).

The ONE shared team key lives only in server/.env (gitignored). This module
loads settings from that file and the process environment; the key value is
never logged, returned to the frontend, or written to exports. Tests inject
their own Settings so no unit test ever reads a real key.

Settings precedence: real process environment > server/.env > defaults.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Mapping, Optional

DEFAULT_PROVIDER = "deepseek"

# OpenAI-compatible endpoints. "custom" requires LITMAP_LLM_BASE_URL.
PROVIDER_PRESETS: Dict[str, Dict[str, object]] = {
    "deepseek": {
        "label": "DeepSeek",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
        "price_in_per_1k": 0.00027,
        "price_out_per_1k": 0.0011,
    },
    "qwen": {
        "label": "Qwen (DashScope)",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen-plus",
        "price_in_per_1k": 0.0004,
        "price_out_per_1k": 0.0012,
    },
    "kimi": {
        "label": "Kimi (Moonshot)",
        "base_url": "https://api.moonshot.cn/v1",
        "model": "moonshot-v1-8k",
        "price_in_per_1k": 0.00084,
        "price_out_per_1k": 0.00084,
    },
    "custom": {
        "label": "Custom (OpenAI-compatible)",
        "base_url": "",
        "model": "",
        "price_in_per_1k": 0.0,
        "price_out_per_1k": 0.0,
    },
}


class KeyVaultError(RuntimeError):
    """Raised for invalid configuration (never contains the key value)."""


def env_file_path() -> Path:
    """Location of the gitignored server/.env file."""
    return Path(__file__).resolve().parent / ".env"


def parse_env_text(text: str) -> Dict[str, str]:
    """Parse a simple KEY=VALUE .env file (comments, blanks, optional quotes)."""
    out: Dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key:
            out[key] = value
    return out


def read_env_file(path: Optional[Path] = None) -> Dict[str, str]:
    """Return variables from server/.env, or an empty dict when it is absent."""
    p = Path(path) if path is not None else env_file_path()
    try:
        if not p.is_file():
            return {}
        return parse_env_text(p.read_text(encoding="utf-8"))
    except OSError:
        return {}


def _as_int(value: Optional[str], default: int, minimum: int = 0) -> int:
    try:
        n = int(str(value).strip())
    except (TypeError, ValueError):
        return default
    return max(minimum, n)


def _as_float(value: Optional[str], default: float, minimum: float = 0.0) -> float:
    try:
        n = float(str(value).strip())
    except (TypeError, ValueError):
        return default
    return max(minimum, n)


@dataclass(frozen=True)
class Settings:
    """Resolved backend LLM settings (the key is excluded from repr)."""

    provider: str = DEFAULT_PROVIDER
    base_url: str = ""
    model: str = ""
    daily_call_cap: int = 50
    daily_spend_cap: float = 0.50
    rate_per_minute: int = 6
    timeout_seconds: int = 40
    price_in_per_1k: float = 0.0
    price_out_per_1k: float = 0.0
    api_key: str = field(default="", repr=False)

    @property
    def enabled(self) -> bool:
        """True only when a key plus an endpoint and model are configured."""
        return bool(self.api_key and self.base_url and self.model)

    def public_dict(self) -> Dict[str, object]:
        """Safe status for the frontend: never includes the key."""
        return {
            "enabled": self.enabled,
            "provider": self.provider,
            "provider_label": PROVIDER_PRESETS.get(self.provider, PROVIDER_PRESETS["custom"])["label"],
            "model": self.model,
            "daily_call_cap": self.daily_call_cap,
            "daily_spend_cap": self.daily_spend_cap,
            "rate_per_minute": self.rate_per_minute,
            "key_configured": bool(self.api_key),
        }


def build_settings(values: Mapping[str, str]) -> Settings:
    """Build Settings from a flat KEY=VALUE mapping."""
    provider = (values.get("LITMAP_LLM_PROVIDER") or DEFAULT_PROVIDER).strip().lower()
    if provider not in PROVIDER_PRESETS:
        provider = DEFAULT_PROVIDER
    preset = PROVIDER_PRESETS[provider]
    base_url = (values.get("LITMAP_LLM_BASE_URL") or preset["base_url"] or "").strip().rstrip("/")
    model = (values.get("LITMAP_LLM_MODEL") or preset["model"] or "").strip()
    api_key = (values.get("LITMAP_API_KEY") or "").strip()
    # The placeholder in .env.example must never be treated as a credential.
    if api_key.lower() in ("sk-your-key-here", "your-key-here", "changeme"):
        api_key = ""
    return Settings(
        provider=provider,
        base_url=base_url,
        model=model,
        daily_call_cap=_as_int(values.get("LITMAP_DAILY_CALL_CAP"), 50, 0),
        daily_spend_cap=_as_float(values.get("LITMAP_DAILY_SPEND_CAP"), 0.50, 0.0),
        rate_per_minute=_as_int(values.get("LITMAP_RATE_PER_MINUTE"), 6, 1),
        timeout_seconds=_as_int(values.get("LITMAP_LLM_TIMEOUT"), 40, 1),
        price_in_per_1k=_as_float(values.get("LITMAP_PRICE_IN_PER_1K"), float(preset["price_in_per_1k"])),
        price_out_per_1k=_as_float(values.get("LITMAP_PRICE_OUT_PER_1K"), float(preset["price_out_per_1k"])),
        api_key=api_key,
    )


def load_settings(
    env_path: Optional[Path] = None,
    environ: Optional[Mapping[str, str]] = None,
) -> Settings:
    """Merge server/.env with the process environment and build Settings."""
    values: Dict[str, str] = {}
    values.update(read_env_file(env_path))
    env = os.environ if environ is None else environ
    for key in (
        "LITMAP_API_KEY",
        "LITMAP_LLM_PROVIDER",
        "LITMAP_LLM_MODEL",
        "LITMAP_LLM_BASE_URL",
        "LITMAP_DAILY_CALL_CAP",
        "LITMAP_DAILY_SPEND_CAP",
        "LITMAP_RATE_PER_MINUTE",
        "LITMAP_LLM_TIMEOUT",
        "LITMAP_PRICE_IN_PER_1K",
        "LITMAP_PRICE_OUT_PER_1K",
    ):
        if key in env:
            # An explicitly set (even empty) environment variable overrides server/.env,
            # so LITMAP_API_KEY="" can disable the hosted model for a specific process.
            values[key] = env[key]
    return build_settings(values)


def cost_usd(settings: Settings, tokens_in: int, tokens_out: int) -> float:
    """Deterministic spend estimate from token counts and per-1K prices."""
    return round(
        (max(0, tokens_in) / 1000.0) * settings.price_in_per_1k
        + (max(0, tokens_out) / 1000.0) * settings.price_out_per_1k,
        8,
    )
