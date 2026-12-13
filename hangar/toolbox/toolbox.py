"""Toolbox registry: aggregates quant tools + strategies and executes the
CustomRules DSL against stored bars.

Callers use `from hangar.toolbox import toolbox as tools`, which exposes the
indicator helpers, strategy registry, DSL evaluator and the tool catalogue.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

from hangar.toolbox.tools.quant_tools import (
    detect_anomaly,
    ema,
    ema_series,
    macd,
    momentum_pct,
    predict_next_move,
    rsi,
    sma,
    volatility_pct,
    volume_z,
)
from hangar.toolbox.tools import uploaded as uploaded_tools
from hangar.toolbox.strategies.market_strategies import (
    STRATEGIES,
    mean_reversion,
    momentum_breakout,
    news_catalyst,
)


# --- Custom rules DSL --------------------------------------------------------
def _metric_value(metric: str, n: int, n2: Optional[int], window: List[Dict[str, Any]]) -> Optional[float]:
    closes = [b["c"] for b in window]
    if metric == "rsi":
        return rsi(closes, n)
    if metric == "ema":
        e = ema(closes, n)
        if e is None or not closes:
            return None
        gap = ((closes[-1] - e) / e) * 100.0
        if n2:
            slow = ema(closes, n2)
            if slow is None:
                return None
            gap = ((e - slow) / slow) * 100.0
        return gap
    if metric == "zscore":
        mean = sma(closes, n)
        if mean is None:
            return None
        chunk = closes[-n:]
        sd = math.sqrt(sum((c - mean) ** 2 for c in chunk) / len(chunk))
        return 0.0 if sd == 0 else (closes[-1] - mean) / sd
    if metric == "donchianHigh":
        high = max(b["h"] for b in window[-n:]) if len(window) >= n else None
        return None if not high else ((closes[-1] - high) / high) * 100.0
    if metric == "donchianLow":
        low = min(b["l"] for b in window[-n:]) if len(window) >= n else None
        return None if not low else ((closes[-1] - low) / low) * 100.0
    if metric == "momentum":
        return momentum_pct(closes, n)
    return None


def _rule_true(rule: Dict[str, Any], window: List[Dict[str, Any]]) -> bool:
    value = _metric_value(
        str(rule.get("metric", "rsi")),
        int(rule.get("n", 14) or 14),
        rule.get("n2"),
        window,
    )
    if value is None:
        return False
    target = float(rule.get("value", 0))
    return value > target if rule.get("op", ">") == ">" else value < target


def rules_signal(rules: Dict[str, Any], bars: List[Dict[str, Any]], i: int) -> Dict[str, Any]:
    """Evaluate the uploaded CustomRules DSL at bar index i."""
    window = bars[: i + 1]
    entry = rules.get("entry") or []
    exit_rules = rules.get("exit") or []
    entry_logic = rules.get("entryLogic", "all")
    exit_logic = rules.get("exitLogic", "all")

    def combine(items: List[Dict[str, Any]], logic: str) -> bool:
        if not items:
            return False
        results = [_rule_true(r, window) for r in items]
        return all(results) if logic == "all" else any(results)

    return {
        "entry": combine(entry, entry_logic),
        "exit": combine(exit_rules, exit_logic),
        "stopLossPct": float(rules.get("stopLossPct", 0) or 0),
        "takeProfitPct": float(rules.get("takeProfitPct", 0) or 0),
    }


# --- Built-in tools --------------------------------------------------------
# Each entry carries a `run` adapter so the catalogue is the dispatch table.
# Adapters accept the shared invoke context (closes/bars/params).
BUILTINS: List[Dict[str, Any]] = [
    {"key": "rsi", "name": "RSI", "kind": "indicator", "description": "14-period Relative Strength Index",
     "run": lambda ctx: rsi(ctx["closes"], int(ctx["params"].get("period") or 14))},
    {"key": "macd", "name": "MACD", "kind": "indicator", "description": "Trend confirmation via MACD histogram",
     "run": lambda ctx: macd(ctx["closes"])},
    {"key": "momentum", "name": "Momentum", "kind": "indicator", "description": "N-bar momentum in percent",
     "run": lambda ctx: momentum_pct(ctx["closes"], int(ctx["params"].get("window") or 5))},
    {"key": "anomaly", "name": "Anomaly Detector", "kind": "detector", "description": "Z-score / volume / volatility anomalies",
     "run": lambda ctx: detect_anomaly(ctx["bars"])},
    {"key": "predict", "name": "Move Predictor", "kind": "predictor", "description": "Forward move probability",
     "run": lambda ctx: predict_next_move(ctx["bars"], float(ctx["params"].get("sentiment") or 0), float(ctx["params"].get("ownershipBias") or 0))},
]


def _builtin(key: str) -> Optional[Dict[str, Any]]:
    return next((t for t in BUILTINS if t["key"] == key), None)


def invoke_builtin(key: str, context: Dict[str, Any]) -> Any:
    """Run the built-in tool named `key` against `context`."""
    tool = _builtin(key)
    if tool is None:
        raise uploaded_tools.ToolError(f"unknown tool {key}")
    return tool["run"](context)


def default_toolbox() -> List[Dict[str, Any]]:
    """Built-in tools plus every uploaded module the toolbox can invoke."""
    return [
        *[
            {
                "key": t["key"], "name": t["name"], "kind": t["kind"],
                "description": t["description"], "source": "builtin", "invocable": True,
            }
            for t in BUILTINS
        ],
        *uploaded_tools.catalog(),
    ]
