"""Environment: the connective platform for EventBus, plugins, Librarian,
Harvester and the Bot Hangar (ported from environment/environment.py)."""
from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

from environment import state
from environment.event_bus import EventBus
from environment.plugin_manager import PluginManager
from hangar.hangar import Hangar
from hangar.toolbox import toolbox as tools
from harvester.harvester import Harvester
from knowledgebase.librarian import Librarian

DEFAULT_PLUGINS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "plugins")


class Environment:
    def __init__(self, plugins_dir: Optional[str] = None, load_plugins: bool = True) -> None:
        self.bus = EventBus()
        self.plugin_manager = PluginManager(plugins_dir or DEFAULT_PLUGINS_DIR, self)
        self.librarian = Librarian(self.bus)
        self.hangar = Hangar(self.librarian, self.bus)
        self.harvester = Harvester(self.librarian, self.bus, on_bar=self._on_bar, on_pin=self._on_pin)
        self.bus.subscribe("market:quote", self._on_market_quote)
        if load_plugins:
            self.plugin_manager.discover_and_load()
        self.is_active = False

    async def _on_market_quote(self, event: Dict[str, Any]) -> None:
        ticker = (event.get("data") or {}).get("ticker")
        if ticker:
            try:
                self.hangar.cycle(str(ticker))
            except Exception as exc:
                print(f"[Environment] Error executing bot cycle for {ticker}: {exc}")

    async def _on_bar(self, symbol: str, bar: Dict[str, Any]) -> None:
        await self.bus.publish("market:quote", {
            "ticker": symbol, "price": bar.get("c"), "volume": bar.get("v", 0),
            "timestamp": bar.get("t"), "authenticity_score": 0.95,
        })

    async def _on_pin(self, ticker: str) -> None:
        await self.bus.publish("news:refreshed", {"ticker": ticker})

    async def start(self, tickers: Optional[List[str]] = None) -> None:
        if self.is_active:
            return
        self.is_active = True
        await self.harvester.start(tickers)
        for symbol in tickers or (state.load()["harvester"].get("symbols") or []):
            self.hangar.cycle(symbol)

    async def stop(self) -> None:
        self.is_active = False
        await self.harvester.stop()

    def connected(self) -> Dict[str, Any]:
        return {
            "stream": self.harvester.is_running,
            "lastPollAt": self.harvester.last_poll_at,
            "errors": list(self.harvester.errors[-8:]),
        }

    def dashboard(self) -> Dict[str, Any]:
        app_state = state.load()
        return {
            "companies": self.librarian.get_all_companies(),
            "recent_pins": self.librarian.get_all_pins(limit=20),
            "hangar": {
                "agents": {
                    "QUANT": {"weight": 1.0},
                    "TRACKER": {"weight": 1.0},
                    "HYPOTHESIST": {"weight": 1.0},
                    "BANKER": {"capital": app_state.get("banker", {}).get("capital")},
                    "CRITIC": {"critiques_count": len(app_state.get("critiques", []))},
                },
                "toolbox": {
                    "tools": [t["key"] for t in tools.default_toolbox()],
                    "strategies": list(tools.STRATEGIES.keys()),
                },
            },
            "plugins": self.plugin_manager.list_plugins(),
            "recent_events": self.bus.get_recent_events(limit=25),
        }

    def snapshot(self, focus: Optional[str] = None) -> Dict[str, Any]:
        return self.hangar.snapshot(focus, self.connected(), self.harvester.screener.stats())


environment = Environment()
