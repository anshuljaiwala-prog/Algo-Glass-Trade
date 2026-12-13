"""Finnhub news connector (real REST company news, server-side token only)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

import httpx

from harvester.apis.base import cfg_keys

FINNHUB_NEWS = "https://finnhub.io/api/v1/company-news"


class FinnhubConnector:
    name = "finnhub"
    kind = "news"

    async def fetch_news(self, cfg: Dict[str, Any], symbols: List[str]) -> List[Dict[str, Any]]:
        token = cfg_keys(cfg)["finnhub_token"]
        if not token:
            raise RuntimeError("Finnhub token is not configured (set them in the environment or Connections)")
        today = datetime.now(timezone.utc).date()
        frm = (today - timedelta(days=3)).isoformat()
        to = today.isoformat()
        out: List[Dict[str, Any]] = []
        async with httpx.AsyncClient(timeout=25) as client:
            for symbol in symbols:
                res = await client.get(
                    FINNHUB_NEWS,
                    params={"symbol": symbol, "from": frm, "to": to, "token": token},
                )
                if res.status_code != 200:
                    continue
                for item in res.json() or []:
                    headline = str(item.get("headline") or "").strip()
                    if not headline:
                        continue
                    out.append({
                        "id": str(item.get("id") or item.get("url") or f"{item.get('datetime')}-{symbol}"),
                        "ticker": symbol,
                        "title": headline,
                        "content": str(item.get("summary") or headline),
                        "url": str(item.get("url") or ""),
                        "source": str(item.get("source") or "finnhub"),
                        "timestamp": int(item.get("datetime") or 0) * 1000 or int(datetime.now(timezone.utc).timestamp() * 1000),
                        "confidence": 0.8,
                    })
        return out
