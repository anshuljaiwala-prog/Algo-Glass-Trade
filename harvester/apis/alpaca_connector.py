"""Alpaca market-data connector (real REST bars, server-side keys only)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

import httpx

from harvester.apis.base import TF_MAP, cfg_keys

ALPACA_BARS = "https://data.alpaca.markets/v2/stocks/bars"


class AlpacaConnector:
    name = "alpaca"
    kind = "market_data"

    async def fetch_bars(self, cfg: Dict[str, Any], symbol: str) -> List[Dict[str, Any]]:
        keys = cfg_keys(cfg)
        if not keys["alpaca_key_id"] or not keys["alpaca_secret"]:
            raise RuntimeError("Alpaca keys are not configured (set them in the environment or Connections)")
        tf = TF_MAP.get(str(cfg.get("timeframe", "1m")), "1Min")
        start = (datetime.now(timezone.utc) - timedelta(days=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
        params = {"symbols": symbol, "timeframe": tf, "limit": 1000, "feed": (cfg.get("alpaca") or {}).get("feed", "iex"), "start": start}
        headers = {"APCA-API-KEY-ID": keys["alpaca_key_id"], "APCA-API-SECRET-KEY": keys["alpaca_secret"]}
        async with httpx.AsyncClient(timeout=25) as client:
            res = await client.get(ALPACA_BARS, params=params, headers=headers)
            res.raise_for_status()
            data = res.json()
        raw = (data.get("bars") or {}).get(symbol) or []
        bars = []
        for b in raw:
            try:
                ts = int(datetime.fromisoformat(str(b["t"]).replace("Z", "+00:00")).timestamp() * 1000)
            except Exception:
                continue
            bars.append({
                "symbol": symbol, "tf": str(cfg.get("timeframe", "1m")), "t": ts,
                "o": float(b.get("o", 0)), "h": float(b.get("h", 0)),
                "l": float(b.get("l", 0)), "c": float(b.get("c", 0)),
                "v": float(b.get("v", 0) or 0), "source": "alpaca",
            })
        return bars
