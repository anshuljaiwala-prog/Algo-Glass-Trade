"""Screener: authenticity tiers + deterministic Jaccard dedup gate.

Combines the upgraded system's authenticity scoring/sentiment heuristic with
the HTF requirements (deterministic Jaccard dedup window, token bucket rate
limit, backpressure queue, minimum confidence).
"""
from __future__ import annotations

import re
import time
from collections import deque
from typing import Any, Deque, Dict, List, Optional, Tuple

AUTHENTICITY_TIERS = {
    "sec_edgar": 1.0,
    "direct_exchange": 0.98,
    "alpaca": 0.95,
    "nasdaq_official": 0.95,
    "finnhub": 0.85,
    "reuters": 0.90,
    "bloomberg": 0.90,
    "yfinance_official": 0.85,
    "ap_news": 0.85,
    "financial_times": 0.85,
    "marketwatch": 0.75,
    "seeking_alpha": 0.65,
    "social_sentiment": 0.40,
    "unverified_web": 0.30,
}

POS_WORDS = ["surge", "jump", "beat", "record", "profit", "bull", "upgrade", "outperform", "growth", "breakthrough"]
NEG_WORDS = ["plunge", "drop", "miss", "loss", "bear", "downgrade", "probe", "investigation", "lawsuit", "decline", "warn"]


def causality_impact(text: str) -> str:
    if re.search(r"crash|bankrupt|fraud|downgrade|lawsuit|investigation", text, re.I):
        return "CRITICAL"
    if re.search(r"earnings|guidance|merger|acquisition|upgrade", text, re.I):
        return "HIGH"
    return "MEDIUM"


def heuristic_sentiment(text: str) -> float:
    score = 0.0
    low = text.lower()
    for word in POS_WORDS:
        if word in low:
            score += 0.2
    for word in NEG_WORDS:
        if word in low:
            score -= 0.2
    return max(-1.0, min(1.0, score))


def normalize_text(text: str) -> List[str]:
    return [t for t in re.sub(r"[^a-z0-9\s]", " ", text.lower()).split() if len(t) > 1]


def jaccard(a: List[str], b: List[str]) -> float:
    if not a and not b:
        return 1.0
    sa, sb = set(a), set(b)
    inter = len(sa & sb)
    union = len(sa | sb)
    return 0.0 if union == 0 else inter / union


class Screener:
    def __init__(self, min_authenticity: float = 0.3, min_confidence: float = 0.0,
                 dedup_window_ms: int = 3_600_000, dedup_threshold: float = 0.8) -> None:
        self.min_authenticity = min_authenticity
        self.min_confidence = min_confidence
        self.dedup_window_ms = dedup_window_ms
        self.dedup_threshold = dedup_threshold
        self.accepted = 0
        self.rejected: Dict[str, int] = {}
        self._seen: Deque[Tuple[str, str, int]] = deque(maxlen=500)
        self._queue: Deque[Dict[str, Any]] = deque(maxlen=500)
        self._tokens = 20.0
        self._capacity = 20.0
        self._refill_per_sec = 0.5
        self._last_refill = time.time()

    def configure(self, settings: Dict[str, Any]) -> None:
        """Apply the user's screener settings (min confidence, Jaccard dedup gate)."""
        self.min_confidence = float(settings.get("minConfidence", self.min_confidence) or 0.0)
        self.dedup_window_ms = int(settings.get("dedupWindowMs", self.dedup_window_ms) or 0)
        self.dedup_threshold = float(settings.get("dedupThreshold", self.dedup_threshold) or 0.0)

    # --- authenticity -------------------------------------------------
    def calculate_authenticity(self, source: str, raw_score: Optional[float] = None) -> float:
        if raw_score is not None:
            return max(0.0, min(1.0, float(raw_score)))
        key = (source or "unverified_web").lower().replace(" ", "_")
        for name, value in AUTHENTICITY_TIERS.items():
            if name in key:
                return value
        return 0.5

    # --- data payloads ------------------------------------------------
    def screen_company_payload(self, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        ticker = str(payload.get("ticker", "")).strip().upper()
        if not ticker:
            return None
        auth = self.calculate_authenticity(payload.get("source", "unverified_web"), payload.get("authenticity_score"))
        if auth < self.min_authenticity:
            self._reject("company_low_authenticity")
            return None
        return {
            "ticker": ticker,
            "name": str(payload.get("name", ticker)).strip(),
            "sector": str(payload.get("sector", "General")),
            "ownership": payload.get("ownership", {}),
            "affiliation": payload.get("affiliation", []),
            "authenticity_score": auth,
            "source": payload.get("source", "unverified_web"),
        }

    def screen_news_payload(self, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        ticker = str(payload.get("ticker", "")).strip().upper()
        title = str(payload.get("title", "")).strip()
        if not ticker or not title:
            return None
        auth = self.calculate_authenticity(payload.get("source", "unverified_web"), payload.get("authenticity_score"))
        if auth < self.min_authenticity:
            self._reject("low_authenticity")
            return None
        sentiment = payload.get("sentiment_score")
        if sentiment is None:
            sentiment = heuristic_sentiment(f"{title} {payload.get('content', '')}")
        return {
            "ticker": ticker,
            "title": title,
            "content": payload.get("content", ""),
            "url": payload.get("url", ""),
            "source": payload.get("source", "unverified_web"),
            "authenticity_score": auth,
            "sentiment_score": float(sentiment),
            "impact_level": payload.get("impact_level") or causality_impact(title),
            "confidence": float(payload.get("confidence", 0.8)),
        }

    # --- screening gate -----------------------------------------------
    def _reject(self, reason: str) -> None:
        self.rejected[reason] = self.rejected.get(reason, 0) + 1

    def _refill(self) -> None:
        now = time.time()
        elapsed = max(0.0, now - self._last_refill)
        self._last_refill = now
        self._tokens = min(self._capacity, self._tokens + elapsed * self._refill_per_sec)

    def screen_event(self, event: Dict[str, Any], now_ms: Optional[int] = None) -> bool:
        """Apply min-confidence, deterministic Jaccard dedup and token bucket."""
        now_ms = now_ms or int(time.time() * 1000)
        if float(event.get("confidence", 0.8)) < self.min_confidence:
            self._reject("low_confidence")
            return False
        text = f"{event.get('title', '')} {event.get('ticker', '')}"
        tokens = normalize_text(text)
        self._seen = deque([(k, t, at) for (k, t, at) in self._seen if now_ms - at <= self.dedup_window_ms], maxlen=500)
        for _, prev_text, _ in self._seen:
            if jaccard(tokens, normalize_text(prev_text)) >= self.dedup_threshold:
                self._reject("duplicate")
                return False
        self._refill()
        if self._tokens < 1.0:
            self._reject("token_bucket")
            return False
        self._tokens -= 1.0
        self._seen.append((str(event.get("id", "")), text, now_ms))
        self.accepted += 1
        return True

    def stats(self) -> Dict[str, Any]:
        return {"accepted": self.accepted, "rejected": dict(self.rejected)}
