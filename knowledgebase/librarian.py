"""Librarian: KnowledgeBase consistency engine.

Ported semantics from knowledgebase/librarian.py:
- SHA-256 content dedup for news pins
- authenticity arbitration (only more authentic data replaces existing)
- company updates, news pin upsert, market telemetry history
- emits event-bus notifications
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from knowledgebase import db


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _loads(value: Any, fallback: Any) -> Any:
    if value is None or value == "":
        return fallback
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except Exception:
        return fallback


class Librarian:
    def __init__(self, bus=None) -> None:
        self.bus = bus

    def hash_payload(self, content: str) -> str:
        return hashlib.sha256(content.strip().encode("utf-8")).hexdigest()

    async def _publish(self, kind: str, data: Dict[str, Any]) -> None:
        if self.bus is not None:
            await self.bus.publish(kind, data)

    def get_company(self, ticker: str) -> Optional[Dict[str, Any]]:
        rows = db.query("SELECT * FROM companies WHERE ticker = ?", (ticker,))
        if not rows:
            return None
        out = dict(rows[0])
        out["ownership"] = _loads(out.get("ownership"), [])
        out["affiliations"] = _loads(out.get("affiliation"), [])
        return out

    def get_all_companies(self) -> List[Dict[str, Any]]:
        rows = db.query("SELECT * FROM companies ORDER BY ticker ASC")
        out = []
        for row in rows:
            item = dict(row)
            item["ownership"] = _loads(item.get("ownership"), [])
            item["affiliations"] = _loads(item.get("affiliation"), [])
            out.append(item)
        return out

    async def update_company(
        self,
        ticker: str,
        name: str,
        sector: str = "General",
        ownership: Any = None,
        affiliation: Any = None,
        authenticity_score: float = 0.5,
        profile: Any = None,
    ) -> bool:
        existing = db.query("SELECT authenticity_score FROM companies WHERE ticker = ?", (ticker,))
        if existing and float(authenticity_score) < float(existing[0]["authenticity_score"] or 0):
            return False
        payload = {
            "ticker": ticker,
            "name": name or ticker,
            "sector": sector or "General",
            "ownership": ownership if ownership is not None else {},
            "affiliation": affiliation if affiliation is not None else [],
            "authenticity_score": float(authenticity_score),
        }
        if profile is not None:
            payload["profile"] = profile
        db.execute(
            "INSERT INTO companies (ticker, name, sector, ownership, affiliation, authenticity_score, last_updated) "
            "VALUES (?,?,?,?,?,?,?) ON CONFLICT(ticker) DO UPDATE SET name=excluded.name, sector=excluded.sector, "
            "ownership=excluded.ownership, affiliation=excluded.affiliation, "
            "authenticity_score=excluded.authenticity_score, last_updated=excluded.last_updated",
            (
                ticker,
                payload["name"],
                payload["sector"],
                json.dumps(payload["ownership"]),
                json.dumps(payload["affiliation"]),
                payload["authenticity_score"],
                _now_iso(),
            ),
        )
        await self._publish("company:updated", {"ticker": ticker, "name": payload["name"], "authenticity_score": authenticity_score})
        return True

    async def pin_news(
        self,
        ticker: str,
        title: str,
        content: str,
        source: str,
        authenticity_score: float = 0.5,
        sentiment_score: float = 0.0,
        url: str = "",
        impact_level: str = "MEDIUM",
        confidence: float = 0.8,
        topic: str = "financial",
    ) -> Optional[str]:
        content_hash = self.hash_payload(f"{title}_{content}_{url}")
        rows = db.query("SELECT id, authenticity_score FROM news_pins WHERE content_hash = ?", (content_hash,))
        now = _now_iso()
        if rows:
            existing = rows[0]
            if float(authenticity_score) > float(existing["authenticity_score"] or 0):
                db.execute(
                    "UPDATE news_pins SET title=?, content=?, source=?, authenticity_score=?, "
                    "sentiment_score=?, pinned_at=?, impact_level=?, confidence=?, topic=? WHERE id=?",
                    (title, content, source, float(authenticity_score), float(sentiment_score), now,
                     impact_level, float(confidence), topic, existing["id"]),
                )
                await self._publish("news:pinned", {"id": existing["id"], "ticker": ticker, "title": title, "sentiment_score": sentiment_score, "authenticity_score": authenticity_score})
                return str(existing["id"])
            return None
        pin_id = f"pin_{content_hash[:12]}"
        db.execute(
            "INSERT INTO news_pins (id, ticker, title, content, url, source, impact_level, confidence, "
            "authenticity_score, sentiment_score, pinned_at, content_hash, topic) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (pin_id, ticker, title, content, url, source, impact_level, float(confidence),
             float(authenticity_score), float(sentiment_score), now, content_hash, topic),
        )
        await self._publish("news:pinned", {"id": pin_id, "ticker": ticker, "title": title, "sentiment_score": sentiment_score, "authenticity_score": authenticity_score})
        return pin_id

    def get_company_pins(self, ticker: str, limit: int = 50) -> List[Dict[str, Any]]:
        rows = db.query("SELECT * FROM news_pins WHERE ticker = ? ORDER BY pinned_at DESC LIMIT ?", (ticker, limit))
        return [self._pin_row(r) for r in rows]

    def get_all_pins(self, limit: int = 100) -> List[Dict[str, Any]]:
        rows = db.query("SELECT * FROM news_pins ORDER BY pinned_at DESC LIMIT ?", (limit,))
        return [self._pin_row(r) for r in rows]

    @staticmethod
    def _pin_row(row) -> Dict[str, Any]:
        item = dict(row)
        pinned = item.get("pinned_at")
        try:
            ts = int(datetime.fromisoformat(pinned).timestamp() * 1000)
        except Exception:
            ts = int(datetime.now(timezone.utc).timestamp() * 1000)
        return {
            "id": item["id"],
            "ticker": item["ticker"],
            "title": item["title"],
            "summary": (item.get("content") or "")[:300],
            "source": item.get("source") or "unknown",
            "timestamp": ts,
            "impactLevel": item.get("impact_level") or "MEDIUM",
            "sentiment": float(item.get("sentiment_score") or 0.0),
            "confidence": float(item.get("confidence") or 0.8),
            "authenticity": float(item.get("authenticity_score") or 0.5),
            "url": item.get("url") or "",
            "topic": item.get("topic") or "financial",
        }

    def record_telemetry(self, ticker: str, price: float, volume: float = 0.0, high: float = 0.0, low: float = 0.0, change_pct: float = 0.0, authenticity_score: float = 0.9) -> None:
        db.execute(
            "INSERT INTO market_telemetry (ticker, price, volume, high_24h, low_24h, change_pct, timestamp, authenticity_score) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (ticker, float(price), float(volume), float(high), float(low), float(change_pct), _now_iso(), float(authenticity_score)),
        )

    def get_market_history(self, ticker: str, limit: int = 100) -> List[Dict[str, Any]]:
        rows = db.query(
            "SELECT * FROM market_telemetry WHERE ticker = ? ORDER BY id DESC LIMIT ?", (ticker, limit)
        )
        return [dict(r) for r in reversed(rows)]
