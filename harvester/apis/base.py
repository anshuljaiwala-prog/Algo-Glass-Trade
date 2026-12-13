"""Shared connector configuration helpers.

Keys come from the stored config (set through the UI, stored server-side) or
from environment variables. Nothing is fabricated: a disabled or unconfigured
provider reports that honestly instead of inventing data.
"""
from __future__ import annotations

from typing import Any, Dict

TF_MAP = {
    "1m": "1Min", "5m": "5Min", "15m": "15Min",
    "1h": "1Hour", "4h": "4Hour", "1d": "1Day",
}


def cfg_keys(cfg: Dict[str, Any]) -> Dict[str, str]:
    from environment.config import env_keys

    env = env_keys()
    alpaca = cfg.get("alpaca") or {}
    finnhub = cfg.get("finnhub") or {}
    sec = cfg.get("sec") or {}
    return {
        "alpaca_key_id": str(alpaca.get("keyId") or env["alpaca_key_id"]),
        "alpaca_secret": str(alpaca.get("secretKey") or env["alpaca_secret"]),
        "finnhub_token": str(finnhub.get("token") or env["finnhub_token"]),
        "sec_user_agent": str(sec.get("userAgent") or env["sec_user_agent"]),
    }
