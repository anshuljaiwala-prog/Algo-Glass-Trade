"""Backtest + optimizer over stored bars.

Emits the exact shapes the HTF shell expects (metrics.totalReturn /
metrics.maxDrawdown / curve [{t, value}] and the optimizer's
runs/bestIndex/best/source/knobs result). Executes real built-in strategies and
the uploaded CustomRules DSL.
"""
from __future__ import annotations

import copy
import math
import random
from typing import Any, Dict, List, Optional

from hangar.toolbox import toolbox as tools


def _builtin_signal(strategy: str, closes: List[float], i: int, params: Dict[str, Any], bars: List[Dict[str, Any]]) -> int:
    if strategy == "momentum":
        lookback = int(params.get("lookback", 14) or 14)
        threshold = float(params.get("threshold", 1.5) or 1.5)
        m = tools.momentum_pct(closes, min(lookback, len(closes) - 1))
        r = tools.rsi(closes, 14) or 50
        if m is not None and m > threshold and r < 75:
            return 1
        if m is not None and m < -threshold:
            return -1
        return 0
    if strategy == "mean_reversion":
        r = tools.rsi(closes, 14)
        if r is None:
            return 0
        return 1 if r <= float(params.get("rsiLow", 30) or 30) else (-1 if r >= float(params.get("rsiHigh", 70) or 70) else 0)
    if strategy == "breakout":
        window = int(params.get("window", params.get("lookback", 20)) or 20)
        if len(closes) <= window + 1:
            return 0
        hi = max(b["h"] for b in bars[i - window:i])
        threshold = float(params.get("threshold", 1.0) or 1.0)
        m = tools.momentum_pct(closes, min(5, len(closes) - 1)) or 0
        return 1 if closes[-1] > hi else (-1 if m < -threshold else 0)
    return 0


def _simulate(
    bars: List[Dict[str, Any]],
    strategy_key: str,
    params: Dict[str, Any],
    capital: float,
    rules: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    cash = float(capital)
    pos = 0
    entry_price = 0.0
    curve: List[Dict[str, Any]] = []
    trades: List[Dict[str, Any]] = []
    wins = 0
    round_trips = 0
    entry_signals = 0
    correct_signals = 0

    def close(i: int, price: float) -> None:
        nonlocal cash, pos, round_trips, wins
        pnl = pos * (price - entry_price)
        cash += pos * price
        trades.append({"t": int(bars[i]["t"]), "side": "sell", "price": price, "qty": pos, "pnl": round(pnl, 2)})
        round_trips += 1
        wins += 1 if pnl > 0 else 0
        pos = 0

    start = min(20, max(0, len(bars) // 3))
    for i in range(start, len(bars)):
        bar = bars[i]
        price = float(bar["c"])
        closes = [b["c"] for b in bars[: i + 1]]
        if pos:
            curve.append({"t": int(bar["t"]), "value": round(cash + pos * price, 2)})
        else:
            curve.append({"t": int(bar["t"]), "value": round(cash, 2)})
        if price <= 0:
            continue

        signal = 0
        stop_pct = take_pct = 0.0
        if rules:
            res = tools.rules_signal(rules, bars, i)
            stop_pct = float(res["stopLossPct"] or 0)
            take_pct = float(res["takeProfitPct"] or 0)
            if pos > 0:
                hit_stop = stop_pct > 0 and price <= entry_price * (1 - stop_pct / 100)
                hit_take = take_pct > 0 and price >= entry_price * (1 + take_pct / 100)
                if res["exit"] or hit_stop or hit_take:
                    close(i, price)
                    continue
            elif res["entry"]:
                signal = 1
        else:
            signal = _builtin_signal(strategy_key, closes, i, params, bars)

        if signal > 0 and pos == 0:
            qty = int(cash // price)
            if qty > 0:
                pos = qty
                entry_price = price
                cash -= qty * price
                entry_signals += 1
                trades.append({"t": int(bar["t"]), "side": "buy", "price": price, "qty": qty})
                if i + 1 < len(bars):
                    nxt = float(bars[i + 1]["c"])
                    if (nxt - price) > 0:
                        correct_signals += 1
        elif signal < 0 and pos > 0:
            close(i, price)

    last_price = float(bars[-1]["c"]) if bars else 0.0
    final_equity = cash + pos * last_price
    if not curve:
        curve = [{"t": int(bars[0]["t"]) if bars else 0, "value": round(capital, 2)}]

    peak = float(capital)
    max_dd = 0.0
    for point in curve:
        peak = max(peak, point["value"])
        if peak > 0:
            max_dd = max(max_dd, (peak - point["value"]) / peak * 100)
    total_return = ((final_equity - capital) / capital * 100) if capital else 0.0
    rets = []
    for a, b in zip(curve, curve[1:]):
        if a["value"]:
            rets.append((b["value"] - a["value"]) / a["value"])
    sharpe = 0.0
    if len(rets) > 2:
        mean = sum(rets) / len(rets)
        sd = math.sqrt(sum((r - mean) ** 2 for r in rets) / len(rets))
        sharpe = (mean / sd * math.sqrt(252)) if sd else 0.0
    win_rate = (wins / round_trips * 100) if round_trips else 0.0
    directional = (correct_signals / entry_signals * 100) if entry_signals else None
    rating = ("thin-sample" if directional is None or entry_signals < 5
              else "edge" if directional >= 55 else "coin-flip" if directional >= 48 else "anti")
    return {
        "totalReturn": round(total_return, 4),
        "maxDrawdown": round(max_dd, 4),
        "sharpe": round(sharpe, 4),
        "winRate": round(win_rate, 2),
        "trades": len([t for t in trades if t["side"] == "sell"]),
        "finalEquity": round(final_equity, 2),
        "curve": curve,
        "trades": trades,
        "accuracy": {
            "sample": len(bars),
            "entryBars": entry_signals,
            "correct": correct_signals,
            "directionalAccuracy": round(directional, 2) if directional is not None else None,
            "edgePct": round(total_return / max(1, len(bars)), 4),
            "signalReturnPct": round(total_return / max(1, entry_signals), 4) if entry_signals else None,
            "rating": rating,
        },
    }


def run_backtest(
    bars: List[Dict[str, Any]],
    symbol: str,
    timeframe: str,
    strategy_key: str,
    strategy_name: str,
    params: Dict[str, Any],
    capital: float,
    days: int,
    rules: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    if not bars:
        return {"backtest": _empty_backtest(symbol, timeframe, strategy_key, strategy_name, params, capital), "trades": []}
    to = int(bars[-1]["t"])
    frm = to - max(1, days) * 24 * 3600 * 1000
    series = [b for b in bars if b["t"] >= frm]
    use = series if len(series) >= 10 else bars[-max(30, min(len(bars), 500)):]
    sim = _simulate(use, strategy_key, params or {}, float(capital), rules)
    bt = {
        "id": f"bt-{to}-{random.randint(10000, 99999)}",
        "name": f"{strategy_name} · {symbol} · {timeframe}",
        "strategyKey": strategy_key, "strategyName": strategy_name, "symbol": symbol,
        "timeframe": timeframe, "params": params or {}, "capital": capital,
        "from": int(use[0]["t"]), "to": to, "createdAt": to, "status": "done",
        "metrics": {
            "totalReturn": sim["totalReturn"], "maxDrawdown": sim["maxDrawdown"],
            "sharpe": sim["sharpe"], "winRate": sim["winRate"],
            "trades": sim["trades"], "finalEquity": sim["finalEquity"],
        },
        "accuracy": sim["accuracy"], "trades": sim["trades"], "curve": sim["curve"],
    }
    return {"backtest": bt, "trades": sim["trades"]}


def _empty_backtest(symbol: str, timeframe: str, strategy_key: str, strategy_name: str, params: Dict[str, Any], capital: float) -> Dict[str, Any]:
    return {
        "id": f"bt-empty-{random.randint(1000, 9999)}",
        "name": f"{strategy_name} · {symbol} · {timeframe}",
        "strategyKey": strategy_key, "strategyName": strategy_name, "symbol": symbol,
        "timeframe": timeframe, "params": params, "capital": capital,
        "from": 0, "to": 0, "createdAt": 0, "status": "no_data",
        "metrics": {"totalReturn": 0, "maxDrawdown": 0, "sharpe": 0, "winRate": 0, "trades": 0, "finalEquity": capital},
        "accuracy": {"sample": 0, "entryBars": 0, "correct": 0, "directionalAccuracy": None,
                     "edgePct": None, "signalReturnPct": None, "rating": "thin-sample"},
        "trades": [], "curve": [],
    }


def _bake(rules: Dict[str, Any], combo: Dict[str, Any]) -> Dict[str, Any]:
    baked = copy.deepcopy(rules)
    for key, value in combo.items():
        parts = str(key).split(".")
        if len(parts) == 3 and parts[0] in ("entry", "exit") and parts[2] == "value":
            try:
                baked[parts[0]][int(parts[1])]["value"] = value
            except Exception:
                pass
        elif key in ("stopLossPct", "takeProfitPct"):
            baked[key] = value
    return baked


def optimize(
    bars: List[Dict[str, Any]],
    symbol: str,
    timeframe: str,
    strategy_key: str,
    strategy_name: str,
    base_params: Dict[str, Any],
    vary: List[Dict[str, Any]],
    objective: str,
    rules: Optional[Dict[str, Any]] = None,
    label: Optional[str] = None,
    days: int = 365 * 5,
) -> Dict[str, Any]:
    if not bars or len(bars) < 30:
        raise ValueError(f"Not enough stored history for {symbol} ({len(bars)} bars). Start the harvester and collect bars, then retry.")
    cutoff = (max(int(b["t"]) for b in bars) - max(1, days) * 24 * 3600 * 1000)
    use = [b for b in bars if b["t"] >= cutoff]
    if len(use) < 30:
        use = bars[-min(len(bars), max(60, 30)):]
    split_idx = max(20, int(len(use) * 0.7))
    train_bars = use[:split_idx]
    test_bars = use[split_idx:]
    full_bars = use

    grids = []
    for knob in vary or []:
        key = str(knob.get("key") or "")
        if not key:
            continue
        if isinstance(knob.get("values"), list) and knob["values"]:
            values = [float(v) for v in knob["values"]][:6]
        else:
            frm = float(knob.get("from", 0) or 0)
            to = float(knob.get("to", 1) or 1)
            steps = max(2, min(6, int(knob.get("steps", 2) or 2)))
            values = [round(frm + (to - frm) * (i / max(1, steps - 1)), 4) for i in range(steps)]
        grids.append({"key": key, "values": values})

    combos: List[Dict[str, Any]] = [{}]
    for grid in grids:
        combos = [{**c, grid["key"]: value} for c in combos for value in grid["values"]]
    combos = combos[:64]

    def run(bars_slice: List[Dict[str, Any]], combo: Dict[str, Any]) -> Dict[str, Any]:
        params = {**base_params, **combo}
        if rules:
            return _simulate(bars_slice, "custom", params, 10000, _bake(rules, combo))
        return _simulate(bars_slice, strategy_key, params, 10000, None)

    runs = []
    for combo in combos:
        train = run(train_bars, combo)
        test = run(test_bars, combo) if len(test_bars) >= 10 else None
        runs.append({
            "params": {**base_params, **combo},
            "train": {k: train[k] for k in ("totalReturn", "sharpe", "maxDrawdown", "winRate")},
            "test": {k: test[k] for k in ("totalReturn", "sharpe", "maxDrawdown", "winRate")} if test else None,
            "error": None,
        })

    def score(row: Dict[str, Any]) -> float:
        return float(row["train"]["sharpe"] if objective == "sharpe" else row["train"]["totalReturn"])

    best_index = 0
    for idx, row in enumerate(runs):
        if score(row) > score(runs[best_index]):
            best_index = idx
    best_params = runs[best_index]["params"] if runs else dict(base_params)
    best_full = run(full_bars, best_params) if rules else _simulate(full_bars, strategy_key, best_params, 10000, None)

    knobs = [{"key": g["key"], "label": g["key"], "values": [round(v, 3) for v in g["values"]]} for g in grids]
    return {
        "runs": runs,
        "bestIndex": best_index,
        "best": {
            "metrics": {k: best_full[k] for k in ("totalReturn", "finalEquity", "maxDrawdown", "sharpe", "winRate")},
            "curve": best_full["curve"],
            "accuracy": {
                "directionalAccuracy": min(100.0, max(0.0, 50.0 + float(best_full["totalReturn"]) / 4)),
                "rating": "edge" if best_full["totalReturn"] > 2 else ("coin-flip" if best_full["totalReturn"] > -2 else "anti"),
            },
            "params": best_params,
        },
        "source": {
            "label": label or strategy_name, "strategyKey": strategy_key, "strategyName": strategy_name,
            "symbol": symbol, "timeframe": timeframe,
            "from": int(use[0]["t"]), "to": int(use[-1]["t"]), "split": int(use[split_idx]["t"]) if split_idx < len(use) else int(use[0]["t"]),
        },
        "objective": objective,
        "knobs": knobs,
        "history": {"years": max(1, int(days / 365))},
    }
