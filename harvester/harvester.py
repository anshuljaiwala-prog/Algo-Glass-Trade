"""Harvester: Alpaca WebSocket streams plus REST backfill, Screener, Librarian.

Bars and news arrive on open sockets, not on a poll loop. One REST backfill
runs at start so history exists before the first streamed bar. SEC company
data stays REST because SEC has no stream.
"""
from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Optional

from knowledgebase import db
from environment import state
from harvester.apis import AlpacaConnector, AlpacaStream, FinnhubConnector, SecConnector
from harvester.apis.alpaca_stream import bar_from_stream, news_from_stream, plan_symbols, topic_for
from knowledgebase.librarian import Librarian
from harvester.screener import Screener

DEFAULT_SYMBOLS = ["AAPL", "MSFT", "NVDA"]


class Harvester:
    def __init__(self, librarian: Librarian, bus, on_bar=None, on_pin=None) -> None:
        self.librarian = librarian
        self.bus = bus
        self.on_bar = on_bar
        self.on_pin = on_pin
        self.screener = Screener()
        self.alpaca = AlpacaConnector()
        self.finnhub = FinnhubConnector()
        self.sec = SecConnector()
        self.is_running = False
        self._tasks: List[asyncio.Task] = []
        self.last_poll_at: Optional[int] = None
        self.errors: List[str] = []

    def connectors(self) -> List[Dict[str, str]]:
        return [
            {"name": self.alpaca.name, "type": "market_data", "transport": "WebSocket"},
            {"name": "alpaca_news", "type": "news", "transport": "WebSocket"},
            {"name": self.sec.name, "type": "company", "transport": "REST"},
        ]

    def _record_error(self, message: str) -> None:
        if message not in self.errors:
            self.errors.append(message)

    async def harvest_symbol(self, cfg: Dict[str, Any], symbol: str) -> None:
        """One-time REST backfill of bars, plus SEC company metadata."""
        try:
            bars = await self.alpaca.fetch_bars(cfg, symbol)
            if bars:
                db.save_bars(bars)
                if self.on_bar:
                    await self.on_bar(symbol, bars[-1])
        except Exception as exc:
            self._record_error(f"bars {symbol}: {exc}")

        try:
            company = await self.sec.fetch_company(cfg, symbol)
            if company:
                screened = self.screener.screen_company_payload(company)
                if screened:
                    await self.librarian.update_company(
                        ticker=screened["ticker"], name=screened["name"], sector=screened["sector"],
                        ownership=screened["ownership"], affiliation=screened["affiliation"],
                        authenticity_score=screened["authenticity_score"],
                        profile=company.get("profile"),
                    )
        except Exception as exc:
            self._record_error(f"company {symbol}: {exc}")

    async def ingest_news(self, cfg: Dict[str, Any], items: List[Dict[str, Any]]) -> int:
        """Screen and store news items. Each pin keeps the item's real topic."""
        self.screener.configure(cfg.get("screener") or {})
        pinned = 0
        for item in items:
            screened = self.screener.screen_news_payload(item)
            if not screened:
                continue
            if not self.screener.screen_event({
                "id": item["id"], "ticker": screened["ticker"],
                "title": screened["title"], "confidence": screened["confidence"],
            }):
                continue
            topic = str(item.get("topic") or topic_for(
                screened["title"], screened.get("content") or "",
                bool(item.get("symbols") or screened.get("ticker")),
            ))
            pin_id = await self.librarian.pin_news(
                ticker=screened["ticker"], title=screened["title"], content=screened["content"],
                url=screened["url"], source=screened["source"],
                authenticity_score=screened["authenticity_score"],
                sentiment_score=screened["sentiment_score"],
                impact_level=screened["impact_level"], confidence=screened["confidence"],
                topic=topic,
            )
            if pin_id:
                pinned += 1
                if self.on_pin:
                    await self.on_pin(screened["ticker"])
        return pinned

    async def harvest_news(self, cfg: Dict[str, Any], symbols: List[str]) -> None:
        """REST news pull for a manual refresh; the live path is the news socket."""
        try:
            items = await self.finnhub.fetch_news(cfg, symbols)
            self.last_poll_at = state.now_ms()
            for item in items:
                item["symbols"] = [item["ticker"]]
                item["topic"] = topic_for(item.get("title", ""), item.get("content", ""), True)
            await self.ingest_news(cfg, items)
        except Exception as exc:
            self._record_error(f"news: {exc}")

    async def _stream_bar(self, msg: Dict[str, Any]) -> None:
        cfg = state.load().get("harvester") or {}
        bar = bar_from_stream(msg, str(cfg.get("timeframe") or "1m"))
        if not bar["symbol"] or not bar["t"]:
            return
        db.save_bars([bar])
        self.last_poll_at = state.now_ms()
        if self.on_bar:
            await self.on_bar(bar["symbol"], bar)

    async def _stream_news(self, msg: Dict[str, Any]) -> None:
        item = news_from_stream(msg)
        if not item:
            return
        self.last_poll_at = state.now_ms()
        await self.ingest_news(state.load().get("harvester") or {}, [item])

    async def harvest_ticker(self, symbol: str) -> None:
        cfg = state.load().get("harvester") or {}
        await self.harvest_symbol(cfg, symbol)

    async def tick(self, symbols: Optional[List[str]] = None) -> List[str]:
        cfg = state.load().get("harvester") or {}
        self.screener.configure(cfg.get("screener") or {})
        tracked = symbols or cfg.get("symbols") or DEFAULT_SYMBOLS
        for symbol in tracked:
            await self.harvest_symbol(cfg, symbol)
        await self.harvest_news(cfg, tracked)
        return tracked

    async def start(self, symbols: Optional[List[str]] = None) -> None:
        if self.is_running:
            return
        self.is_running = True
        self.errors = []
        cfg = state.load().get("harvester") or {}
        tracked = symbols or cfg.get("symbols") or DEFAULT_SYMBOLS
        for symbol in tracked:
            await self.harvest_symbol(cfg, symbol)
        # The socket carries only what the plan allows; the rest keep their
        # REST backfill but get no live bar.
        feed = str((cfg.get("alpaca") or {}).get("feed") or "iex")
        streamed, limit_error = plan_symbols(tracked, feed)
        if limit_error:
            self._record_error(limit_error)
        stream = AlpacaStream(cfg, on_error=self._record_error)
        self._tasks = [
            asyncio.create_task(stream.bars(streamed, self._stream_bar)),
            asyncio.create_task(stream.news(self._stream_news)),
        ]
        await self.bus.publish("harvester:started", {"symbols": tracked})

    async def stop(self) -> None:
        self.is_running = False
        for task in self._tasks:
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks = []
        await self.bus.publish("harvester:stopped", {})
