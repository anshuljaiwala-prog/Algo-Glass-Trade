"""Bot Hangar: orchestrates the agent pipeline and paper Banker.

Keeps the full upgraded component set (Quant, Tracker, Hypothesist/Hypothesiser,
Banker, Critic, InferenceEngine, Toolbox) while emitting the exact HTF UI
contract (AgentPipelineState and environment snapshot). No real-money or live
exchange execution: Banker trades are paper only.
"""
from __future__ import annotations

import copy
from typing import Any, Dict, Optional

from hangar.agents import core_agents as agents
from hangar.agents import experience, factory
from knowledgebase import db
from hangar import engine, inference_engine as inference
from environment import state
from environment.config import redact_config
from hangar.toolbox import toolbox as tools
from knowledgebase.librarian import Librarian


def _exp_default() -> Dict[str, float]:
    return {"QUANT": 1.0, "TRACKER": 1.0, "HYPOTHESIST": 1.0, "BANKER": 1.0}


class Hangar:
    def __init__(self, librarian: Librarian, bus) -> None:
        self.librarian = librarian
        self.bus = bus
        self.engine = inference.InferenceEngine()
        self._init_rules()

    def _init_rules(self) -> None:
        """Production rules over QUANT + TRACKER premises (forward chaining)."""
        self.engine.register_rule(inference.Rule(
            "quant_tracker_short_rule",
            lambda f: bool(f.get("quant_downward_pressure")) and bool(f.get("tracker_negative_news")),
            lambda f: {"action": "SHORT", "confidence": 0.82, "regime": "BEARISH_CONFIRMATION",
                       "rationale": "QUANT downward pressure confirmed by negative screened news"},
            1.0, tags=["short", "quant", "tracker"], owners=["QUANT", "TRACKER", "HYPOTHESIST"],
        ))
        self.engine.register_rule(inference.Rule(
            "quant_tracker_long_rule",
            lambda f: bool(f.get("quant_upward_pressure")) and bool(f.get("tracker_positive_news")),
            lambda f: {"action": "LONG", "confidence": 0.78, "regime": "BULLISH_CONFIRMATION",
                       "rationale": "QUANT upward pressure confirmed by positive screened news"},
            1.0, tags=["long", "quant", "tracker"], owners=["QUANT", "TRACKER", "HYPOTHESIST"],
        ))
        self.engine.register_rule(inference.Rule(
            "crash_guard_rule",
            lambda f: bool(f.get("quant_crash_trigger")),
            lambda f: {"action": "SHORT", "confidence": 0.86, "regime": "CRASH",
                       "rationale": "Tape crash trigger fired"},
            1.1, tags=["risk", "anomaly"], owners=["QUANT", "BANKER"],
        ))
        self.engine.register_rule(inference.Rule(
            "oversold_reversal_rule",
            lambda f: bool(f.get("quant_oversold")) and bool(f.get("tracker_positive_news")),
            lambda f: {"action": "LONG", "confidence": 0.66, "regime": "EXHAUSTION_REVERSAL",
                       "rationale": "Oversold tape with a positive screened catalyst"},
            0.9, tags=["reversion"], owners=["QUANT", "TRACKER"],
        ))
        self.engine.register_rule(inference.Rule(
            "factory_consensus_rule",
            lambda f: abs(float(f.get("factory_bias") or 0)) >= 0.35,
            lambda f: {"action": "LONG" if float(f.get("factory_bias") or 0) > 0 else "SHORT",
                       "confidence": 0.60, "regime": "FACTORY_CONSENSUS",
                       "rationale": f"spawned sub-agent consensus {float(f.get('factory_bias') or 0):.2f}"},
            0.8, tags=["factory"], owners=["HYPOTHESIST", "CRITIC"],
        ))
        self.engine.register_rule(inference.Rule(
            "high_volatility_de_risk_rule",
            lambda f: bool(f.get("quant_volatility_elevated")) and float(f.get("factory_bias") or 0) <= -0.2,
            lambda f: {"action": "FLAT", "confidence": 0.55, "regime": "HIGH_VOLATILITY",
                       "rationale": "Volatility expansion with a risk-off sub-agent"},
            1.0, tags=["risk"], owners=["BANKER", "HYPOTHESIST"],
        ))

    # --- pipeline -----------------------------------------------------
    def _pipeline(self, app_state: Dict[str, Any]) -> Dict[str, Any]:
        pipeline = app_state.get("agentPipeline")
        if not pipeline or not isinstance(pipeline, dict) or "symbols" not in pipeline:
            pipeline = agents.default_pipeline()
            app_state["agentPipeline"] = pipeline
        return pipeline

    def cycle(self, symbol: str, now_ms: Optional[int] = None) -> Dict[str, Any]:
        now_ms = now_ms or state.now_ms()
        app_state = state.load()
        exp = app_state.setdefault("experience", experience.default_experience())
        cfg = app_state["harvester"]
        tf = str(cfg.get("timeframe", "1m"))
        bars = db.load_bars(symbol, tf)
        company = self.librarian.get_company(symbol)
        pins = agents.decay_pins(self.librarian.get_company_pins(symbol, 100), now_ms)

        pipeline = self._pipeline(app_state)
        sym = pipeline["symbols"].get(symbol) or agents.default_symbol_state(symbol)
        pipeline["symbols"][symbol] = sym

        # 1) Critic resolves the pending pre-tick hypothesis when a newer bar arrives.
        if sym.get("pendingHypothesis") and sym["pendingHypothesis"].get("status") == "pending" and bars:
            pending = sym["pendingHypothesis"]
            last = bars[-1]
            if pending.get("basisBarTime") is not None and int(last["t"]) > int(pending["basisBarTime"]):
                result = agents.run_critic(pending, last, sym["critic"])
                sym["critic"] = result["calibration"]
                sym["lastResolved"] = result["resolved"]
                sym["pendingHypothesis"] = None
                sym["recentHypotheses"] = [result["resolved"], *sym.get("recentHypotheses", [])][:30]
                actual_move = float(result["resolved"].get("actualMovePct") or 0)
                actual_direction = "up" if actual_move > 0 else ("down" if actual_move < 0 else "flat")
                app_state["experience"] = experience.observe_hypothesis(exp, pending.get("rulesFired") or [], actual_direction, state.now_ms())

        # 2) Tracker gathers evidence for the quant.
        tracker = agents.run_tracker(symbol, bars, pins, company, now_ms)
        sym["tracker"] = tracker

        # 3) Quant analyses the tracker bundle.
        quant = agents.run_quant(tracker, bars, now_ms)
        sym["quant"] = quant

        # 3b) Dynamic agent factory spawns regime specialists, then the
        #     inference engine forward-chains over QUANT/TRACKER premises.
        facts = agents.factory_facts(quant, tracker)
        regime = factory.detect_regime(facts)
        catalog = factory.template_catalog(app_state.get("customAgents") or [])
        available = {template["key"] for template in catalog}
        spawned = [agent for agent in (sym.get("spawnedAgents") or []) if agent.get("template") in available]
        new_agent = factory.spawn_for_regime(regime, facts, now_ms, spawned, catalog)
        if new_agent:
            spawned.append(new_agent)
            spawned = spawned[-factory.MAX_ACTIVE:]
        # The CRITIC hires help of its own when its resolved hypotheses are below
        # a coin flip: a regime specialist the team lacks, or the critic auditor.
        critic_agent = factory.spawn_from_critic(regime, facts, sym.get("critic") or {}, now_ms, spawned, catalog)
        if critic_agent:
            spawned.append(critic_agent)
            spawned = spawned[-factory.MAX_ACTIVE:]
            app_state["criticSpawns"] = [
                *app_state.get("criticSpawns", []),
                {"symbol": symbol, "agent": critic_agent["name"], "regime": regime,
                 "accuracy": (critic_agent.get("critic") or {}).get("directionAccuracy"), "at": now_ms},
            ][-50:]
        sym["spawnedAgents"] = [factory.evaluate(agent, facts) for agent in spawned]
        sym["regime"] = regime
        for rule in self.engine.rules:
            rule.weight = experience.rule_weight(exp, rule.name)
        fired = self.engine.fire(agents.rule_facts(quant, tracker, factory.consensus_bias(sym["spawnedAgents"])))
        lean = inference.resolve_lean(fired)
        sym["rulesFired"] = [entry["rule"] for entry in fired]

        # 4) Hypothesiser forms a hypothesis BEFORE the next live tick.
        if len(bars) >= 2:
            last = bars[-1]
            needs_new = (
                not sym.get("pendingHypothesis")
                or sym["pendingHypothesis"].get("basisBarTime") != int(last["t"])
            )
            if needs_new:
                hyp = agents.run_hypothesiser(quant, bars, sym["critic"], now_ms, lean=lean)
                if hyp:
                    sym["pendingHypothesis"] = hyp

        # 5) Banker acts on the hypothesis with paper capital only.
        if sym.get("pendingHypothesis") and bars:
            self._banker_step(app_state, symbol, sym["pendingHypothesis"], float(bars[-1]["c"]), quant, tracker)

        agents.update_global_critic(pipeline)
        pipeline["updatedAt"] = now_ms
        state.save(app_state)
        return {"quant": quant, "tracker": tracker, "hypothesis": sym.get("pendingHypothesis")}

    def _banker_step(self, app_state: Dict[str, Any], symbol: str, pending: Dict[str, Any], price: float, quant: Dict[str, Any], tracker: Dict[str, Any]) -> None:
        if app_state.get("controls", {}).get("pauseBuys"):
            return
        risk_tolerance = experience.user_risk(app_state.get("controls")) * experience.banker_risk_multiplier(app_state.get("experience") or {})
        banker = app_state.setdefault("banker", {"capital": 100000.0, "open": {}, "history": []})
        agent_state = app_state.setdefault("agents", _exp_default())

        direction = "BULLISH" if pending.get("direction") == "up" else ("BEARISH" if pending.get("direction") == "down" else "NEUTRAL")
        hyp_for_banker = {
            "ticker": symbol, "symbol": symbol, "direction": direction,
            "confidence": float(pending.get("confidence", 0.5)),
            "expected_move_pct": abs(float(pending.get("expectedMovePct", 0.5))),
            "volatility": max(0.005, abs(float(pending.get("expectedMovePct", 1))) / 100),
            "tracker_sentiment": float(tracker["facts"].get("sentiment") or 0),
            "tracker_authenticity": 0.8,
            "pinAgeMs": min([int(p.get("ageMs") or 0) for p in agents.decay_pins(self.librarian.get_company_pins(symbol, 20), state.now_ms())], default=None),
            "madeAt": pending.get("madeAt", state.now_ms()),
        }
        already_open = any(t.get("ticker") == symbol for t in banker.get("open", {}).values())
        if not already_open:
            trade = agents.banker_decide(hyp_for_banker, price, float(banker.get("capital", 100000.0)), risk_tolerance, {})
            if trade:
                trade["confidence"] *= float(agent_state.get("BANKER", 1.0))
                banker.setdefault("open", {})[trade["trade_id"]] = trade
                banker["capital"] = max(0.0, float(banker["capital"]) - float(trade["allocated_capital"]))
                banker.setdefault("history", []).append(trade)

        # Close trades that hit stop loss / take profit.
        for trade_id, trade in list(banker.get("open", {}).items()):
            if trade.get("ticker") != symbol:
                continue
            should_close = (
                (trade["action"] == "BUY" and (price <= trade["stop_loss"] or price >= trade["target_price"]))
                or (trade["action"] == "SELL" and (price >= trade["stop_loss"] or price <= trade["target_price"]))
            )
            if not should_close:
                continue
            closed = agents.close_trade(trade, price)
            banker["open"].pop(trade_id, None)
            banker["capital"] = float(banker["capital"]) + max(0.0, float(trade["allocated_capital"]) + float(closed["pnl"]))
            history = banker.setdefault("history", [])
            for idx, item in enumerate(history):
                if item.get("trade_id") == trade_id:
                    history[idx] = closed
            self._critique(app_state, closed)

    def _critique(self, app_state: Dict[str, Any], closed: Dict[str, Any]) -> None:
        agent_state = app_state.setdefault("agents", _exp_default())
        pnl = float(closed.get("pnl", 0.0))
        if pnl >= 0:
            agent_state["HYPOTHESIST"] = min(1.5, float(agent_state.get("HYPOTHESIST", 1.0)) + 0.02)
            agent_state["BANKER"] = min(1.5, float(agent_state.get("BANKER", 1.0)) + 0.01)
            return
        hyp = closed.get("hypothesis") or {}
        banker_capital = float(app_state.get("banker", {}).get("capital", 100000.0))
        user_max_risk = experience.user_risk(app_state.get("controls"))
        goal = f"HypothesisFailed({closed.get('trade_id')})"
        findings = self.engine.backward_chain(goal, {
            "trade_id": closed.get("trade_id"),
            "quant_volatility": float(hyp.get("volatility", 0.02) or 0.02),
            "expected_move_pct": float(hyp.get("expected_move_pct", 1.0) or 1.0),
            "loss_pct": float(closed.get("pnl_pct", 0.0)),
            "tracker_sentiment": float(hyp.get("tracker_sentiment", 0.0) or 0.0),
            "tracker_pin_age_ms": hyp.get("pinAgeMs"),
            "hypothesis_direction": hyp.get("direction", "NEUTRAL"),
            "hypothesis_confidence": float(hyp.get("confidence") or 0.0),
            "banker_allocation_pct": float(closed.get("allocated_capital", 1000)) / (banker_capital + 1.0),
            "user_max_risk_pct": user_max_risk,
        })
        app_state.setdefault("critiques", []).append({
            "trade_id": closed.get("trade_id"), "ticker": closed.get("ticker"), "goal": goal,
            "loss": pnl, "loss_pct": closed.get("pnl_pct"), "findings": findings,
            "timestamp": state.now_ms(),
        })
        for finding in findings:
            target = finding.get("penalize_agent")
            adjustment = float(finding.get("recommended_weight_adjustment", 0.0))
            if target in ("QUANT", "HYPOTHESIST", "BANKER"):
                agent_state[target] = max(0.4, float(agent_state.get(target, 1.0)) + adjustment)
        app_state["experience"] = experience.observe_trade(
            app_state.get("experience") or experience.default_experience(), pnl, findings, state.now_ms(),
        )

    # --- snapshot -----------------------------------------------------
    def snapshot(self, focus: Optional[str] = None, connected: Optional[Dict[str, Any]] = None, screener_stats: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        app_state = state.load()
        cfg = app_state["harvester"]
        pipeline = self._pipeline(app_state)
        now_ms = state.now_ms()
        symbols = list(cfg.get("symbols") or [])
        tf = str(cfg.get("timeframe", "1m"))
        bars_by_symbol = {s: db.load_bars(s, tf) for s in symbols}
        all_pins = agents.decay_pins(self.librarian.get_all_pins(200), now_ms)
        active_pins = sorted([p for p in all_pins if float(p.get("weight", 1)) >= 0.01], key=lambda p: float(p.get("weight", 0)), reverse=True)

        markets = []
        rsi_by_symbol = {s: tools.rsi([b["c"] for b in series], 14) or 50 for s, series in bars_by_symbol.items()}
        for symbol in symbols:
            series = bars_by_symbol.get(symbol, [])
            last = series[-1] if series else None
            prev = series[-2] if len(series) > 1 else None
            change = ((last["c"] - prev["c"]) / prev["c"] * 100) if last and prev and prev["c"] else 0.0
            anomaly = tools.detect_anomaly(series[-30:])["signal"] if len(series) >= 10 else "NORMAL_VARIATION"
            markets.append({"symbol": symbol, "price": last["c"] if last else 0, "changePct": round(change, 4), "bars": len(series), "anomaly": anomaly})

        focus_symbol = focus if focus in symbols else (symbols[0] if symbols else "AAPL")
        focus_bars = (bars_by_symbol.get(focus_symbol) or [])[-120:]
        focus_pins = [p for p in active_pins if p.get("ticker") == focus_symbol]
        company = self.librarian.get_company(focus_symbol) or {"ticker": focus_symbol, "ownership": [], "affiliations": [], "updatedAt": 0}
        weights = (app_state.get("weights") or {}).get("global") or copy.deepcopy(inference.DEFAULT_WEIGHTS)
        ownership_bias = agents._institutional_pct(company)
        fwd = inference.forward_chain(focus_bars, focus_pins, ownership_bias, weights)
        sentiment = agents.aggregate_sentiment(focus_pins)
        regime = "RISK_ON_BOOM" if fwd["verdict"]["bias"] > 0.2 else ("RISK_OFF_CONTAGION" if fwd["verdict"]["bias"] < -0.2 else "NEUTRAL")

        return {
            "generatedAt": now_ms,
            "controls": app_state.get("controls", {"paused": False, "pauseBuys": False}),
            "config": redact_config(cfg),
            "markets": markets,
            "pins": active_pins[:20],
            "read": {
                "regime": regime,
                "markets": [{"symbol": m["symbol"], "changePct": m["changePct"], "rsi": rsi_by_symbol[m["symbol"]], "anomaly": {"signal": m["anomaly"]}} for m in markets],
                "pins": active_pins[:20],
                "inferences": [
                    {"inferredFact": p["rationale"], "bias": "bullish" if p["bias"] > 0 else ("bearish" if p["bias"] < 0 else "neutral"),
                     "salience": p["conviction"], "nextAction": "consider long" if p["bias"] > 0 else ("consider hedge" if p["bias"] < 0 else "hold"),
                     "triggeredByRule": p["agent"]}
                    for p in fwd["proposals"]
                ],
                "proposals": fwd["proposals"],
                "verdict": fwd["verdict"],
                "nextMove": {"move": fwd["prediction"]["move"], "probability": fwd["prediction"]["probability"],
                             "rationale": fwd["prediction"]["rationale"], "factsAvailable": bool(focus_bars),
                             "candidates": [fwd["prediction"]]},
                "company": {"ticker": focus_symbol, "ownership": company.get("ownership") or [],
                            "affiliations": company.get("affiliations") or [], "sentimentScore": sentiment,
                            "institutionalPct": ownership_bias,
                            "factsAvailable": bool(company.get("ownership") or company.get("affiliations"))},
                "screened": {"rejectedBars": 0, "rejectedPins": sum((screener_stats or {}).get("rejected", {}).values()) if screener_stats else 0,
                             "barReasons": {}, "pinReasons": (screener_stats or {}).get("rejected", {})},
            },
            "screenerStats": screener_stats or {"accepted": 0, "rejected": {}},
            "learning": {"weights": weights, "brier": (weights.get("brierSum", 0) / weights.get("samples")) if weights.get("samples") else None},
            "connected": connected or {"stream": False, "lastPollAt": None, "errors": []},
            "agentPipeline": pipeline,
            "banker": {"capital": app_state.get("banker", {}).get("capital"),
                       "open": list(app_state.get("banker", {}).get("open", {}).values()),
                       "history": [t for t in app_state.get("banker", {}).get("history", []) if t.get("status") == "CLOSED"][-20:]},
            "agents": app_state.get("agents", _exp_default()),
            "experience": experience.summary(app_state.get("experience") or {}),
            "critiques": app_state.get("critiques", [])[-10:],
            "recentEvents": self.bus.get_recent_events(25),
        }

    # --- agents: factory + experience ---------------------------------
    def factory_status(self) -> Dict[str, Any]:
        app_state = state.load()
        pipeline = self._pipeline(app_state)
        return {
            "templates": factory.template_catalog(app_state.get("customAgents") or []),
            "regimes": factory.REGIMES,
            "maxActivePerBot": factory.MAX_ACTIVE,
            "customAgents": app_state.get("customAgents") or [],
            "criticSpawns": app_state.get("criticSpawns") or [],
            "spawned": [
                {"symbol": symbol, "regime": sym.get("regime"),
                 "critic": (sym.get("critic") or {}).get("directionAccuracy"),
                 "agents": sym.get("spawnedAgents") or []}
                for symbol, sym in (pipeline.get("symbols") or {}).items()
            ],
        }

    def experience_status(self) -> Dict[str, Any]:
        return experience.summary(state.load().get("experience") or {})

    # --- learning -----------------------------------------------------
    def run_backward_learning(self) -> Dict[str, Any]:
        app_state = state.load()
        cfg = app_state["harvester"]
        tf = str(cfg.get("timeframe", "1m"))
        all_pins = agents.decay_pins(self.librarian.get_all_pins(200), state.now_ms())
        weights = (app_state.get("weights") or {}).get("global") or copy.deepcopy(inference.DEFAULT_WEIGHTS)
        for symbol in cfg.get("symbols") or []:
            series = db.load_bars(symbol, tf)
            if len(series) < 10:
                continue
            company = self.librarian.get_company(symbol)
            ownership = agents._institutional_pct(company)
            for i in range(8, len(series) - 1):
                window = series[: i + 1]
                now = int(series[i]["t"])
                pins = agents.decay_pins([p for p in all_pins if p.get("ticker") == symbol], now)
                fwd = inference.forward_chain(window, pins, ownership, weights)
                realized = ((series[i + 1]["c"] - series[i]["c"]) / series[i]["c"]) * 100 if series[i]["c"] else 0.0
                weights = inference.backward_update(weights, {
                    "predictedUpProb": fwd["prediction"]["probability"],
                    "realizedReturnPct": realized,
                    "contributing": [p["agent"] for p in fwd["proposals"] if p["conviction"] > 0.2],
                })
        app_state.setdefault("weights", {})["global"] = weights
        state.save(app_state)
        brier = weights.get("brierSum", 0) / weights.get("samples") if weights.get("samples") else None
        return {"weights": weights, "brier": brier}

    # --- backtests / optimizer ---------------------------------------
    def backtest(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        app_state = state.load()
        cfg = app_state["harvester"]
        symbol = payload.get("symbol") or (cfg.get("symbols") or ["AAPL"])[0]
        timeframe = payload.get("timeframe") or cfg.get("timeframe", "1m")
        strategy_key = payload.get("strategyKey") or "momentum"
        rules = payload.get("rules") if isinstance(payload.get("rules"), dict) else None
        strategy_name = str(rules.get("name")) if rules else strategy_key
        params = payload.get("params") or {}
        bars = db.load_bars(symbol, timeframe) or db.load_bars(symbol, cfg.get("timeframe", "1m"))
        return engine.run_backtest(
            bars, symbol, timeframe, "custom" if rules else strategy_key,
            strategy_name, params, float(payload.get("capital", 10000) or 10000),
            int(payload.get("days", 30) or 30), rules,
        )
