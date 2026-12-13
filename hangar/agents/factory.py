"""Dynamic Agent Factory.

A template-driven generator that lets the Hangar / Bot spawn specialized
sub-agents with customized rule-sets when a market regime is detected. Spawned
agents are declarative (fact / operator / threshold rules with a directional
bias) so a bot can grow its own team without new code, and their consensus is
published into the production-rule facts for the inference engine.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from hangar.util import clamp

MAX_ACTIVE = 3
REGIMES = [
    "CRASH",
    "LIQUIDITY_STRESS",
    "HIGH_VOLATILITY",
    "NEWS_SHOCK",
    "EXHAUSTION_REVERSAL",
    "MOMENTUM_EXPANSION",
    "RANGE",
]

TEMPLATES: List[Dict[str, Any]] = [
    {
        "key": "crash_guardian",
        "name": "Crash Guardian",
        "regime": "CRASH",
        "mission": "De-risk the book and prepare a hedge while the tape is dislocated.",
        "ruleSet": [
            {"fact": "anomaly", "op": "==", "value": "CRASH_TRIGGER", "bias": -0.7, "label": "tape crash trigger"},
            {"fact": "change1Pct", "op": "<=", "value": -1.0, "bias": -0.3, "label": "sharp down bar"},
            {"fact": "sentiment", "op": "<=", "value": -0.2, "bias": -0.2, "label": "negative news flow"},
        ],
    },
    {
        "key": "liquidity_watcher",
        "name": "Liquidity Watcher",
        "regime": "LIQUIDITY_STRESS",
        "mission": "Flag thin-volume moves so the Banker avoids slippage.",
        "ruleSet": [
            {"fact": "anomaly", "op": "==", "value": "LIQUIDITY_VACUUM", "bias": -0.4, "label": "liquidity vacuum"},
            {"fact": "volumeZ", "op": "<=", "value": -1.0, "bias": -0.3, "label": "volume dry-up"},
        ],
    },
    {
        "key": "volatility_specialist",
        "name": "Volatility Specialist",
        "regime": "HIGH_VOLATILITY",
        "mission": "Halve the position sizing when realized volatility expands.",
        "ruleSet": [
            {"fact": "volatilityPct", "op": ">=", "value": 2.5, "bias": -0.4, "label": "volatility expansion"},
            {"fact": "positionScore", "op": "<=", "value": -10, "bias": -0.3, "label": "quant risk-off"},
        ],
    },
    {
        "key": "news_shock_analyst",
        "name": "News Shock Analyst",
        "regime": "NEWS_SHOCK",
        "mission": "Trade the screened catalyst only while its pin is still fresh.",
        "ruleSet": [
            {"fact": "sentiment", "op": ">=", "value": 0.35, "bias": 0.5, "label": "positive catalyst"},
            {"fact": "sentiment", "op": "<=", "value": -0.35, "bias": -0.5, "label": "negative catalyst"},
            {"fact": "pinCount", "op": ">=", "value": 2, "bias": 0.1, "label": "multiple pins confirm"},
        ],
    },
    {
        "key": "reversion_scout",
        "name": "Reversion Scout",
        "regime": "EXHAUSTION_REVERSAL",
        "mission": "Fade statistical exhaustion with a mean-reversion rule-set.",
        "ruleSet": [
            {"fact": "rsi14", "op": "<=", "value": 30, "bias": 0.5, "label": "oversold"},
            {"fact": "rsi14", "op": ">=", "value": 70, "bias": -0.5, "label": "overbought"},
        ],
    },
    {
        "key": "momentum_scout",
        "name": "Momentum Scout",
        "regime": "MOMENTUM_EXPANSION",
        "mission": "Press confirmed trend strength while breadth agrees.",
        "ruleSet": [
            {"fact": "change5Pct", "op": ">=", "value": 0.6, "bias": 0.4, "label": "5-bar momentum"},
            {"fact": "velocityAgreement", "op": "truthy", "value": True, "bias": 0.2, "label": "quant and tracker agree"},
        ],
    },
    {
        # Spawned by the CRITIC (never by regime detection): when its resolved
        # hypotheses are wrong too often, it hires an auditor to fade its own
        # stale conviction instead of repeating the same losing read.
        "key": "critic_auditor",
        "name": "Critic Auditor",
        "regime": "RANGE",
        "criticOnly": True,
        "mission": "Audit the CRITIC's losing regimes and fade stale conviction.",
        "ruleSet": [
            {"fact": "quantConfidence", "op": ">=", "value": 0.7, "bias": -0.2, "label": "overconfident read"},
            {"fact": "rsi14", "op": ">=", "value": 60, "bias": -0.2, "label": "stretched into resistance"},
            {"fact": "rsi14", "op": "<=", "value": 40, "bias": 0.2, "label": "stretched into support"},
            {"fact": "sentiment", "op": ">=", "value": 0.5, "bias": -0.15, "label": "crowded narrative"},
        ],
    },
]

_TEMPLATES_BY_KEY = {t["key"]: t for t in TEMPLATES}


def template_keys() -> List[str]:
    return [t["key"] for t in TEMPLATES]


def _compare(facts: Dict[str, Any], rule: Dict[str, Any]) -> bool:
    value = facts.get(rule["fact"])
    op = rule.get("op", ">=")
    target = rule.get("value")
    if op == "truthy":
        return bool(value) is bool(target)
    if value is None:
        return False
    try:
        if op == "==":
            return str(value).upper() == str(target).upper()
        if op == "!=":
            return str(value).upper() != str(target).upper()
        if op == ">=":
            return float(value) >= float(target)
        if op == "<=":
            return float(value) <= float(target)
        if op == ">":
            return float(value) > float(target)
        if op == "<":
            return float(value) < float(target)
    except (TypeError, ValueError):
        return False
    return False


def detect_regime(facts: Dict[str, Any]) -> str:
    anomaly = str(facts.get("anomaly") or "").upper()
    volatility = float(facts.get("volatilityPct") or 0)
    change1 = float(facts.get("change1Pct") or 0)
    sentiment = float(facts.get("sentiment") or 0)
    rsi = float(facts.get("rsi14") or 50)
    momentum = float(facts.get("change5Pct") or 0)
    pin_count = int(facts.get("pinCount") or 0)

    if anomaly == "CRASH_TRIGGER" or change1 <= -2.0:
        return "CRASH"
    if anomaly == "LIQUIDITY_VACUUM":
        return "LIQUIDITY_STRESS"
    if volatility >= 2.5:
        return "HIGH_VOLATILITY"
    if abs(sentiment) >= 0.35 and pin_count > 0:
        return "NEWS_SHOCK"
    if rsi >= 72 or rsi <= 28:
        return "EXHAUSTION_REVERSAL"
    if momentum >= 0.6 and sentiment >= 0:
        return "MOMENTUM_EXPANSION"
    return "RANGE"


def template_for_regime(regime: str) -> Optional[Dict[str, Any]]:
    for template in TEMPLATES:
        if template["regime"] == regime:
            return template
    return None


def evaluate(instance: Dict[str, Any], facts: Dict[str, Any]) -> Dict[str, Any]:
    """Score the sub-agent's rule-set against the current facts."""
    hits = [rule for rule in instance.get("ruleSet") or [] if _compare(facts, rule)]
    bias = clamp(sum(float(rule.get("bias") or 0) for rule in hits), -1.0, 1.0)
    confidence = clamp(0.35 + 0.15 * len(hits), 0.35, 0.9) if hits else 0.25
    return {**instance, "bias": round(bias, 4), "confidence": round(confidence, 4),
            "matchedRules": [rule["label"] for rule in hits]}


def _instantiate(template: Dict[str, Any], facts: Dict[str, Any], now_ms: int, source: str) -> Dict[str, Any]:
    instance = {
        "id": f"sub-{template['key']}-{now_ms}",
        "template": template["key"],
        "name": template["name"],
        "regime": template["regime"],
        "mission": template["mission"],
        "ruleSet": [dict(rule) for rule in template["ruleSet"]],
        "spawnedAt": now_ms,
        "source": source,
    }
    return evaluate(instance, facts)


def spawn_for_regime(regime: str, facts: Dict[str, Any], now_ms: int, active: Optional[List[Dict[str, Any]]] = None, catalog: Optional[List[Dict[str, Any]]] = None) -> Optional[Dict[str, Any]]:
    """Spawn one sub-agent for ``regime`` unless it already exists or the bot is full."""
    active = active or []
    templates = catalog if catalog is not None else TEMPLATES
    template = next((t for t in templates if t.get("regime") == regime and not t.get("criticOnly")), None)
    if template is None:
        return None
    if any(agent.get("template") == template["key"] for agent in active):
        return None
    if len(active) >= MAX_ACTIVE:
        return None
    return _instantiate(template, facts, now_ms, "dynamic-agent-factory")


def _critic_reliability(critic: Optional[Dict[str, Any]]) -> Optional[float]:
    critic = critic or {}
    if int(critic.get("samples") or 0) <= 0:
        return None
    value = critic.get("directionAccuracy")
    if value is None:
        return None
    return clamp(float(value), 0.0, 1.0)


def spawn_from_critic(
    regime: str,
    facts: Dict[str, Any],
    critic: Optional[Dict[str, Any]],
    now_ms: int,
    active: Optional[List[Dict[str, Any]]] = None,
    catalog: Optional[List[Dict[str, Any]]] = None,
    force: bool = False,
) -> Optional[Dict[str, Any]]:
    """CRITIC-driven spawn.

    Fires once the critic has resolved hypotheses (>=5) and its directional
    accuracy is below a coin flip, hiring a specialist for the uncovered regime
    or the critic-only auditor. ``force`` lets an operator ask for a specialist
    immediately from the UI. The critic's accuracy scales the new rule-set's
    bias so a weak critic produces a cautious agent.
    """
    active = active or []
    templates = catalog if catalog is not None else TEMPLATES
    if len(active) >= MAX_ACTIVE:
        return None
    samples = int((critic or {}).get("samples") or 0)
    reliability = _critic_reliability(critic)
    if not force and samples < 5:
        return None
    if not force and (reliability is None or reliability >= 0.55):
        return None

    taken = {agent.get("template") for agent in active}
    candidates = [t for t in templates if t.get("regime") == regime and t["key"] not in taken]
    if not candidates:
        candidates = [t for t in templates if t.get("criticOnly") and t["key"] not in taken]
    if not candidates and force:
        candidates = [t for t in templates if t["key"] not in taken]
    if not candidates:
        return None

    template = candidates[0]
    scale = 1.0 if reliability is None else clamp(0.6 + reliability, 0.6, 1.2)
    tuned = {**template, "ruleSet": [
        {**dict(rule), "bias": round(float(rule.get("bias") or 0) * scale, 4)} for rule in template["ruleSet"]
    ]}
    instance = _instantiate(tuned, facts, now_ms, "critic")
    instance["id"] = f"sub-{template['key']}-critic-{now_ms}"
    instance["critic"] = {
        "samples": samples,
        "directionAccuracy": reliability,
        "biasScale": round(scale, 4),
    }
    return instance


def consensus_bias(agents: List[Dict[str, Any]]) -> float:
    if not agents:
        return 0.0
    total_weight = sum(float(agent.get("confidence") or 0) for agent in agents) or 1.0
    weighted = sum(float(agent.get("bias") or 0) * float(agent.get("confidence") or 0) for agent in agents)
    return round(clamp(weighted / total_weight, -1.0, 1.0), 4)


def _slug(value: str) -> str:
    slug = "".join(c if c.isalnum() else "-" for c in str(value or "").strip().lower())
    return "-".join(part for part in slug.split("-") if part)[:40] or "custom-agent"


def custom_templates(custom_agents: Optional[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """Operator-registered sub-agents become factory templates."""
    out: List[Dict[str, Any]] = []
    for entry in custom_agents or []:
        if not isinstance(entry, dict) or not entry.get("name"):
            continue
        key = str(entry.get("key") or _slug(entry["name"]))
        rules = entry.get("ruleSet") if isinstance(entry.get("ruleSet"), list) else []
        out.append({
            "key": key, "name": str(entry["name"]),
            "regime": str(entry.get("regime") or "RANGE").upper(),
            "mission": str(entry.get("mission") or "Operator-registered specialist."),
            "ruleSet": [dict(rule) for rule in rules if isinstance(rule, dict)] or [
                {"fact": "quantConfidence", "op": ">=", "value": 0.6, "bias": 0.1, "label": "operator rule"},
            ],
            "source": "custom",
        })
    return out


def template_catalog(extra: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    items = [*TEMPLATES, *custom_templates(extra)]
    return [{**t, "ruleSet": [dict(rule) for rule in t["ruleSet"]]} for t in items]
