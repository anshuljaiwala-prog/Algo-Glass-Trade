"""Harvester: connector-driven ingestion through the Screener into the Librarian."""
from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Optional

from knowledgebase import db
from environment import state
from harvester.apis import AlpacaConnector, FinnhubConnector, SecConnector
from knowledgebase.librarian import Librarian
from harvester.screener import Screener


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
        self._task: Optional[asyncio.Task] = None
        self.last_poll_at: Optional[int] = None
        self.errors: List[str] = []

    def connectors(self) -> List[Dict[str, str]]:
        return [
            {"name": self.alpaca.name, "type": "market_data", "transport": "REST poll"},
            {"name": self.finnhub.name, "type": "news", "transport": "REST poll"},
            {"name": self.sec.name, "type": "company", "transport": "REST"},
        ]

    async def harvest_symbol(self, cfg: Dict[str, Any], symbol: str) -> None:
        try:
            bars = await self.alpaca.fetch_bars(cfg, symbol)
            if bars:
                db.save_bars(bars)
                if self.on_bar:
                    await self.on_bar(symbol, bars[-1])
        except Exception as exc:
            msg = f"bars {symbol}: {exc}"
            if msg not in self.errors:
                self.errors.append(msg)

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
            msg = f"company {symbol}: {exc}"
            if msg not in self.errors:
                self.errors.append(msg)

    async def harvest_news(self, cfg: Dict[str, Any], symbols: List[str]) -> None:
        try:
            items = await self.finnhub.fetch_news(cfg, symbols)
            self.last_poll_at = state.now_ms()
            for item in items:
                screened = self.screener.screen_news_payload(item)
                if not screened:
                    continue
                if not self.screener.screen_event({
                    "id": item["id"], "ticker": screened["ticker"],
                    "title": screened["title"], "confidence": screened["confidence"],
                }):
                    continue
                pin_id = await self.librarian.pin_news(
                    ticker=screened["ticker"], title=screened["title"], content=screened["content"],
                    url=screened["url"], source=screened["source"],
                    authenticity_score=screened["authenticity_score"],
                    sentiment_score=screened["sentiment_score"],
                    impact_level=screened["impact_level"], confidence=screened["confidence"],
                )
                if pin_id and self.on_pin:
                    await self.on_pin(screened["ticker"])
        except Exception as exc:
            msg = f"news: {exc}"
            if msg not in self.errors:
                self.errors.append(msg)

    async def harvest_ticker(self, symbol: str) -> None:
        cfg = state.load().get("harvester") or {}
        await self.harvest_symbol(cfg, symbol)

    async def tick(self, symbols: Optional[List[str]] = None) -> List[str]:
        cfg = state.load().get("harvester") or {}
        self.screener.configure(cfg.get("screener") or {})
        tracked = symbols or cfg.get("symbols") or ["AAPL", "MSFT", "NVDA"]
        for symbol in tracked:
            await self.harvest_symbol(cfg, symbol)
        await self.harvest_news(cfg, tracked)
        return tracked

    async def start(self, symbols: Optional[List[str]] = None, interval_seconds: int = 15) -> None:
        if self.is_running:
            return
        self.is_running = True
        self.errors = []
        cfg = state.load().get("harvester") or {}
        tracked = symbols or cfg.get("symbols") or ["AAPL", "MSFT", "NVDA"]

        async def loop() -> None:
            while self.is_running:
                await self.tick(tracked)
                await asyncio.sleep(max(5, interval_seconds))

        self._task = asyncio.create_task(loop())
        await self.bus.publish("harvester:started", {"symbols": tracked})

    async def stop(self) -> None:
        self.is_running = False
        if self._task:
            self._task.cancel()
            self._task = None
        await self.bus.publish("harvester:stopped", {})
