"""Experience & weight calibration.

The CRITIC keeps an accuracy matrix per agent and per production rule. Resolved
hypotheses reinforce or penalise the rules that produced them, and closed paper
trades move the BANKER risk multiplier. Rule weights then feed back into the
inference engine, so a rule that keeps being wrong contributes less to the next
hypothesis, while the Banker shrinks exposure after losses.
"""
from __future__ import annotations

from typing import Any, Dict, List

from hangar.util import clamp

AGENTS = ("QUANT", "TRACKER", "HYPOTHESIST", "BANKER", "CRITIC")

RULE_WEIGHT_MIN, RULE_WEIGHT_MAX = 0.6, 1.4
AGENT_WEIGHT_MIN, AGENT_WEIGHT_MAX = 0.4, 1.6
RISK_MIN, RISK_MAX = 0.5, 1.5
# Band the user's risk tolerance is clamped to before the Banker sizes a paper trade.
USER_RISK_MIN, USER_RISK_MAX, DEFAULT_USER_RISK = 0.005, 0.10, 0.05


def default_experience() -> Dict[str, Any]:
    return {
        "agents": {agent: {"samples": 0, "correct": 0, "accuracy": None, "weight": 1.0} for agent in AGENTS},
        "rules": {},
        "bankerRiskMultiplier": 1.0,
        "trades": 0,
        "wins": 0,
        "updatedAt": 0,
    }


def ensure(experience: Any) -> Dict[str, Any]:
    """Merge a stored matrix over the default shape (safe for old state files)."""
    base = default_experience()
    if not isinstance(experience, dict):
        return base
    agents = experience.get("agents") if isinstance(experience.get("agents"), dict) else {}
    base["agents"] = {agent: {**base["agents"][agent], **(agents.get(agent) or {})} for agent in AGENTS}
    rules = experience.get("rules") if isinstance(experience.get("rules"), dict) else {}
    base["rules"] = {str(name): {**entry} for name, entry in rules.items() if isinstance(entry, dict)}
    for key in ("bankerRiskMultiplier", "trades", "wins", "updatedAt"):
        if experience.get(key) is not None:
            base[key] = experience[key]
    return base


def rule_weight(experience: Dict[str, Any], name: str) -> float:
    entry = ensure(experience).get("rules", {}).get(name) or {}
    return float(entry.get("weight", 1.0) or 1.0)


def banker_risk_multiplier(experience: Dict[str, Any]) -> float:
    """The BANKER risk multiplier: trade outcomes compounded with the BANKER
    agent weight the CRITIC reinforces/penalises. This single number is the
    "risk manipulator" that bot risk calibration multiplies into."""
    exp = ensure(experience)
    value = float(exp.get("bankerRiskMultiplier", 1.0) or 1.0)
    banker_weight = float(exp["agents"].get("BANKER", {}).get("weight", 1.0) or 1.0)
    return round(clamp(value * banker_weight, RISK_MIN, RISK_MAX), 4)


def user_risk(controls: Any) -> float:
    """The user's risk tolerance, clamped to the band the Banker may use."""
    try:
        value = float((controls or {}).get("riskTolerance") or DEFAULT_USER_RISK)
    except (AttributeError, TypeError, ValueError):
        value = DEFAULT_USER_RISK
    return clamp(value, USER_RISK_MIN, USER_RISK_MAX)


def _observe_agent(experience: Dict[str, Any], agent: str, correct: bool) -> None:
    entry = experience["agents"].setdefault(agent, {"samples": 0, "correct": 0, "accuracy": None, "weight": 1.0})
    entry["samples"] = int(entry.get("samples") or 0) + 1
    entry["correct"] = int(entry.get("correct") or 0) + (1 if correct else 0)
    entry["accuracy"] = round(entry["correct"] / entry["samples"], 4)
    # Reinforce/penalise around 1.0 based on how far accuracy is from a coin flip.
    entry["weight"] = round(clamp(1.0 + (entry["accuracy"] - 0.5) * 0.8, AGENT_WEIGHT_MIN, AGENT_WEIGHT_MAX), 4)


def observe_hypothesis(experience: Dict[str, Any], fired: List[Dict[str, Any]], actual_direction: str, now_ms: int) -> Dict[str, Any]:
    """Score the rules (and their owner agents) that produced a resolved hypothesis."""
    exp = ensure(experience)
    actual = str(actual_direction or "flat").lower()
    for entry in fired or []:
        action = str(entry.get("action") or "").upper()
        implied = {"LONG": "up", "SHORT": "down"}.get(action)
        if implied is None:
            continue
        correct = implied == actual
        name = str(entry.get("rule") or "unknown")
        rule = exp["rules"].setdefault(name, {"samples": 0, "correct": 0, "accuracy": None, "weight": 1.0, "lastAt": 0})
        rule["samples"] = int(rule.get("samples") or 0) + 1
        rule["correct"] = int(rule.get("correct") or 0) + (1 if correct else 0)
        rule["accuracy"] = round(rule["correct"] / rule["samples"], 4)
        rule["weight"] = round(clamp(0.6 + rule["accuracy"] * 0.8, RULE_WEIGHT_MIN, RULE_WEIGHT_MAX), 4)
        rule["lastAt"] = now_ms
        for agent in entry.get("owners") or ["HYPOTHESIST"]:
            _observe_agent(exp, str(agent), correct)
    exp["updatedAt"] = now_ms
    return exp


def observe_trade(experience: Dict[str, Any], pnl: float, findings: List[Dict[str, Any]], now_ms: int) -> Dict[str, Any]:
    """Reinforce/penalise the BANKER risk multiplier and penalised agents."""
    exp = ensure(experience)
    exp["trades"] = int(exp.get("trades") or 0) + 1
    won = float(pnl) > 0
    if won:
        exp["wins"] = int(exp.get("wins") or 0) + 1
    factor = 1.02 if won else 0.95
    exp["bankerRiskMultiplier"] = round(clamp(float(exp.get("bankerRiskMultiplier") or 1.0) * factor, RISK_MIN, RISK_MAX), 4)
    for finding in findings or []:
        agent = finding.get("penalize_agent")
        adjustment = float(finding.get("recommended_weight_adjustment") or 0.0)
        if agent in AGENTS and adjustment:
            entry = exp["agents"].setdefault(agent, {"samples": 0, "correct": 0, "accuracy": None, "weight": 1.0})
            entry["weight"] = round(clamp(float(entry.get("weight") or 1.0) + adjustment, AGENT_WEIGHT_MIN, AGENT_WEIGHT_MAX), 4)
    exp["updatedAt"] = now_ms
    return exp


# --- per-bot experience ------------------------------------------------------
def default_bot_experience() -> Dict[str, Any]:
    return {
        "trades": 0, "wins": 0, "runs": 0, "realizedPnl": 0.0,
        "lastRoundTrips": 0, "lastWins": 0,
        "bankerRiskMultiplier": 1.0, "updatedAt": 0,
    }


def ensure_bot(experience: Any) -> Dict[str, Any]:
    base = default_bot_experience()
    if not isinstance(experience, dict):
        return base
    for key in base:
        if experience.get(key) is not None:
            base[key] = experience[key]
    return base


def sync_bot_ledger(bot_experience: Any, bot: Dict[str, Any]) -> Dict[str, Any]:
    """Fold a bot's own closed-trade ledger into its experience idempotently.

    The bot record carries cumulative wins/roundTrips; only the delta since the
    last sync is observed, so repeated reads never double-count.
    """
    exp = ensure_bot(bot_experience)
    round_trips = int(bot.get("roundTrips") or 0)
    wins = int(bot.get("wins") or 0)
    seen_trips = int(exp.get("lastRoundTrips") or 0)
    seen_wins = int(exp.get("lastWins") or 0)
    new_trips = max(0, round_trips - seen_trips)
    if new_trips:
        new_wins = max(0, min(new_trips, wins - seen_wins))
        exp["trades"] = int(exp.get("trades") or 0) + new_trips
        exp["wins"] = int(exp.get("wins") or 0) + new_wins
        exp["lastRoundTrips"] = round_trips
        exp["lastWins"] = wins
        factor = 1.02 if new_wins * 2 >= new_trips else 0.95
        exp["bankerRiskMultiplier"] = round(clamp(float(exp.get("bankerRiskMultiplier") or 1.0) * factor, RISK_MIN, RISK_MAX), 4)
    return exp


def observe_backtest(bot_experience: Any, result: Dict[str, Any], now_ms: int) -> Dict[str, Any]:
    """Grow a bot's experience from a backtest it just ran."""
    exp = ensure_bot(bot_experience)
    bt = (result or {}).get("backtest") or {}
    metrics = bt.get("metrics") or {}
    trades = int(metrics.get("trades") or 0)
    exp["runs"] = int(exp.get("runs") or 0) + 1
    exp["updatedAt"] = now_ms
    if trades > 0:
        win_rate = float(metrics.get("winRate") or 0) / 100.0
        wins = int(round(trades * max(0.0, min(1.0, win_rate))))
        pnl = float(metrics.get("finalEquity") or 0) - float(bt.get("capital") or 0)
        exp["trades"] = int(exp.get("trades") or 0) + trades
        exp["wins"] = int(exp.get("wins") or 0) + wins
        exp["realizedPnl"] = round(float(exp.get("realizedPnl") or 0) + pnl, 2)
        factor = 1.02 if pnl > 0 else (0.95 if pnl < 0 else 1.0)
        exp["bankerRiskMultiplier"] = round(clamp(float(exp.get("bankerRiskMultiplier") or 1.0) * factor, RISK_MIN, RISK_MAX), 4)
    return exp


def calibrate_risk(risk_pct: Any, experience: Any, bot_experience: Any = None) -> Dict[str, Any]:
    """Calibrate a bot's target risk with the BANKER risk manipulator.

    The operator's risk % is the target; the learned multiplier (global BANKER
    outcome multiplier × this bot's own trade experience) shrinks or raises the
    risk actually used to size entries. Both stay inside the safety band.
    """
    multiplier = banker_risk_multiplier(experience)
    if bot_experience:
        multiplier = round(clamp(multiplier * float(ensure_bot(bot_experience).get("bankerRiskMultiplier") or 1.0), RISK_MIN, RISK_MAX), 4)
    try:
        target = clamp(float(risk_pct or 0), 1.0, 100.0)
    except (TypeError, ValueError):
        target = 1.0
    calibrated = clamp(target * multiplier, 1.0, 100.0)
    status = "reduced" if calibrated < target - 0.01 else ("raised" if calibrated > target + 0.01 else "unchanged")
    return {
        "targetPct": round(target, 2), "calibratedPct": round(calibrated, 2),
        "multiplier": multiplier, "bankerRiskMultiplier": multiplier,
        "status": status,
    }


def bot_summary(bot_experience: Any) -> Dict[str, Any]:
    exp = ensure_bot(bot_experience)
    trades = int(exp.get("trades") or 0)
    return {
        **exp,
        "winRate": round(int(exp.get("wins") or 0) / trades, 4) if trades else None,
    }


def summary(experience: Any) -> Dict[str, Any]:
    exp = ensure(experience)
    trades = int(exp.get("trades") or 0)
    return {
        "agents": exp["agents"],
        "rules": sorted(exp["rules"].items(), key=lambda item: int(item[1].get("samples") or 0), reverse=True)[:20],
        "bankerRiskMultiplier": exp["bankerRiskMultiplier"],
        "trades": trades,
        "wins": int(exp.get("wins") or 0),
        "winRate": round(int(exp.get("wins") or 0) / trades, 4) if trades else None,
        "updatedAt": exp.get("updatedAt") or 0,
    }
