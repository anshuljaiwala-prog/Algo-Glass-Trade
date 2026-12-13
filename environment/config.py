"""Backend configuration.

Provider keys are read from the environment (or an untracked .env loaded by the
process) and never returned to the browser. The public harvester config mirrors
the existing HTF HarvesterConfig shape, but key fields are redacted.
"""
from __future__ import annotations

import copy
import os
from typing import Any, Dict

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DATABASE_PATH = os.environ.get(
    "HTF_DB_PATH",
    os.path.join(PROJECT_ROOT, "data", "knowledgebase.db"),
)

DEFAULT_CONFIG: Dict[str, Any] = {
    "proxyBaseUrl": os.environ.get("HTF_BACKEND_URL", "http://localhost:8000/api/harvester"),
    "alpaca": {
        "enabled": True,
        "wsPath": "/alpaca/stream",
        "barsPath": "/alpaca/bars",
        "keyId": "",
        "secretKey": "",
        "feed": os.environ.get("ALPACA_FEED", "iex"),
    },
    "finnhub": {
        "enabled": True,
        "newsPath": "/finnhub/news",
        "token": "",
        "pollMs": int(os.environ.get("FINNHUB_POLL_MS", "60000")),
    },
    "sec": {
        "enabled": True,
        "basePath": "/sec",
        "userAgent": os.environ.get("SEC_USER_AGENT", "HTF-Env contact@example.com"),
    },
    "symbols": ["AAPL", "MSFT", "NVDA"],
    "timeframe": os.environ.get("HTF_TIMEFRAME", "1m"),
    "screener": {"minConfidence": 0.5, "dedupWindowMs": 3600000, "dedupThreshold": 0.8},
}


def env_keys() -> Dict[str, str]:
    return {
        "alpaca_key_id": os.environ.get("ALPACA_API_KEY_ID", ""),
        "alpaca_secret": os.environ.get("ALPACA_API_SECRET_KEY", ""),
        "finnhub_token": os.environ.get("FINNHUB_API_KEY", ""),
        "sec_user_agent": os.environ.get("SEC_USER_AGENT", "HTF-Env contact@example.com"),
    }


def merge_config(base: Dict[str, Any], patch: Dict[str, Any]) -> Dict[str, Any]:
    """Deep-merge a partial config patch over the stored config."""
    out = copy.deepcopy(base)
    for k, v in (patch or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = merge_config(out[k], v)
        else:
            out[k] = v
    return out


def redact_config(cfg: Dict[str, Any]) -> Dict[str, Any]:
    """Never expose raw secrets; the UI only needs masked display + presence."""
    out = copy.deepcopy(cfg)
    alp = out.get("alpaca") or {}
    key_id = str(alp.get("keyId") or env_keys()["alpaca_key_id"])
    secret = str(alp.get("secretKey") or env_keys()["alpaca_secret"])
    alp["keyId"] = f"••••{key_id[-4:]}" if key_id else ""
    alp["secretKey"] = ""
    alp["hasSecretKey"] = bool(secret)
    out["alpaca"] = alp
    fh = out.get("finnhub") or {}
    token = str(fh.get("token") or env_keys()["finnhub_token"])
    fh["token"] = f"••••{token[-4:]}" if token else ""
    fh["hasToken"] = bool(token)
    out["finnhub"] = fh
    return out
