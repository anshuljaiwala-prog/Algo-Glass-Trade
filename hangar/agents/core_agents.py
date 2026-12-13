"""Core agents: Tracker, Quant, Hypothesiser, Critic, Banker.

Shapes match src/shared_htf/types.ts so the HTF UI shell renders them
unchanged. The Hypothesiser always forms its hypothesis from the latest
available bar BEFORE the next live tick arrives; the Critic resolves it when a
newer bar/tick appears and updates bias/scale calibration for future
hypotheses.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from environment import state
from hangar.toolbox import toolbox as tools
from hangar.util import clamp

WS_RE = re.compile(r"upgrade|downgrade|price target|target price|analyst|outperform|underperform|overweight|underweight|buy rating|sell rating|neutral rating|initiates|reiterates", re.I)
SOCIAL_RE = re.compile(r"social|twitter|reddit|x\.com|stocktwits|forum|viral|trending|meme", re.I)


def rnd(v: float, digits: int = 4) -> float:
    m = 10 ** digits
    return round(v * m) / m


def default_calibration() -> Dict[str, Any]:
    return {"samples": 0, "correct": 0, "directionAccuracy": None, "maePct": None,
            "biasPct": 0.0, "scale": 1.0, "brier": None, "history": []}


def default_symbol_state(symbol: str) -> Dict[str, Any]:
    return {"symbol": symbol, "tracker": None, "quant": None, "pendingHypothesis": None,
            "lastResolved": None, "recentHypotheses": [], "critic": default_calibration()}


def default_pipeline() -> Dict[str, Any]:
    return {"updatedAt": 0, "symbols": {}, "globalCritic": default_calibration()}


def decay_pins(pins: List[Dict[str, Any]], now_ms: int) -> List[Dict[str, Any]]:
    out = []
    for p in pins:
        ts = int(p.get("timestamp") or now_ms)
        age = max(0, now_ms - ts)
        half_life = 36 * 3600 * 1000 if p.get("impactLevel") == "CRITICAL" else 30 * 60 * 1000
        weight = 1.0 if age <= 0 else (0.5 ** (age / half_life) if half_life > 0 else 0.0)
        item = dict(p)
        item["ageMs"] = age
        item["weight"] = weight
        item["effectiveSentiment"] = float(p.get("sentiment", 0)) * weight
        out.append(item)
    return out


def aggregate_sentiment(pins: List[Dict[str, Any]]) -> float:
    active = [p for p in pins if float(p.get("weight", 1)) >= 0.01]
    total = sum(float(p.get("weight", 1)) for p in active)
    if not active or total == 0:
        return 0.0
    return sum(float(p.get("sentiment", 0)) * float(p.get("weight", 1)) for p in active) / total


def _institutional_pct(company: Optional[Dict[str, Any]]) -> float:
    ownership = (company or {}).get("ownership") or []
    if not isinstance(ownership, list):
        return 0.0
    total = 0.0
    for holder in ownership:
        kind = str(holder.get("holderType") or holder.get("type") or "")
        if "institution" in kind.lower():
            total += float(holder.get("percentage") or holder.get("pct") or 0)
    return total


def factory_facts(quant: Dict[str, Any], tracker: Dict[str, Any]) -> Dict[str, Any]:
    """Flatten the tracker bundle into facts the Dynamic Agent Factory scores."""
    facts = dict((tracker or {}).get("facts") or {})
    facts.update({
        "positionScore": float((quant or {}).get("positionScore") or 0),
        "stance": (quant or {}).get("stance"),
        "quantConfidence": float((quant or {}).get("confidence") or 0),
    })
    return facts


def rule_facts(quant: Dict[str, Any], tracker: Dict[str, Any], spawned_bias: float = 0.0, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Premises the inference engine's production rules fire on.

    Downward/upward pressure comes from QUANT (position score, momentum, RSI),
    news and affiliation flags come from TRACKER, and the spawned sub-agent
    consensus is published as `factory_bias`.
    """
    f = (tracker or {}).get("facts") or {}
    score = float((quant or {}).get("positionScore") or 0)
    sentiment = float(f.get("sentiment") or 0)
    pins = int(f.get("pinCount") or 0)
    rsi = float(f.get("rsi14") or 50)
    volume = float(f.get("volatilityPct") or 0)
    change1 = float(f.get("change1Pct") or 0)
    anomaly = str(f.get("anomaly") or "NORMAL_VARIATION")
    facts = {
        "quant_downward_pressure": score <= -8 or (change1 <= -0.4 and rsi >= 55) or rsi >= 70,
        "quant_upward_pressure": score >= 8 or (change1 >= 0.4 and rsi <= 60) or rsi <= 30,
        "quant_oversold": rsi <= 30,
        "quant_overbought": rsi >= 70,
        "quant_volatility_elevated": volume >= 2.5,
        "quant_crash_trigger": anomaly == "CRASH_TRIGGER",
        "quant_boom_trigger": anomaly == "BOOM_TRIGGER",
        "tracker_negative_news": pins > 0 and sentiment <= -0.15,
        "tracker_positive_news": pins > 0 and sentiment >= 0.15,
        "tracker_institutional_bid": float(f.get("institutionalPct") or 0) >= 10,
        "factory_bias": round(float(spawned_bias or 0), 4),
        "quant_position_score": round(score, 4),
        "tracker_sentiment": round(sentiment, 4),
    }
    if extra:
        facts.update(extra)
    return facts


# --- Tracker -----------------------------------------------------------------
def run_tracker(symbol: str, bars: List[Dict[str, Any]], pins: List[Dict[str, Any]], company: Optional[Dict[str, Any]], now_ms: int) -> Dict[str, Any]:
    closes = [b["c"] for b in bars]
    last = bars[-1] if bars else None
    prev = bars[-2] if len(bars) > 1 else None
    b5 = bars[-6] if len(bars) > 5 else None
    last_price = last["c"] if last else None
    change1 = ((last["c"] - prev["c"]) / prev["c"] * 100) if last and prev and prev["c"] else None
    change5 = ((last["c"] - b5["c"]) / b5["c"] * 100) if last and b5 and b5["c"] else None
    r = tools.rsi(closes, 14)
    vol = tools.volatility_pct(bars, 20)
    vz = tools.volume_z(bars, 20)
    anomaly = tools.detect_anomaly(bars[-30:])["signal"] if len(bars) >= 10 else None
    sym_pins = [p for p in pins if not p.get("ticker") or p.get("ticker") == symbol]
    sentiment = aggregate_sentiment(sym_pins)
    inst = _institutional_pct(company)
    affiliations = (company or {}).get("affiliations") or []
    ownership = (company or {}).get("ownership") or []

    ws_signals = [p["title"][:120] for p in sym_pins if WS_RE.search(f"{p.get('title', '')} {p.get('summary', '')}")][:8]
    social_signals = [p["title"][:120] for p in sym_pins if SOCIAL_RE.search(f"{p.get('source', '')} {p.get('title', '')} {p.get('summary', '')}")][:8]

    market_items = [x for x in [
        f"Last price {last_price:.2f}" if last_price is not None else "No bars yet",
        f"1-bar change {change1:.3f}%" if change1 is not None else None,
        f"5-bar change {change5:.3f}%" if change5 is not None else None,
        f"RSI(14) {r:.1f}" if r is not None else None,
        f"Realized vol {vol:.3f}%" if vol is not None else None,
    ] if x]
    exchange_items = [x for x in [
        f"Exchange/feed source: {last.get('source', 'harvester')}" if last else "No feed data",
        f"Bars tracked: {len(bars)}",
        f"Volume z-score {vz:.2f}" if vz is not None else "Volume unavailable",
        f"Last bar volume {last.get('v', 0)}" if last else None,
    ] if x]
    news_items = [f"[{p.get('impactLevel', 'MED')}] {p.get('title', '')[:100]} (sent {float(p.get('sentiment', 0)):.2f}, w {float(p.get('weight', 1)):.2f})" for p in sym_pins[:6]]

    sources = [
        {"key": "market_data", "label": "Market data", "status": "available" if len(bars) >= 2 else "unavailable", "evidenceCount": len(bars), "summary": f"{len(bars)} bars · {market_items[0]}" if len(bars) >= 2 else "No market bars ingested yet (start harvester).", "items": market_items},
        {"key": "exchange_data", "label": "Exchange data", "status": "available" if bars else "unavailable", "evidenceCount": len(bars), "summary": f"Feed active · vol z {vz:.2f}" if bars else "No exchange feed data.", "items": exchange_items},
        {"key": "options", "label": "Option information", "status": "unavailable", "evidenceCount": 0, "summary": "No options feed connected. Tracker is ready to ingest options chain/IV/flow when a proxy feed is configured.", "items": ["Options chain, implied volatility, put/call flow: not configured in current harvester."]},
        {"key": "news", "label": "News", "status": "available" if news_items else ("partial" if sym_pins else "unavailable"), "evidenceCount": len(sym_pins), "summary": f"{len(sym_pins)} screened pins · sentiment {sentiment:.2f}" if news_items else "No symbol-specific news pins yet.", "items": news_items or ["Awaiting news pins from harvester."]},
        {"key": "social_media", "label": "Social media opinion", "status": "partial" if sym_pins else "unavailable", "evidenceCount": len(social_signals), "summary": f"{len(social_signals)} social-tagged signals found in pins." if social_signals else "No direct social feed; sentiment derived from available news pins only.", "items": social_signals or ["No dedicated social media feed configured."]},
        {"key": "wall_street", "label": "Wall Street opinion", "status": "partial" if sym_pins else "unavailable", "evidenceCount": len(ws_signals), "summary": f"{len(ws_signals)} analyst/rating signals detected in news." if ws_signals else "No direct analyst-feed; scanning news for rating/target language.", "items": ws_signals or ["No analyst rating/price-target feed configured."]},
        {"key": "affiliations", "label": "Company affiliations", "status": "available" if affiliations or ownership else "unavailable", "evidenceCount": len(affiliations) + len(ownership), "summary": f"{len(affiliations)} affiliations · institutional {inst:.1f}%" if affiliations or inst else "No company/affiliation record ingested yet.", "items": ([str(a) for a in affiliations[:6]] + [f"Ownership: {o.get('holder') or o.get('name') or 'holder'} {o.get('percentage') or o.get('pct') or ''}%" for o in ownership[:4]])[:8]},
    ]

    return {
        "symbol": symbol, "requestedBy": "quant", "requestedAt": now_ms, "sources": sources,
        "facts": {
            "lastPrice": last_price,
            "change1Pct": rnd(change1) if change1 is not None else None,
            "change5Pct": rnd(change5) if change5 is not None else None,
            "rsi14": rnd(r, 2) if r is not None else None,
            "volatilityPct": rnd(vol) if vol is not None else None,
            "volumeZ": rnd(vz, 3) if vz is not None else None,
            "anomaly": anomaly,
            "sentiment": rnd(sentiment, 4),
            "pinCount": len(sym_pins),
            "institutionalPct": rnd(inst, 3),
            "affiliationCount": len(affiliations),
            "optionsAvailable": False,
            "wallStreetSignals": len(ws_signals),
            "socialSignals": len(social_signals),
        },
    }


# --- Quant -------------------------------------------------------------------
def run_quant(report: Dict[str, Any], bars: List[Dict[str, Any]], now_ms: int) -> Dict[str, Any]:
    f = report["facts"]
    mom1 = f.get("change1Pct") or 0
    mom5 = f.get("change5Pct") or 0
    rsi_val = f.get("rsi14") or 50
    rsi_bias = 20 if rsi_val < 30 else (-15 if rsi_val > 70 else (50 - rsi_val) * -0.4)
    an = f.get("anomaly")
    anomaly_bias = -25 if an == "CRASH_TRIGGER" else (20 if an == "BOOM_TRIGGER" else (-8 if an == "LIQUIDITY_VACUUM" else 0))
    sentiment_bias = clamp(float(f.get("sentiment") or 0) * 25, -25, 25)
    momentum_bias = clamp(mom1 * 6 + mom5 * 2, -30, 30)
    vol = f.get("volatilityPct") or 0
    vol_penalty = -5 if vol > 4 else (-2 if vol > 2 else 0)
    inst_bias = clamp(float(f.get("institutionalPct") or 0) * 0.3, -10, 10)
    ws_bias = clamp((f.get("wallStreetSignals") or 0) * 3, -10, 10) * (1 if (f.get("sentiment") or 0) >= 0 else -1)
    vol_confirm = clamp((f.get("volumeZ") or 0) * 3, -8, 8) if f.get("volumeZ") is not None else 0

    factors = [
        {"name": "Momentum (1/5 bar)", "value": rnd(mom1 + mom5, 3), "weight": 0.28, "contribution": rnd(momentum_bias, 3), "note": f"1-bar {mom1:.2f}%, 5-bar {mom5:.2f}%"},
        {"name": "RSI(14)", "value": rnd(rsi_val, 2), "weight": 0.12, "contribution": rnd(rsi_bias, 3), "note": "oversold" if rsi_val < 30 else ("overbought" if rsi_val > 70 else "neutral band")},
        {"name": "Sentiment (pins/news)", "value": rnd(float(f.get("sentiment") or 0), 3), "weight": 0.18, "contribution": rnd(sentiment_bias, 3), "note": f"{f.get('pinCount', 0)} pins, social {f.get('socialSignals', 0)}, WS {f.get('wallStreetSignals', 0)}"},
        {"name": "Anomaly / tape", "value": 0, "weight": 0.15, "contribution": rnd(anomaly_bias, 3), "note": an or "normal"},
        {"name": "Volume confirmation", "value": rnd(float(f.get("volumeZ") or 0), 3), "weight": 0.08, "contribution": rnd(vol_confirm, 3), "note": f"z={f['volumeZ']:.2f}" if f.get("volumeZ") is not None else "no volume"},
        {"name": "Ownership / affiliations", "value": rnd(float(f.get("institutionalPct") or 0), 2), "weight": 0.1, "contribution": rnd(inst_bias, 3), "note": f"{f.get('affiliationCount', 0)} affiliations"},
        {"name": "Volatility regime", "value": rnd(float(vol), 3), "weight": 0.05, "contribution": rnd(vol_penalty, 3), "note": "elevated" if vol > 3 else "contained"},
        {"name": "Wall St / social signals", "value": (f.get("wallStreetSignals") or 0) + (f.get("socialSignals") or 0), "weight": 0.04, "contribution": rnd(ws_bias, 3), "note": f"analyst {f.get('wallStreetSignals', 0)}, social {f.get('socialSignals', 0)}"},
    ]
    raw = sum(x["contribution"] for x in factors)
    position_score = clamp(raw, -100, 100)
    data_quality = sum(1 for x in [f.get("lastPrice") is not None, len(bars) >= 10, (f.get("pinCount") or 0) > 0, (f.get("affiliationCount") or 0) > 0] if x) / 4
    confidence = clamp(0.35 + abs(position_score) / 180 + data_quality * 0.25, 0.2, 0.95)
    stance = "bullish" if position_score >= 12 else ("bearish" if position_score <= -12 else "neutral")
    summary = (f"{stance.upper()} {position_score:.1f} ({confidence * 100:.0f}% conf) for {report['symbol']}. "
               f"Price {f.get('lastPrice') if f.get('lastPrice') is not None else 'n/a'}, RSI {rsi_val:.1f}, "
               f"sentiment {float(f.get('sentiment') or 0):.2f}, anomaly {an or 'none'}.")
    return {"symbol": report["symbol"], "generatedAt": now_ms, "positionScore": rnd(position_score, 3), "stance": stance,
            "confidence": rnd(confidence, 4), "factors": factors, "summary": summary, "tracker": report}


# --- Hypothesiser ------------------------------------------------------------
def run_hypothesiser(quant: Dict[str, Any], bars: List[Dict[str, Any]], calibration: Dict[str, Any], now_ms: int, lean: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    if not bars or not bars[-1].get("c"):
        return None
    last = bars[-1]
    basis_bar_time = int(last["t"])
    basis_price = float(last["c"])
    vol = tools.volatility_pct(bars, 20)
    if vol is None:
        vol = max(0.1, abs(float(quant["tracker"]["facts"].get("change1Pct") or 0.2)))
    conviction = abs(float(quant["positionScore"])) / 100
    raw_mag = clamp(vol * (0.4 + conviction * 1.2) * (0.7 + float(quant["confidence"]) * 0.6), 0.02, max(0.5, vol * 3 + 1))
    score = float(quant["positionScore"])
    direction = "up" if score >= 8 else ("down" if score <= -8 else "flat")
    rule_lean = lean if isinstance(lean, dict) and lean.get("direction") in ("up", "down") else None
    if rule_lean:
        direction = rule_lean["direction"]
    signed = raw_mag if direction == "up" else (-raw_mag if direction == "down" else 0.0)
    corrected = (signed - float(calibration.get("biasPct") or 0)) * float(calibration.get("scale") or 1)
    expected = 0.0 if direction == "flat" else corrected
    samples = int(calibration.get("samples") or 0)
    acc = calibration.get("directionAccuracy")
    conf = clamp(float(quant["confidence"]) * ((0.7 + 0.3 * float(acc if acc is not None else 0.5)) if samples >= 5 else 0.85), 0.15, 0.98)
    if rule_lean:
        conf = clamp(0.45 * conf + 0.55 * float(rule_lean.get("confidence") or 0.5), 0.15, 0.98)
    rule_note = f" Rules: {', '.join(rule_lean.get('rules') or [])}." if rule_lean and rule_lean.get("rules") else ""
    return {
        "id": f"hyp-{quant['symbol']}-{basis_bar_time}-{now_ms}",
        "symbol": quant["symbol"], "madeAt": now_ms, "targetBarTime": None,
        "basisBarTime": basis_bar_time, "basisPrice": basis_price, "direction": direction,
        "expectedMovePct": rnd(expected, 4), "confidence": rnd(conf, 4),
        "rationale": (f"Hypothesis formed BEFORE next live tick from quant {quant['stance']} "
                      f"({score:.1f}). Basis close {basis_price:.2f}. Vol {vol:.3f}%, critic bias "
                      f"{float(calibration.get('biasPct') or 0):.3f}% scale {float(calibration.get('scale') or 1):.3f}. {quant['summary']}"
                      + rule_note),
        "quantScore": score, "status": "pending",
        "rulesFired": list(rule_lean.get("firings") or []) if rule_lean else [],
        "ruleLean": {"rules": list(rule_lean.get("rules") or []), "agreement": rule_lean.get("agreement")} if rule_lean else None,
    }


# --- Critic ------------------------------------------------------------------
def run_critic(pending: Dict[str, Any], actual_bar: Dict[str, Any], calibration: Dict[str, Any]) -> Dict[str, Any]:
    basis = pending.get("basisPrice") or actual_bar.get("o") or actual_bar["c"]
    actual_move = ((actual_bar["c"] - basis) / basis) * 100 if basis else 0.0
    actual_dir = "up" if actual_move > 0.0001 else ("down" if actual_move < -0.0001 else "flat")
    correct = pending["direction"] == actual_dir or (pending["direction"] == "flat" and abs(actual_move) < 0.05)
    magnitude_error = actual_move - float(pending["expectedMovePct"])
    abs_err = abs(magnitude_error)

    history = list(calibration.get("history") or [])
    history.append({"at": int(actual_bar["t"]), "correct": correct, "errorPct": rnd(abs_err, 4),
                    "predicted": rnd(float(pending["expectedMovePct"]), 4), "actual": rnd(actual_move, 4)})
    history = history[-200:]
    samples = int(calibration.get("samples") or 0) + 1
    correct_count = int(calibration.get("correct") or 0) + (1 if correct else 0)
    alpha = 0.3 if samples < 10 else 0.08
    prev_bias = float(calibration.get("biasPct") or 0)
    bias = prev_bias * (1 - alpha) + magnitude_error * alpha
    pred_mag = abs(float(pending["expectedMovePct"]))
    act_mag = abs(actual_move)
    scale = float(calibration.get("scale") or 1)
    if pred_mag > 0.01 and act_mag > 0.001:
        ratio = clamp(act_mag / pred_mag, 0.25, 3)
        scale = clamp(scale * (1 - alpha) + ratio * alpha, 0.3, 3)
    mae = sum(h["errorPct"] for h in history) / len(history) if history else abs_err
    p_dir = clamp(float(pending["confidence"]), 0.05, 0.95) if pending["direction"] == "up" else (clamp(1 - float(pending["confidence"]), 0.05, 0.95) if pending["direction"] == "down" else 0.5)
    outcome_up = 1 if actual_move >= 0 else 0
    prev_brier_sum = float(calibration.get("brier") or 0) * (samples - 1)
    brier = (prev_brier_sum + (p_dir - outcome_up) ** 2) / samples

    next_cal = {
        "samples": samples, "correct": correct_count,
        "directionAccuracy": correct_count / samples if samples else None,
        "maePct": rnd(mae, 4), "biasPct": rnd(bias, 5), "scale": rnd(scale, 5),
        "brier": rnd(brier, 5), "history": history,
    }
    note = (f"Correct: predicted {pending['direction']} {float(pending['expectedMovePct']):.3f}%, actual {actual_move:.3f}% (error {magnitude_error:.3f}%)."
            if correct else
            f"Miss: predicted {pending['direction']} {float(pending['expectedMovePct']):.3f}%, actual {actual_dir} {actual_move:.3f}% (error {magnitude_error:.3f}%). "
            f"Calibration adjusted (bias {next_cal['biasPct']:.4f}%, scale {next_cal['scale']:.3f}).")
    resolved = {**pending, "status": "resolved", "resolvedAt": int(actual_bar["t"]),
                "targetBarTime": int(actual_bar["t"]), "actualMovePct": rnd(actual_move, 4),
                "actualPrice": actual_bar["c"], "correctDirection": correct,
                "magnitudeErrorPct": rnd(magnitude_error, 4), "criticNote": note}
    return {"resolved": resolved, "calibration": next_cal,
            "review": {"note": note, "correctDirection": correct, "actualMovePct": rnd(actual_move, 4),
                       "magnitudeErrorPct": rnd(magnitude_error, 4)}}


def update_global_critic(state: Dict[str, Any]) -> None:
    cals = [s["critic"] for s in state["symbols"].values() if int(s["critic"].get("samples") or 0) > 0]
    if not cals:
        state["globalCritic"] = default_calibration()
        return
    samples = sum(int(c["samples"]) for c in cals)
    correct = sum(int(c["correct"]) for c in cals)
    state["globalCritic"] = {
        "samples": samples,
        "correct": correct,
        "directionAccuracy": correct / samples if samples else None,
        "maePct": rnd(sum(float(c.get("maePct") or 0) * int(c["samples"]) for c in cals) / (samples or 1), 4),
        "biasPct": rnd(sum(float(c.get("biasPct") or 0) * int(c["samples"]) for c in cals) / (samples or 1), 5),
        "scale": rnd(sum(float(c.get("scale") or 1) * int(c["samples"]) for c in cals) / (samples or 1), 5),
        "brier": rnd(sum(float(c.get("brier") or 0) * int(c["samples"]) for c in cals) / (samples or 1), 5),
        "history": sorted([h for c in cals for h in c.get("history", [])], key=lambda h: h["at"])[-200:],
    }


# --- Banker (paper only) -----------------------------------------------------
def banker_decide(
    hypothesis: Dict[str, Any],
    current_price: float,
    capital: float,
    risk_tolerance: float,
    market: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    direction = hypothesis.get("direction", "NEUTRAL")
    confidence = float(hypothesis.get("confidence", 0.5))
    if direction == "NEUTRAL" or confidence < 0.60:
        return None
    strat = tools.momentum_breakout({"volume_spike": False}, hypothesis)
    if strat.get("action") == "HOLD":
        strat = tools.news_catalyst({
            "sentiment_score": hypothesis.get("tracker_sentiment", 0.0),
            "news_authenticity": hypothesis.get("tracker_authenticity", 0.5),
        }, hypothesis)
    action = strat.get("action")
    if action not in ("BUY", "SELL"):
        return None
    volatility = float(hypothesis.get("volatility", 0.02) or 0.02)
    vol_factor = max(0.5, min(2.0, 1.0 / (volatility * 50 or 1.0)))
    allocation_pct = min(risk_tolerance * vol_factor * confidence, 0.25)
    allocated = capital * allocation_pct
    shares = max(1, int(allocated / current_price)) if current_price > 0 else 0
    if shares <= 0:
        return None
    return {
        "trade_id": f"trd_{hypothesis['symbol']}_{int(hypothesis['madeAt'])}",
        "ticker": hypothesis["symbol"], "action": action, "shares": shares,
        "entry_price": current_price, "allocated_capital": round(allocated, 2),
        "strategy": strat.get("strategy", "news_catalyst"), "confidence": confidence,
        "stop_loss": round(current_price * (0.97 if action == "BUY" else 1.03), 2),
        "target_price": round(current_price * (1.05 if action == "BUY" else 0.95), 2),
        "hypothesis": hypothesis, "timestamp": int(hypothesis["madeAt"]),
        "status": "OPEN", "pnl": 0.0, "paper": True,
    }


def close_trade(trade: Dict[str, Any], exit_price: float) -> Dict[str, Any]:
    entry = float(trade["entry_price"])
    shares = int(trade["shares"])
    pnl = (exit_price - entry) * shares if trade["action"] == "BUY" else (entry - exit_price) * shares
    pnl_pct = (((exit_price - entry) / entry) * 100 if trade["action"] == "BUY" else ((entry - exit_price) / entry) * 100) if entry else 0.0
    return {**trade, "status": "CLOSED", "exit_price": exit_price, "pnl": round(pnl, 2),
            "pnl_pct": round(pnl_pct, 2), "closed_at": state.now_ms()}
