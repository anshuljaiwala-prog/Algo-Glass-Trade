"""Alpaca streaming connectors: real bars and real news over WebSocket.

Same server-side keys as the REST connector. Both sockets stay open and push
each message, so the harvester does not poll. A missing key is reported, never
faked. A news item with no ticker is stored under the label MARKET and tagged
with a topic taken from its own text.
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime
from typing import Any, Awaitable, Callable, Dict, List, Optional

import websockets

from harvester.apis.base import cfg_keys

STREAM_ROOT = "wss://stream.data.alpaca.markets"
NEWS_URL = f"{STREAM_ROOT}/v1beta1/news"
MARKET_TICKER = "MARKET"

# Alpaca plan limits for stock streams. The free Basic plan gives the IEX
# feed only and rejects a socket that asks for more than 30 symbols (error
# 405). Algo Trader Plus raises the limit and opens the SIP feed, which is
# the one that carries every US exchange.
SYMBOL_LIMITS = {"iex": 30}


def plan_symbols(symbols: List[str], feed: str) -> tuple[List[str], Optional[str]]:
    """Fit a watchlist to the plan. Returns the symbols the socket may take,
    plus a plain error when the plan cannot carry all of them."""
    limit = SYMBOL_LIMITS.get(feed)
    if limit and len(symbols) > limit:
        return list(symbols[:limit]), (
            f"Alpaca {feed} feed allows {limit} symbols per stream; "
            f"{len(symbols)} are configured. Only the first {limit} stream live. "
            "Every US exchange needs the sip feed (Algo Trader Plus)."
        )
    return list(symbols), None

ECONOMIC_TERMS = (
    "inflation", "cpi", "gdp", "unemployment", "payroll", "jobs report",
    "interest rate", "fomc", "federal reserve", "central bank", "recession",
    "tariff", "retail sales", "consumer price", "producer price",
    "treasury yield", "rate cut", "rate hike", "trade deficit", "monetary policy",
)


def topic_for(title: str, content: str = "", has_symbols: bool = False) -> str:
    """Tag one item from its own words and symbols only."""
    text = f"{title} {content}".lower()
    if any(term in text for term in ECONOMIC_TERMS):
        return "economic"
    if has_symbols:
        return "commercial"
    return "financial"


def _ms(value: Any) -> int:
    try:
        return int(datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp() * 1000)
    except Exception:
        return 0


def bar_from_stream(msg: Dict[str, Any], tf: str) -> Dict[str, Any]:
    return {
        "symbol": str(msg.get("S") or ""), "tf": tf, "t": _ms(msg.get("t")),
        "o": float(msg.get("o") or 0), "h": float(msg.get("h") or 0),
        "l": float(msg.get("l") or 0), "c": float(msg.get("c") or 0),
        "v": float(msg.get("v") or 0), "source": "alpaca_ws",
    }


def news_from_stream(msg: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    title = str(msg.get("headline") or "").strip()
    if not title:
        return None
    symbols = [str(s).strip().upper() for s in (msg.get("symbols") or []) if str(s).strip()]
    content = str(msg.get("content") or msg.get("summary") or title)
    return {
        "id": str(msg.get("id") or msg.get("url") or title),
        "ticker": symbols[0] if symbols else MARKET_TICKER,
        "symbols": symbols,
        "title": title,
        "content": content[:4000],
        "url": str(msg.get("url") or ""),
        "source": str(msg.get("source") or "alpaca"),
        "timestamp": _ms(msg.get("created_at")),
        "confidence": 0.9,
        "topic": topic_for(title, content, bool(symbols)),
    }


def _messages(raw: str) -> List[Dict[str, Any]]:
    try:
        data = json.loads(raw)
    except Exception:
        return []
    if isinstance(data, dict):
        return [data]
    return [item for item in data if isinstance(item, dict)]


class AlpacaStream:
    """Bars and news sockets with reconnect. The handlers do the work."""

    def __init__(self, cfg: Dict[str, Any], on_error: Optional[Callable[[str], None]] = None) -> None:
        self.cfg = cfg
        self.on_error = on_error

    async def bars(self, symbols: List[str], handler: Callable[[Dict[str, Any]], Awaitable[None]]) -> None:
        feed = str((self.cfg.get("alpaca") or {}).get("feed") or "iex")
        await self._run(f"{STREAM_ROOT}/v2/{feed}",
                        {"action": "subscribe", "bars": list(symbols)}, "b", handler)

    async def news(self, handler: Callable[[Dict[str, Any]], Awaitable[None]]) -> None:
        await self._run(NEWS_URL, {"action": "subscribe", "news": ["*"]}, "n", handler)

    def _auth(self) -> Dict[str, str]:
        keys = cfg_keys(self.cfg)
        if not keys["alpaca_key_id"] or not keys["alpaca_secret"]:
            raise RuntimeError("Alpaca keys are not configured (set them in the environment or Connections)")
        return {"action": "auth", "key": keys["alpaca_key_id"], "secret": keys["alpaca_secret"]}

    async def _run(self, url: str, subscribe: Dict[str, Any], kind: str,
                   handler: Callable[[Dict[str, Any]], Awaitable[None]]) -> None:
        delay = 1
        while True:
            try:
                async with websockets.connect(url, ping_interval=20, close_timeout=5) as ws:
                    await self._expect(ws, "connected")
                    await ws.send(json.dumps(self._auth()))
                    await self._expect(ws, "authenticated")
                    await ws.send(json.dumps(subscribe))
                    delay = 1
                    async for raw in ws:
                        for msg in _messages(raw if isinstance(raw, str) else raw.decode()):
                            if msg.get("T") == kind:
                                await handler(msg)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if self.on_error:
                    self.on_error(f"stream {url.rsplit('/', 1)[-1]}: {exc}")
                await asyncio.sleep(delay)
                delay = min(30, delay * 2)

    @staticmethod
    async def _expect(ws: Any, phrase: str) -> None:
        raw = await asyncio.wait_for(ws.recv(), timeout=15)
        text = raw if isinstance(raw, str) else raw.decode()
        if not any(msg.get("T") == "success" and phrase in str(msg.get("msg", ""))
                   for msg in _messages(text)):
            raise RuntimeError(f"Alpaca stream did not say '{phrase}'")
