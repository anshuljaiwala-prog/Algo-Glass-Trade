"""SEC EDGAR company connector (official company metadata, server-side UA)."""
from __future__ import annotations

from typing import Any, Dict, Optional

import httpx

from harvester.apis.base import cfg_keys

SEC_TICKERS = "https://www.sec.gov/files/company_tickers.json"
SEC_SUBMISSIONS = "https://data.sec.gov/submissions/CIK{cik}.json"


class SecConnector:
    name = "sec_edgar"
    kind = "company"
    _ticker_map: Optional[Dict[str, str]] = None

    async def _load_map(self, user_agent: str) -> Dict[str, str]:
        if SecConnector._ticker_map is not None:
            return SecConnector._ticker_map
        async with httpx.AsyncClient(timeout=25, headers={"User-Agent": user_agent}) as client:
            res = await client.get(SEC_TICKERS)
            res.raise_for_status()
            data = res.json()
        mapping = {}
        for row in data.values():
            mapping[str(row.get("ticker", "")).upper()] = str(row.get("cik_str", "")).zfill(10)
        SecConnector._ticker_map = mapping
        return mapping

    async def fetch_company(self, cfg: Dict[str, Any], ticker: str) -> Optional[Dict[str, Any]]:
        user_agent = cfg_keys(cfg)["sec_user_agent"]
        mapping = await self._load_map(user_agent)
        cik = mapping.get(ticker.upper())
        if not cik:
            return None
        async with httpx.AsyncClient(timeout=25, headers={"User-Agent": user_agent}) as client:
            res = await client.get(SEC_SUBMISSIONS.format(cik=int(cik)))
            if res.status_code != 200:
                return None
            data = res.json()
        name = str(data.get("name") or ticker)
        filings = (data.get("filings") or {}).get("recent") or {}
        forms = filings.get("form") or []
        affiliations = sorted({f"SEC filing {f}" for f in forms[:5]})
        return {
            "ticker": ticker.upper(), "name": name,
            "sector": str(data.get("sicDescription") or "General"),
            "ownership": [], "affiliations": affiliations,
            "profile": {"cik": cik, "sic": data.get("sic"), "tickers": data.get("tickers")},
            "source": "sec_edgar", "authenticity_score": 1.0,
        }
