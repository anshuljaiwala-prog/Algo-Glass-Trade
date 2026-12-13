"""Quant tools: indicators, anomaly detection and forward move prediction."""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional


def sma(values: List[float], n: int) -> Optional[float]:
    if n <= 0 or len(values) < n:
        return None
    chunk = values[-n:]
    return sum(chunk) / n


def ema_series(values: List[float], n: int) -> List[float]:
    if not values:
        return []
    alpha = 2 / (n + 1)
    out = [values[0]]
    for v in values[1:]:
        out.append(alpha * v + (1 - alpha) * out[-1])
    return out


def ema(values: List[float], n: int) -> Optional[float]:
    if not values:
        return None
    return ema_series(values, n)[-1]


def rsi(closes: List[float], period: int = 14) -> Optional[float]:
    if len(closes) < period + 1:
        return None
    gains = 0.0
    losses = 0.0
    for i in range(len(closes) - period, len(closes)):
        diff = closes[i] - closes[i - 1]
        if diff >= 0:
            gains += diff
        else:
            losses -= diff
    if losses == 0:
        return 100.0
    rs = gains / losses
    return 100.0 - 100.0 / (1.0 + rs)


def momentum_pct(closes: List[float], n: int = 5) -> Optional[float]:
    if len(closes) < n + 1:
        return None
    prev = closes[-1 - n]
    if prev == 0:
        return None
    return ((closes[-1] - prev) / prev) * 100.0


def macd(closes: List[float]) -> Dict[str, Any]:
    if len(closes) < 26:
        return {"macd": 0.0, "signal": 0.0, "hist": 0.0, "trend": "NEUTRAL"}
    line = [a - b for a, b in zip(ema_series(closes, 12), ema_series(closes, 26))]
    signal = ema_series(line, 9)
    hist = line[-1] - signal[-1]
    return {
        "macd": round(line[-1], 4),
        "signal": round(signal[-1], 4),
        "hist": round(hist, 4),
        "trend": "BULLISH" if hist > 0 else ("BEARISH" if hist < 0 else "NEUTRAL"),
    }


def volatility_pct(bars: List[Dict[str, Any]], n: int = 20) -> Optional[float]:
    closes = [b["c"] for b in bars[-(n + 1):]]
    if len(closes) < 3:
        return None
    rets = []
    for i in range(1, len(closes)):
        prev = closes[i - 1]
        if prev:
            rets.append(((closes[i] - prev) / prev) * 100.0)
    if not rets:
        return None
    mean = sum(rets) / len(rets)
    return math.sqrt(sum((r - mean) ** 2 for r in rets) / len(rets))


def volume_z(bars: List[Dict[str, Any]], n: int = 20) -> Optional[float]:
    vols = [float(b.get("v") or 0) for b in bars[-n:]]
    if len(vols) < 5:
        return None
    mean = sum(vols) / len(vols)
    sd = math.sqrt(sum((v - mean) ** 2 for v in vols) / len(vols))
    if sd == 0:
        return 0.0
    return (vols[-1] - mean) / sd


def detect_anomaly(bars: List[Dict[str, Any]]) -> Dict[str, Any]:
    if len(bars) < 10:
        return {"signal": "NORMAL_VARIATION", "score": 0.0, "details": "insufficient data"}
    closes = [b["c"] for b in bars]
    vols = [float(b.get("v") or 0) for b in bars]
    mom = momentum_pct(closes, min(5, len(closes) - 1)) or 0.0
    vol_now = vols[-1]
    vol_avg = sma(vols, min(10, len(vols))) or vol_now
    spike = (vol_now / vol_avg) if vol_avg > 0 else 1.0
    shock = abs(mom)
    if shock > 5 and spike < 0.7:
        return {"signal": "LIQUIDITY_VACUUM", "score": shock, "details": f"price move {mom:.2f}% on thin volume"}
    if mom <= -3 and spike >= 1.2:
        return {"signal": "CRASH_TRIGGER", "score": abs(mom) * spike, "details": f"drop {mom:.2f}% with volume spike {spike:.2f}x"}
    if mom >= 3 and spike >= 1.2:
        return {"signal": "BOOM_TRIGGER", "score": mom * spike, "details": f"rise {mom:.2f}% with volume spike {spike:.2f}x"}
    return {"signal": "NORMAL_VARIATION", "score": shock, "details": "no dislocation"}


def predict_next_move(bars: List[Dict[str, Any]], sentiment: float, ownership_bias: float) -> Dict[str, Any]:
    closes = [b["c"] for b in bars]
    mom = momentum_pct(closes, min(5, max(1, len(closes) - 1))) or 0.0
    r = rsi(closes, 14) or 50.0
    score = 0.0
    score += max(-1.0, min(1.0, mom / 5.0)) * 0.4
    score += max(-1.0, min(1.0, sentiment)) * 0.3
    score += max(-1.0, min(1.0, ownership_bias)) * 0.2
    score += 0.1 if r < 30 else (-0.1 if r > 70 else 0.0)
    p_up = max(0.05, min(0.95, 0.5 + score / 2.0))
    if p_up >= 0.55:
        return {"move": "upward pressure / accumulation bias", "probability": p_up, "rationale": f"mom {mom:.2f}%, sentiment {sentiment:.2f}, rsi {r:.1f}"}
    if p_up <= 0.45:
        return {"move": "downward pressure / distribution bias", "probability": 1 - p_up, "rationale": f"mom {mom:.2f}%, sentiment {sentiment:.2f}, rsi {r:.1f}"}
    return {"move": "range-bound / wait", "probability": 0.5, "rationale": f"mixed signals mom {mom:.2f}%, sentiment {sentiment:.2f}"}
