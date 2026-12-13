"""Forward + backward chaining inference engine (ported from inference_engine.py).

Forward chaining fires rule-based production rules over the facts produced by
QUANT and TRACKER (plus any spawned sub-agent consensus) and resolves them into
a directional lean for the HYPOTHESIST, e.g.::

    IF quant.downward_pressure AND tracker.negative_news
    THEN hypothesis(action=SHORT, confidence=0.82)

Backward chaining is invoked by the CRITIC after a losing trade: it starts from
the goal ``HypothesisFailed(trade_id)`` and walks the causal tree (miscalculated
QUANT volatility, contradictory or stale TRACKER evidence, BANKER risk-limit
violations) to log critiques and return weight penalties.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

from hangar.toolbox import toolbox as tools
from hangar.util import clamp

DEFAULT_WEIGHTS = {"ownership": 1.0, "anomaly": 1.0, "news": 1.0, "move": 1.0, "samples": 0, "brierSum": 0.0}

LEAN_DIRECTIONS = {"LONG": "up", "SHORT": "down", "FLAT": "flat"}

STALE_NEWS_MS = 6 * 3600 * 1000


class Rule:
    def __init__(
        self,
        name: str,
        antecedent: Callable[[Dict[str, Any]], bool],
        consequent: Callable[[Dict[str, Any]], Dict[str, Any]],
        weight: float = 1.0,
        tags: Optional[List[str]] = None,
        owners: Optional[List[str]] = None,
    ) -> None:
        self.name = name
        self.antecedent = antecedent
        self.consequent = consequent
        self.weight = weight
        self.tags = tags or []
        # Agents whose evidence the rule rests on; the CRITIC's accuracy matrix
        # charges a missed rule against each of them.
        self.owners = owners or ["HYPOTHESIST"]


def _causal_premises() -> List[Dict[str, Any]]:
    """Causal tree walked backwards from HypothesisFailed(trade_id)."""

    def volatility_miss(facts: Dict[str, Any]) -> bool:
        return float(facts.get("quant_volatility") or 0) > 0.05 and abs(float(facts.get("loss_pct") or 0)) > float(facts.get("expected_move_pct") or 0)

    def sentiment_contradiction(facts: Dict[str, Any]) -> bool:
        return facts.get("hypothesis_direction") == "BULLISH" and float(facts.get("tracker_sentiment") or 0) < -0.2

    def news_stale(facts: Dict[str, Any]) -> bool:
        age = facts.get("tracker_pin_age_ms")
        return age is not None and float(age) > STALE_NEWS_MS

    def risk_violation(facts: Dict[str, Any]) -> bool:
        allocated = float(facts.get("banker_allocation_pct") or 0)
        max_risk = float(facts.get("user_max_risk_pct") or 0.05)
        return allocated > max_risk * 1.5

    def overconfident(facts: Dict[str, Any]) -> bool:
        return float(facts.get("hypothesis_confidence") or 0) >= 0.9 and float(facts.get("loss_pct") or 0) < 0

    return [
        {
            "premise": "quant_volatility_miscalculated",
            "question": "Did QUANT miscalculate volatility?",
            "agent": "QUANT",
            "cause": "UNDERESTIMATED_QUANT_VOLATILITY",
            "penalty": -0.15,
            "test": volatility_miss,
            "detail": "Realized loss exceeded the expected move while QUANT volatility stayed below the realized range.",
        },
        {
            "premise": "tracker_evidence_contradicted",
            "question": "Did TRACKER evidence contradict the hypothesis?",
            "agent": "HYPOTHESIST",
            "cause": "NEWS_SENTIMENT_CONTRADICTION",
            "penalty": -0.20,
            "test": sentiment_contradiction,
            "detail": "The hypothesis went long although the tracked sentiment was clearly negative.",
        },
        {
            "premise": "tracker_news_stale",
            "question": "Was TRACKER news outdated?",
            "agent": "TRACKER",
            "cause": "STALE_TRACKER_NEWS",
            "penalty": -0.10,
            "test": news_stale,
            "detail": "The newest screened pin was older than the freshness half-life, so the evidence was stale.",
        },
        {
            "premise": "banker_risk_limit_violated",
            "question": "Did BANKER violate the risk limit?",
            "agent": "BANKER",
            "cause": "EXCESSIVE_BANKER_POSITION_SIZING",
            "penalty": -0.25,
            "test": risk_violation,
            "detail": "The position was sized well above the user's configured risk tolerance.",
        },
        {
            "premise": "hypothesis_overconfident",
            "question": "Was HYPOTHESIST overconfident?",
            "agent": "HYPOTHESIST",
            "cause": "OVERCONFIDENT_HYPOTHESIS",
            "penalty": -0.05,
            "test": overconfident,
            "detail": "A near-certain hypothesis lost money, so confidence was overstated.",
        },
    ]


class InferenceEngine:
    def __init__(self) -> None:
        self.rules: List[Rule] = []
        self.causal_rules: List[Dict[str, Any]] = _causal_premises()
        self.trace_log: List[Dict[str, Any]] = []

    # --- rules ---------------------------------------------------------
    def register_rule(self, rule: Rule) -> None:
        self.rules.append(rule)

    def register_causal_premise(self, premise: Dict[str, Any]) -> None:
        self.causal_rules.append(premise)

    def fire(self, facts: Dict[str, Any], max_passes: int = 5) -> List[Dict[str, Any]]:
        """Forward chain over the production rules.

        Rules only fire once per chain; conclusions are merged back into the
        working facts so later rules can chain off them.
        """
        derived = dict(facts)
        fired: List[Dict[str, Any]] = []
        seen: set[str] = set()
        for pass_num in range(max_passes):
            newly = False
            for rule in self.rules:
                if rule.name in seen:
                    continue
                try:
                    if not rule.antecedent(derived):
                        continue
                    conclusions = rule.consequent(derived) or {}
                except Exception:
                    continue
                seen.add(rule.name)
                newly = True
                entry = {
                    "rule": rule.name,
                    "weight": float(rule.weight),
                    "tags": list(rule.tags),
                    "owners": list(rule.owners),
                    "action": str(conclusions.get("action") or "").upper(),
                    "confidence": float(conclusions.get("confidence") or 0.5),
                    "rationale": str(conclusions.get("rationale") or ""),
                    "conclusions": conclusions,
                    "pass": pass_num,
                }
                fired.append(entry)
                derived.update(conclusions)
                self.trace_log.append({"type": "FORWARD_FIRE", "rule": rule.name, "pass": pass_num, "weight": rule.weight, "conclusions": conclusions})
            if not newly:
                break
        return fired

    # --- causal / backward chaining ------------------------------------
    def backward_trace(self, goal: str, facts: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Walk the causal tree from ``goal`` and report every premise check."""
        root = str(goal or "HypothesisFailed")
        nodes = []
        for premise in self.causal_rules:
            try:
                passed = bool(premise["test"](facts))
            except Exception:
                passed = False
            nodes.append({
                "goal": root,
                "premise": premise["premise"],
                "question": premise["question"],
                "agent": premise["agent"],
                "cause": premise["cause"],
                "penalty": premise["penalty"],
                "passed": passed,
                "detail": premise["detail"],
                "path": [root, premise["premise"]],
            })
        return nodes

    def backward_chain(self, goal: str, facts: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Return the failed premises as weight penalties for the CRITIC."""
        findings = [
            {
                "cause": node["cause"],
                "detail": node["detail"],
                "penalize_agent": node["agent"],
                "recommended_weight_adjustment": node["penalty"],
                "premise": node["premise"],
                "question": node["question"],
                "goal": node["goal"],
                "path": node["path"],
            }
            for node in self.backward_trace(goal, facts)
            if node["passed"]
        ]
        if not findings:
            findings.append({
                "cause": "MARKET_BLACK_SWAN_NOISE",
                "detail": "No direct agent rule violation in the causal tree",
                "penalize_agent": "NONE",
                "recommended_weight_adjustment": 0.0,
                "premise": "no_premise_failed",
                "question": "Was any agent premise violated?",
                "goal": str(goal or "HypothesisFailed"),
                "path": [str(goal or "HypothesisFailed"), "no_premise_failed"],
            })
        return findings


def resolve_lean(fired: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Collapse fired production rules into one directional lean.

    Each firing votes for its action scaled by the rule's learned weight, and
    the winning action's confidence averages its firings scaled the same way.
    """
    votes: Dict[str, float] = {}
    by_action: Dict[str, List[Dict[str, Any]]] = {}
    for entry in fired:
        action = str(entry.get("action") or "").upper()
        if action not in LEAN_DIRECTIONS:
            continue
        weight = max(0.1, float(entry.get("weight") or 1.0))
        votes[action] = votes.get(action, 0.0) + float(entry.get("confidence") or 0.5) * weight
        by_action.setdefault(action, []).append(entry)
    if not votes:
        return None
    winner = max(votes, key=votes.get)
    winning = by_action[winner]
    confidence = sum(
        float(entry.get("confidence") or 0.5) * clamp(float(entry.get("weight") or 1.0), 0.6, 1.25)
        for entry in winning
    ) / len(winning)
    return {
        "action": winner,
        "direction": LEAN_DIRECTIONS[winner],
        "confidence": clamp(confidence, 0.1, 0.98),
        "agreement": votes[winner] / (sum(votes.values()) or 1.0),
        "rules": [entry["rule"] for entry in winning],
        "firings": [
            {"rule": entry["rule"], "action": entry["action"], "confidence": entry["confidence"],
             "weight": entry["weight"], "owners": entry.get("owners") or ["HYPOTHESIST"]}
            for entry in winning
        ],
        "rationale": "; ".join(entry.get("rationale") or entry["rule"] for entry in winning),
    }


def forward_chain(bars: List[Dict[str, Any]], pins: List[Dict[str, Any]], ownership_bias: float, weights: Dict[str, float] | None = None, threshold: float = 0.4) -> Dict[str, Any]:
    """Produce the HTF forward result shape (proposals / verdict / prediction)."""
    w = {**DEFAULT_WEIGHTS, **(weights or {})}
    closes = [b["c"] for b in bars]
    mom = tools.momentum_pct(closes, min(5, max(1, len(closes) - 1))) or 0.0
    r = tools.rsi(closes, 14) or 50.0
    anomaly = tools.detect_anomaly(bars)
    sentiment = 0.0
    if pins:
        total_w = sum(float(p.get("weight", 1) or 0) for p in pins)
        if total_w:
            sentiment = sum(float(p.get("sentiment", 0)) * float(p.get("weight", 1) or 0) for p in pins) / total_w

    own_bias = max(-1.0, min(1.0, ownership_bias))
    proposals = [{
        "agent": "ownership", "bias": own_bias,
        "conviction": min(1.0, abs(own_bias) * (0.5 + 0.5 * w["ownership"] / max(1.0, w["move"]))),
        "rationale": f"ownership bias {own_bias:.2f}", "facts": [f"ownershipBias={own_bias:.2f}"], "factIds": ["ownership:bias"],
    }]
    an_bias = -0.8 if anomaly["signal"] == "CRASH_TRIGGER" else (0.8 if anomaly["signal"] == "BOOM_TRIGGER" else (-0.2 if anomaly["signal"] == "LIQUIDITY_VACUUM" else 0.0))
    proposals.append({
        "agent": "anomaly", "bias": an_bias,
        "conviction": min(1.0, (0.1 if an_bias == 0 else 0.4 + min(0.6, anomaly["score"] / 10)) * (w["anomaly"] / max(1.0, (w["ownership"] + w["news"] + w["move"]) / 3))),
        "rationale": anomaly["details"], "facts": [f"signal={anomaly['signal']}"], "factIds": ["anomaly:signal"],
    })
    news_bias = max(-1.0, min(1.0, sentiment))
    proposals.append({
        "agent": "news", "bias": news_bias,
        "conviction": min(1.0, abs(news_bias) * (0.4 + min(0.6, len(pins) / 10)) * (w["news"] / max(1.0, (w["ownership"] + w["anomaly"] + w["move"]) / 3))),
        "rationale": f"aggregated sentiment {sentiment:.2f} from {len(pins)} pins", "facts": [f"sentiment={sentiment:.2f}"], "factIds": ["news:sentiment"],
    })
    prediction = tools.predict_next_move(bars, sentiment, ownership_bias)
    move_bias = 0.6 if "upward" in prediction["move"] else (-0.6 if "downward" in prediction["move"] else 0.0)
    proposals.append({
        "agent": "move", "bias": move_bias,
        "conviction": min(1.0, abs(prediction["probability"] - 0.5) * 2 * (w["move"] / max(1.0, (w["ownership"] + w["anomaly"] + w["news"]) / 3))),
        "rationale": prediction["rationale"], "facts": [f"prob={prediction['probability']:.2f}", f"rsi={r:.1f}", f"mom={mom:.2f}"], "factIds": ["move:prediction"],
    })
    eligible = [p for p in proposals if p["conviction"] >= threshold and p["bias"] != 0]
    eligible.sort(key=lambda p: (p["conviction"], abs(p["bias"])), reverse=True)
    winner = eligible[0] if eligible else None
    verdict = {
        "winner": winner["agent"] if winner else None,
        "bias": winner["bias"] if winner else 0.0,
        "conviction": winner["conviction"] if winner else 0.0,
        "rationale": f"{winner['agent']} leads: {winner['rationale']}" if winner else "no proposal cleared threshold",
        "threshold": threshold,
    }
    return {"proposals": proposals, "verdict": verdict, "prediction": prediction}


def backward_update(weights: Dict[str, float], outcome: Dict[str, Any]) -> Dict[str, float]:
    nxt = {**DEFAULT_WEIGHTS, **weights}
    up = 1 if outcome.get("realizedReturnPct", 0) > 0 else 0
    err = (float(outcome.get("predictedUpProb", 0.5)) - up) ** 2
    nxt["samples"] = float(nxt.get("samples", 0)) + 1
    nxt["brierSum"] = float(nxt.get("brierSum", 0)) + err
    correct_up = float(outcome.get("realizedReturnPct", 0)) >= 0
    for agent in outcome.get("contributing", []):
        aligned = (correct_up and float(outcome.get("predictedUpProb", 0.5)) >= 0.5) or (not correct_up and float(outcome.get("predictedUpProb", 0.5)) < 0.5)
        delta = 0.05 if aligned else -0.03
        if agent in ("ownership", "anomaly", "news", "move"):
            nxt[agent] = max(0.2, min(3.0, float(nxt.get(agent, 1.0)) + delta))
    return nxt
