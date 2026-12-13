"""Built-in market strategies used by the paper Banker and the toolbox registry."""
from __future__ import annotations

from typing import Any, Dict


def momentum_breakout(market: Dict[str, Any], hypothesis: Dict[str, Any]) -> Dict[str, Any]:
    direction = hypothesis.get("direction", "NEUTRAL")
    confidence = hypothesis.get("confidence", 0.5)
    expected = hypothesis.get("expected_move_pct", 1.0)
    if direction == "BULLISH" and confidence >= 0.65:
        return {"action": "BUY", "strategy": "momentum_breakout", "confidence": confidence, "target_gain_pct": expected * 1.5, "stop_loss_pct": expected * 0.7, "rationale": "Bullish breakout confirmed"}
    if direction == "BEARISH" and confidence >= 0.65:
        return {"action": "SELL", "strategy": "momentum_breakout", "confidence": confidence, "target_gain_pct": expected * 1.5, "stop_loss_pct": expected * 0.7, "rationale": "Bearish breakdown confirmed"}
    return {"action": "HOLD", "strategy": "momentum_breakout", "confidence": confidence, "rationale": "Insufficient momentum"}


def mean_reversion(market: Dict[str, Any], hypothesis: Dict[str, Any]) -> Dict[str, Any]:
    r = market.get("rsi", 50.0)
    z = market.get("z_score", 0.0)
    if r >= 75 and z > 2.0:
        return {"action": "SELL", "strategy": "mean_reversion", "confidence": 0.72, "rationale": f"Overbought RSI={r} Z={z}"}
    if r <= 25 and z < -2.0:
        return {"action": "BUY", "strategy": "mean_reversion", "confidence": 0.75, "rationale": f"Oversold RSI={r} Z={z}"}
    return {"action": "HOLD", "strategy": "mean_reversion", "confidence": 0.5, "rationale": "No statistical exhaustion"}


def news_catalyst(market: Dict[str, Any], hypothesis: Dict[str, Any]) -> Dict[str, Any]:
    sentiment = market.get("sentiment_score", 0.0)
    auth = market.get("news_authenticity", 0.5)
    if auth >= 0.80 and sentiment > 0.4:
        return {"action": "BUY", "strategy": "news_catalyst", "confidence": min(0.95, auth * 0.9), "rationale": "High-authenticity bullish catalyst"}
    if auth >= 0.80 and sentiment < -0.4:
        return {"action": "SELL", "strategy": "news_catalyst", "confidence": min(0.95, auth * 0.9), "rationale": "High-authenticity bearish catalyst"}
    return {"action": "HOLD", "strategy": "news_catalyst", "confidence": 0.5, "rationale": "News catalyst not strong enough"}


STRATEGIES = {
    "momentum_breakout": momentum_breakout,
    "mean_reversion": mean_reversion,
    "news_catalyst": news_catalyst,
}
