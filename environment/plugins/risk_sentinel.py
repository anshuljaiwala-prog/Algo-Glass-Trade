"""Example Environment plugin: demonstrates how plugins attach to the
Environment to extend platform capabilities."""
from __future__ import annotations

from environment import state
from environment.plugin_manager import PluginBase


class RiskAlertPlugin(PluginBase):
    name = "risk_sentinel"
    version = "1.1.0"
    description = "Monitors paper Banker capital drawdown and broadcasts system alerts."

    def on_load(self):
        print(f"[{self.name}] Sentinel plugin activated. Subscribed to market events.")
        self.env.bus.subscribe("market:quote", self.check_drawdown)

    async def check_drawdown(self, event):
        banker = state.load().get("banker") or {}
        capital = float(banker.get("capital", 100000.0))
        if capital < 70000.0:
            print(f"[{self.name}] [ALERT] High paper drawdown! Capital: ${capital:.2f}")
