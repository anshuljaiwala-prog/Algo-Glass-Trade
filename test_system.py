"""Backend core tests: Librarian semantics, Screener gate, inference, agents,
paper Banker, custom-rules DSL, backtest/optimizer shapes, plugin discovery and
the pluggable UI/UX shell manager (including its HTTP surface)."""
from __future__ import annotations

import asyncio
import os
import shutil
import tempfile
import textwrap
import unittest

DB_FILE = os.path.join(tempfile.mkdtemp(prefix="htf-backend-"), "test.db")
os.environ["HTF_DB_PATH"] = DB_FILE

from fastapi.testclient import TestClient  # noqa: E402

from environment.environment import Environment  # noqa: E402
from environment import state  # noqa: E402
from environment.event_bus import EventBus  # noqa: E402
from environment.plugin_manager import PluginManager  # noqa: E402
from hangar.agents import core_agents as agents  # noqa: E402
from hangar.agents import experience as agent_experience  # noqa: E402
from hangar.agents import factory as agent_factory  # noqa: E402
from hangar.hangar import Hangar  # noqa: E402
from knowledgebase import db  # noqa: E402
from hangar import engine  # noqa: E402
from hangar import inference_engine as inference  # noqa: E402
from knowledgebase import librarian  # noqa: E402
from harvester import screener  # noqa: E402
from harvester.apis import alpaca_stream  # noqa: E402
from hangar.toolbox import toolbox as tools  # noqa: E402
from hangar.toolbox.tools import uploaded as uploaded_tools  # noqa: E402
from web.shell_manager import ShellManager  # noqa: E402


def bars_from_closes(closes, start=1_700_000_000_000, step=60_000, symbol="AAPL"):
    out = []
    for i, close in enumerate(closes):
        out.append({
            "symbol": symbol, "tf": "1m", "t": start + i * step,
            "o": close, "h": close * 1.01, "l": close * 0.99, "c": close, "v": 1000 + i,
            "source": "test",
        })
    return out


class LibrarianTests(unittest.TestCase):
    def setUp(self):
        libr = librarian.Librarian()
        db.execute("DELETE FROM companies")
        db.execute("DELETE FROM news_pins")
        self.libr = libr

    def test_authenticity_arbitration(self):
        async def run():
            ok_high = await self.libr.update_company("AAPL", "Apple", "Tech", [], [], 0.9)
            ok_low = await self.libr.update_company("AAPL", "Wrong", "Tech", [], [], 0.2)
            return ok_high, ok_low
        high, low = asyncio.run(run())
        self.assertTrue(high)
        self.assertFalse(low)
        self.assertEqual(self.libr.get_company("AAPL")["name"], "Apple")

    def test_news_dedup_and_upgrade(self):
        async def run():
            first = await self.libr.pin_news("AAPL", "Earnings beat", "strong quarter", "reuters", 0.9, 0.5)
            dup = await self.libr.pin_news("AAPL", "Earnings beat", "strong quarter", "seeking_alpha", 0.6, 0.5)
            upgraded = await self.libr.pin_news("AAPL", "Earnings beat", "strong quarter", "sec_edgar", 1.0, 0.6)
            return first, dup, upgraded
        first, dup, upgraded = asyncio.run(run())
        self.assertIsNotNone(first)
        self.assertIsNone(dup)
        self.assertEqual(first, upgraded)
        pins = self.libr.get_all_pins()
        self.assertEqual(len(pins), 1)
        self.assertAlmostEqual(pins[0]["authenticity"], 1.0, places=4)


class ScreenerTests(unittest.TestCase):
    def test_authenticity_tiers(self):
        s = screener.Screener()
        self.assertEqual(s.calculate_authenticity("SEC EDGAR"), 1.0)
        self.assertAlmostEqual(s.calculate_authenticity("finnhub"), 0.85)
        self.assertEqual(s.calculate_authenticity("unknown blog"), 0.5)

    def test_jaccard_dedup_and_token_bucket(self):
        s = screener.Screener()
        self.assertTrue(s.screen_event({"id": "1", "ticker": "AAPL", "title": "Apple beats earnings guidance", "confidence": 0.9}))
        self.assertFalse(s.screen_event({"id": "2", "ticker": "AAPL", "title": "Apple beats earnings guidance", "confidence": 0.9}))
        self.assertGreaterEqual(s.stats()["rejected"].get("duplicate", 0), 1)

    def test_sentiment_and_impact(self):
        s = screener.Screener()
        out = s.screen_news_payload({"ticker": "aapl", "title": "Company warns of lawsuit and decline", "source": "reuters"})
        self.assertEqual(out["ticker"], "AAPL")
        self.assertLess(out["sentiment_score"], 0)
        self.assertEqual(out["impact_level"], "CRITICAL")


class InferenceTests(unittest.TestCase):
    def test_forward_and_backward(self):
        bars = bars_from_closes([100 + i * 0.4 for i in range(60)])
        fwd = inference.forward_chain(bars, [], 0.0, None)
        self.assertEqual(len(fwd["proposals"]), 4)
        self.assertIn("bias", fwd["verdict"])
        self.assertIn("probability", fwd["prediction"])
        nxt = inference.backward_update(inference.DEFAULT_WEIGHTS, {
            "predictedUpProb": 0.7, "realizedReturnPct": 1.0, "contributing": ["news"],
        })
        self.assertEqual(nxt["samples"], 1)
        self.assertGreater(nxt["news"], inference.DEFAULT_WEIGHTS["news"])

    def test_engine_backward_findings(self):
        eng = inference.InferenceEngine()
        findings = eng.backward_chain("TRADE_LOSS", {
            "quant_volatility": 0.2, "expected_move_pct": 1.0, "loss_pct": -3.0,
            "tracker_sentiment": -0.5, "hypothesis_direction": "BULLISH",
            "banker_allocation_pct": 0.3, "user_max_risk_pct": 0.05,
        })
        causes = {f["cause"] for f in findings}
        self.assertIn("UNDERESTIMATED_QUANT_VOLATILITY", causes)
        self.assertIn("NEWS_SENTIMENT_CONTRADICTION", causes)
        self.assertIn("EXCESSIVE_BANKER_POSITION_SIZING", causes)


class AgentLifecycleTests(unittest.TestCase):
    def test_pretick_hypothesis_then_critic_resolution(self):
        bars = bars_from_closes([100 + i * 0.5 for i in range(40)])
        report = agents.run_tracker("AAPL", bars, [], None, 1_700_000_000_000)
        quant = agents.run_quant(report, bars, 1_700_000_000_000)
        cal = agents.default_calibration()
        hyp = agents.run_hypothesiser(quant, bars, cal, 1_700_000_000_000)
        self.assertIsNotNone(hyp)
        self.assertEqual(hyp["status"], "pending")
        self.assertEqual(hyp["basisBarTime"], bars[-1]["t"])
        next_bar = {**bars[-1], "t": bars[-1]["t"] + 60_000, "c": bars[-1]["c"] * 1.01}
        result = agents.run_critic(hyp, next_bar, cal)
        self.assertEqual(result["resolved"]["status"], "resolved")
        self.assertEqual(result["calibration"]["samples"], 1)
        self.assertGreaterEqual(len(result["calibration"]["history"]), 1)

    def test_banker_is_paper_only(self):
        hyp = {"symbol": "AAPL", "direction": "BULLISH", "confidence": 0.8,
               "expected_move_pct": 1.2, "volatility": 0.01, "madeAt": 1_700_000_000_000,
               "tracker_sentiment": 0.5}
        trade = agents.banker_decide(hyp, 100.0, 100000.0, 0.05, {})
        self.assertIsNotNone(trade)
        self.assertTrue(trade["paper"])
        self.assertEqual(trade["action"], "BUY")
        self.assertGreater(trade["shares"], 0)

    def test_flat_hypothesis_does_not_trade(self):
        hyp = {"symbol": "AAPL", "direction": "NEUTRAL", "confidence": 0.9,
               "expected_move_pct": 1.0, "volatility": 0.01, "madeAt": 1, "tracker_sentiment": 0}
        self.assertIsNone(agents.banker_decide(hyp, 100.0, 100000.0, 0.05, {}))


class EngineTests(unittest.TestCase):
    def test_custom_rules_dsl_executes(self):
        bars = bars_from_closes([100 + (i % 7) for i in range(80)])
        rules = {"name": "Test", "entry": [{"metric": "rsi", "n": 14, "op": "<", "value": 45}],
                 "entryLogic": "all", "exit": [{"metric": "rsi", "n": 14, "op": ">", "value": 60}],
                 "exitLogic": "any", "stopLossPct": 2, "takeProfitPct": 4}
        signal = tools.rules_signal(rules, bars, 40)
        self.assertIn("entry", signal)
        self.assertIn("exit", signal)

    def test_backtest_shape(self):
        bars = bars_from_closes([100 + i * 0.3 for i in range(120)])
        res = engine.run_backtest(bars, "AAPL", "1m", "momentum", "Momentum Follower",
                                  {"lookback": 14, "threshold": 0.5}, 10000, 30, None)
        bt = res["backtest"]
        for key in ("totalReturn", "maxDrawdown", "sharpe", "winRate", "trades", "finalEquity"):
            self.assertIn(key, bt["metrics"])
        self.assertIsInstance(bt["curve"], list)

    def test_optimizer_shape(self):
        bars = bars_from_closes([100 + (i % 9) * 0.4 for i in range(160)])
        out = engine.optimize(bars, "AAPL", "1m", "momentum", "Momentum Follower",
                              {"lookback": 14}, [{"key": "threshold", "from": 0.5, "to": 2.0, "steps": 3}],
                              "sharpe", None, "Test", 365)
        self.assertIn("bestIndex", out)
        self.assertIn("runs", out)
        self.assertIn("knobs", out)
        self.assertIn("source", out)
        self.assertIn("metrics", out["best"])


class _StubBus:
    def __init__(self):
        self.subscriptions = []

    def subscribe(self, event_type, handler):
        self.subscriptions.append((event_type, handler))


class _StubEnvironment:
    """Minimal Environment stand-in: plugins only need `bus` and a probe list."""

    def __init__(self):
        self.bus = _StubBus()
        self.loaded = []


class PluginManagerTests(unittest.TestCase):
    GOOD_PLUGIN = """
        from environment.plugin_manager import PluginBase

        class ProbePlugin(PluginBase):
            name = "probe"
            version = "2.3.0"
            description = "Probe plugin used by the backend suite"

            def on_load(self):
                self.env.loaded.append(self.name)
                self.env.bus.subscribe("probe:event", self.on_event)

            def on_event(self, event):
                pass
    """

    def setUp(self):
        self.plugins_dir = tempfile.mkdtemp(prefix="htf-plugins-")
        self.env = _StubEnvironment()

    def tearDown(self):
        shutil.rmtree(self.plugins_dir, ignore_errors=True)

    def _write(self, name: str, source: str) -> str:
        path = os.path.join(self.plugins_dir, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(source)
        return path

    def test_discovers_plugin_and_runs_on_load(self):
        self._write("probe.py", textwrap.dedent(self.GOOD_PLUGIN))
        manager = PluginManager(self.plugins_dir, self.env)
        manager.discover_and_load()

        plugins = manager.list_plugins()
        self.assertEqual([p["name"] for p in plugins], ["probe"])
        self.assertEqual(plugins[0]["version"], "2.3.0")
        self.assertEqual(plugins[0]["description"], "Probe plugin used by the backend suite")
        self.assertEqual(self.env.loaded, ["probe"])
        self.assertEqual(len(self.env.bus.subscriptions), 1)
        self.assertEqual(self.env.bus.subscriptions[0][0], "probe:event")

    def test_ignores_dunder_files_and_plain_modules(self):
        self._write("__init__.py", "")
        self._write("helpers.py", "VALUE = 1\n")
        self._write("notes.txt", "not python")
        manager = PluginManager(self.plugins_dir, self.env)
        manager.discover_and_load()
        self.assertEqual(manager.list_plugins(), [])

    def test_broken_plugin_does_not_block_others(self):
        self._write("broken.py", "raise RuntimeError('boom')\n")
        self._write("good.py", textwrap.dedent(self.GOOD_PLUGIN))
        manager = PluginManager(self.plugins_dir, self.env)
        manager.discover_and_load()
        self.assertEqual([p["name"] for p in manager.list_plugins()], ["probe"])

    def test_missing_directory_is_created(self):
        target = os.path.join(self.plugins_dir, "missing")
        manager = PluginManager(target, self.env)
        manager.discover_and_load()
        self.assertTrue(os.path.isdir(target))
        self.assertEqual(manager.list_plugins(), [])

    def test_environment_loads_bundled_plugin(self):
        env = Environment(load_plugins=True)
        names = {p["name"] for p in env.plugin_manager.list_plugins()}
        self.assertIn("risk_sentinel", names)
        plugin = env.plugin_manager.plugins["risk_sentinel"]
        handlers = env.bus._subscribers.get("market:quote", [])
        self.assertTrue(any(getattr(h, "__self__", None) is plugin for h in handlers))


class ShellManagerTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="htf-shells-")
        self.shells_dir = os.path.join(self.root, "shells")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def _html_shell(self, base: str, name: str, body: str) -> str:
        folder = os.path.join(base, name)
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "index.html"), "w", encoding="utf-8") as handle:
            handle.write(body)
        return folder

    def test_discovers_only_directories_with_index_html(self):
        self._html_shell(self.shells_dir, "alpha", "<html>alpha shell</html>")
        os.makedirs(os.path.join(self.shells_dir, "no-index"))
        with open(os.path.join(self.shells_dir, "readme.txt"), "w", encoding="utf-8") as handle:
            handle.write("not a shell")

        manager = ShellManager(self.shells_dir, active_shell="alpha")
        self.assertEqual(manager.available_shells(), ["alpha"])
        self.assertEqual(manager.active_index_path(), os.path.join(self.shells_dir, "alpha", "index.html"))

    def test_registers_static_spa_shell_ahead_of_html_shells(self):
        self._html_shell(self.shells_dir, "alpha", "alpha")
        dist = self._html_shell(self.root, "dist", "<html>spa shell</html>")
        manager = ShellManager(self.shells_dir, active_shell="default")

        self.assertTrue(manager.register_static_shell("htf", dist))
        self.assertFalse(manager.register_static_shell("ghost", os.path.join(self.root, "absent")))
        self.assertEqual(manager.available_shells(), ["htf", "alpha"])
        self.assertTrue(manager.set_active_shell("htf"))
        self.assertEqual(manager.active_static_dir(), dist)
        self.assertEqual(manager.active_index_path(), os.path.join(dist, "index.html"))

    def test_switching_rejects_unknown_shells(self):
        self._html_shell(self.shells_dir, "alpha", "alpha")
        self._html_shell(self.shells_dir, "beta", "beta")
        manager = ShellManager(self.shells_dir, active_shell="alpha")

        self.assertTrue(manager.set_active_shell("beta"))
        self.assertEqual(manager.active_shell_name, "beta")
        self.assertFalse(manager.set_active_shell("does-not-exist"))
        self.assertEqual(manager.active_shell_name, "beta")

    def test_render_falls_back_to_first_available_shell(self):
        self._html_shell(self.shells_dir, "alpha", "<html>alpha shell</html>")
        manager = ShellManager(self.shells_dir, active_shell="stale")

        response = manager.render_active_shell()
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"alpha shell", response.body)
        self.assertEqual(manager.active_shell_name, "alpha")

    def test_render_rediscovers_shells_added_at_runtime(self):
        late_dir = os.path.join(self.root, "late")
        manager = ShellManager(late_dir, active_shell="late-shell")
        self.assertEqual(manager.available_shells(), [])

        self._html_shell(late_dir, "late-shell", "<html>late shell</html>")
        response = manager.render_active_shell()
        self.assertIn(b"late shell", response.body)
        self.assertEqual(manager.active_shell_name, "late-shell")

    def test_render_without_shells_is_404(self):
        manager = ShellManager(self.shells_dir, active_shell="none")
        response = manager.render_active_shell()
        self.assertEqual(response.status_code, 404)
        self.assertIn(b"No UI/UX shells", response.body)


class ShellApiTests(unittest.TestCase):
    def setUp(self):
        from web import server as web_server

        self.server = web_server
        self.client = TestClient(web_server.app)
        self.original_active = web_server.shell_manager.active_shell_name
        self.root = tempfile.mkdtemp(prefix="htf-api-shells-")
        folder = os.path.join(self.root, "api-probe")
        os.makedirs(folder)
        with open(os.path.join(folder, "index.html"), "w", encoding="utf-8") as handle:
            handle.write("<html><body>api probe shell</body></html>")
        self.assertTrue(web_server.shell_manager.register_static_shell("api-probe", folder))

    def tearDown(self):
        manager = self.server.shell_manager
        manager.static_shells.pop("api-probe", None)
        available = manager.available_shells()
        if self.original_active in available:
            manager.set_active_shell(self.original_active)
        elif available:
            manager.set_active_shell(available[0])
        shutil.rmtree(self.root, ignore_errors=True)

    def test_api_shells_reports_active_and_available(self):
        response = self.client.get("/api/shells")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["active"], self.original_active)
        self.assertIn("api-probe", payload["available"])

    def test_api_switch_serves_the_selected_shell(self):
        switched = self.client.post("/api/shell/switch", params={"name": "api-probe"})
        self.assertEqual(switched.status_code, 200)
        self.assertEqual(switched.json(), {"status": "success", "active_shell": "api-probe"})

        root = self.client.get("/")
        self.assertEqual(root.status_code, 200)
        self.assertIn("api probe shell", root.text)
        spa = self.client.get("/bots")
        self.assertIn("api probe shell", spa.text)

    def test_api_switch_rejects_unknown_shell(self):
        self.client.post("/api/shell/switch", params={"name": "api-probe"})
        response = self.client.post("/api/shell/switch", params={"name": "does-not-exist"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "failed", "active_shell": "api-probe"})


class ProductionRuleTests(unittest.TestCase):
    def setUp(self):
        self.hangar = Hangar(librarian.Librarian(), EventBus())

    @staticmethod
    def _evidence(score=-45.0, sentiment=-0.4, pins=3):
        quant = {"symbol": "AAPL", "positionScore": score, "stance": "bearish", "confidence": 0.7}
        tracker = {"facts": {
            "sentiment": sentiment, "pinCount": pins, "change1Pct": -0.6, "rsi14": 38,
            "volatilityPct": 1.4, "institutionalPct": 0.0, "anomaly": "NORMAL_VARIATION",
        }}
        return quant, tracker

    def test_short_rule_fires_from_quant_and_tracker(self):
        quant, tracker = self._evidence()
        fired = self.hangar.engine.fire(agents.rule_facts(quant, tracker))
        self.assertIn("quant_tracker_short_rule", [entry["rule"] for entry in fired])
        lean = inference.resolve_lean(fired)
        self.assertEqual(lean["action"], "SHORT")
        self.assertEqual(lean["direction"], "down")
        self.assertAlmostEqual(lean["confidence"], 0.82, places=3)
        self.assertIn("QUANT", fired[0]["owners"])

    def test_no_lean_without_a_rule_firing(self):
        quant = {"symbol": "AAPL", "positionScore": 2.0, "stance": "neutral", "confidence": 0.4}
        tracker = {"facts": {
            "sentiment": 0.02, "pinCount": 0, "change1Pct": 0.05, "rsi14": 50,
            "volatilityPct": 1.0, "anomaly": "NORMAL_VARIATION",
        }}
        fired = self.hangar.engine.fire(agents.rule_facts(quant, tracker))
        self.assertIsNone(inference.resolve_lean(fired))

    def test_learned_rule_weight_softens_the_lean(self):
        quant, tracker = self._evidence()
        fired = self.hangar.engine.fire(agents.rule_facts(quant, tracker))
        for entry in fired:
            entry["weight"] = 0.7
        lean = inference.resolve_lean(fired)
        self.assertLess(lean["confidence"], 0.82)

    def test_hypothesis_uses_the_rule_lean(self):
        bars = bars_from_closes([100 + i * 0.5 for i in range(40)])
        report = agents.run_tracker("AAPL", bars, [], None, 1_700_000_000_000)
        quant = agents.run_quant(report, bars, 1_700_000_000_000)
        lean = {"direction": "down", "confidence": 0.82, "rules": ["quant_tracker_short_rule"],
                "firings": [{"rule": "quant_tracker_short_rule", "action": "SHORT", "confidence": 0.82,
                             "weight": 1.0, "owners": ["QUANT"]}]}
        hyp = agents.run_hypothesiser(quant, bars, agents.default_calibration(), 1_700_000_000_000, lean=lean)
        self.assertEqual(hyp["direction"], "down")
        self.assertLess(hyp["expectedMovePct"], 0)
        self.assertGreaterEqual(hyp["confidence"], 0.6)
        self.assertEqual(hyp["rulesFired"][0]["rule"], "quant_tracker_short_rule")
        self.assertIn("quant_tracker_short_rule", hyp["rationale"])


class CausalBackwardChainTests(unittest.TestCase):
    FACTS = {
        "quant_volatility": 0.2, "expected_move_pct": 1.0, "loss_pct": -3.0,
        "tracker_sentiment": -0.5, "hypothesis_direction": "BULLISH",
        "banker_allocation_pct": 0.3, "user_max_risk_pct": 0.05,
    }

    def test_goal_walk_reports_every_premise_with_a_path(self):
        engine = inference.InferenceEngine()
        goal = "HypothesisFailed(trd_AAPL_1)"
        trace = engine.backward_trace(goal, self.FACTS)
        premises = [node["premise"] for node in trace]
        self.assertIn("quant_volatility_miscalculated", premises)
        self.assertIn("banker_risk_limit_violated", premises)
        self.assertTrue(all(node["goal"] == goal for node in trace))
        passed = [node["premise"] for node in trace if node["passed"]]
        self.assertIn("quant_volatility_miscalculated", passed)

        findings = engine.backward_chain(goal, self.FACTS)
        for finding in findings:
            self.assertEqual(finding["goal"], goal)
            self.assertEqual(finding["path"][0], goal)
            self.assertIn(finding["premise"], premises)

    def test_stale_news_and_overconfidence_are_causes(self):
        engine = inference.InferenceEngine()
        causes = {f["cause"] for f in engine.backward_chain("HypothesisFailed(trd_2)", {
            "tracker_pin_age_ms": 8 * 3600 * 1000,
            "hypothesis_confidence": 0.95,
            "loss_pct": -1.2,
        })}
        self.assertIn("STALE_TRACKER_NEWS", causes)
        self.assertIn("OVERCONFIDENT_HYPOTHESIS", causes)

    def test_clean_loss_still_reports_no_violation(self):
        engine = inference.InferenceEngine()
        findings = engine.backward_chain("HypothesisFailed(trd_3)", {"loss_pct": -0.1})
        self.assertEqual([f["cause"] for f in findings], ["MARKET_BLACK_SWAN_NOISE"])


class ExperienceCalibrationTests(unittest.TestCase):
    FIRED = [{"rule": "quant_tracker_short_rule", "action": "SHORT", "confidence": 0.82,
              "owners": ["QUANT", "TRACKER"]}]

    def test_rule_and_agent_accuracy_follow_outcomes(self):
        exp = agent_experience.default_experience()
        exp = agent_experience.observe_hypothesis(exp, self.FIRED, "down", 1)
        self.assertEqual(exp["rules"]["quant_tracker_short_rule"]["accuracy"], 1.0)
        self.assertEqual(exp["agents"]["QUANT"]["accuracy"], 1.0)
        self.assertGreater(exp["agents"]["QUANT"]["weight"], 1.0)

        exp = agent_experience.observe_hypothesis(exp, self.FIRED, "up", 2)
        exp = agent_experience.observe_hypothesis(exp, self.FIRED, "up", 3)
        self.assertLess(exp["rules"]["quant_tracker_short_rule"]["weight"], 1.0)
        self.assertLess(exp["agents"]["TRACKER"]["weight"], 1.0)
        self.assertEqual(agent_experience.rule_weight(exp, "quant_tracker_short_rule"),
                         exp["rules"]["quant_tracker_short_rule"]["weight"])

    def test_trade_outcomes_move_the_banker_multiplier(self):
        findings = [{"penalize_agent": "BANKER", "recommended_weight_adjustment": -0.25}]
        lost = agent_experience.observe_trade(agent_experience.default_experience(), -120.0, findings, 1)
        self.assertLess(lost["bankerRiskMultiplier"], 1.0)
        self.assertLess(lost["agents"]["BANKER"]["weight"], 1.0)
        won = agent_experience.observe_trade(agent_experience.default_experience(), 50.0, [], 1)
        self.assertGreater(won["bankerRiskMultiplier"], 1.0)
        self.assertEqual(agent_experience.summary(won)["winRate"], 1.0)

    def test_summary_tolerates_old_state(self):
        summary = agent_experience.summary({"bankerRiskMultiplier": 1.2})
        self.assertEqual(summary["bankerRiskMultiplier"], 1.2)
        self.assertIn("QUANT", summary["agents"])
        self.assertEqual(summary["rules"], [])


class DynamicAgentFactoryTests(unittest.TestCase):
    def test_regime_detection(self):
        self.assertEqual(agent_factory.detect_regime({"anomaly": "CRASH_TRIGGER"}), "CRASH")
        self.assertEqual(agent_factory.detect_regime({"change1Pct": -2.5}), "CRASH")
        self.assertEqual(agent_factory.detect_regime({"anomaly": "LIQUIDITY_VACUUM"}), "LIQUIDITY_STRESS")
        self.assertEqual(agent_factory.detect_regime({"volatilityPct": 3.2}), "HIGH_VOLATILITY")
        self.assertEqual(agent_factory.detect_regime({"sentiment": -0.6, "pinCount": 2}), "NEWS_SHOCK")
        self.assertEqual(agent_factory.detect_regime({"momentum": 0}), "RANGE")

    def test_spawned_agent_scores_its_custom_rule_set(self):
        spawned = agent_factory.spawn_for_regime("CRASH", {"anomaly": "CRASH_TRIGGER", "change1Pct": -2.5}, 10, [])
        self.assertEqual(spawned["template"], "crash_guardian")
        self.assertLess(spawned["bias"], 0)
        self.assertGreater(spawned["confidence"], 0.35)
        self.assertIn("tape crash trigger", spawned["matchedRules"])
        self.assertEqual(spawned["source"], "dynamic-agent-factory")

    def test_spawn_dedupes_and_caps_the_team(self):
        facts = {"anomaly": "CRASH_TRIGGER", "change1Pct": -2.5}
        first = agent_factory.spawn_for_regime("CRASH", facts, 10, [])
        self.assertIsNone(agent_factory.spawn_for_regime("CRASH", facts, 11, [first]))

        team = [
            {"template": "crash_guardian"},
            {"template": "liquidity_watcher"},
            {"template": "volatility_specialist"},
        ]
        self.assertIsNone(agent_factory.spawn_for_regime("NEWS_SHOCK", {"sentiment": -0.5, "pinCount": 1}, 12, team))

    def test_consensus_and_catalog(self):
        agents_list = [
            {"bias": 0.5, "confidence": 0.8},
            {"bias": -0.1, "confidence": 0.2},
        ]
        self.assertGreater(agent_factory.consensus_bias(agents_list), 0.3)
        catalog = agent_factory.template_catalog()
        self.assertTrue(any(t["regime"] == "CRASH" for t in catalog))
        self.assertTrue(all(t["ruleSet"] for t in catalog))


class HangarPipelineTests(unittest.TestCase):
    def setUp(self):
        self.env = Environment(load_plugins=False)
        app_state = state.load()
        app_state["harvester"]["symbols"] = ["TST"]
        app_state["harvester"]["timeframe"] = "1m"
        app_state["banker"] = {"capital": 100000.0, "open": {}, "history": []}
        app_state["controls"] = {"paused": False, "pauseBuys": False, "riskTolerance": 0.05}
        state.save(app_state)

    def test_cycle_spawns_sub_agents_and_fires_rules(self):
        closes = [100 - i * 0.1 for i in range(30)] + [99.0, 96.0]
        db.save_bars(bars_from_closes(closes, symbol="TST"))

        async def pin():
            await self.env.librarian.pin_news(
                "TST", "Company warns of lawsuit and decline", "Guidance cut after probe",
                "reuters", 0.9, -0.6,
            )
        asyncio.run(pin())

        self.env.hangar.cycle("TST")
        symbol_state = state.load()["agentPipeline"]["symbols"]["TST"]

        self.assertEqual(symbol_state["regime"], "CRASH")
        self.assertTrue(symbol_state["spawnedAgents"])
        self.assertEqual(symbol_state["spawnedAgents"][0]["template"], "crash_guardian")
        self.assertIn("quant_tracker_short_rule", symbol_state["rulesFired"])
        self.assertIsNotNone(symbol_state["pendingHypothesis"])
        self.assertEqual(symbol_state["pendingHypothesis"]["direction"], "down")
        self.assertTrue(symbol_state["pendingHypothesis"]["rulesFired"])

        snapshot = self.env.snapshot("TST")
        self.assertIn("experience", snapshot)
        self.assertIn("agents", snapshot["experience"])

    def test_banker_scales_allocation_with_user_risk(self):
        hyp = {"direction": "up", "confidence": 0.9, "expectedMovePct": 1.5, "madeAt": 1_700_000_000_000}
        quant = {"positionScore": 40.0, "stance": "bullish", "confidence": 0.8}
        tracker = {"facts": {"sentiment": 0.5, "pinCount": 1, "change1Pct": 1.0,
                              "rsi14": 55, "volatilityPct": 1.0, "anomaly": "NORMAL_VARIATION"}}

        def run(risk):
            app_state = {"controls": {"riskTolerance": risk}, "agents": {},
                         "banker": {"capital": 100000.0, "open": {}, "history": []}}
            self.env.hangar._banker_step(app_state, "TST", hyp, 100.0, quant, tracker)
            return sum(float(t["allocated_capital"]) for t in app_state["banker"]["open"].values())

        low, high = run(0.01), run(0.08)
        self.assertGreater(low, 0)
        self.assertGreater(high, low)
        self.assertLessEqual(low, 100000.0 * 0.25)

    def test_risk_multiplier_shrinks_the_banker_budget(self):
        base = agent_experience.default_experience()
        base["bankerRiskMultiplier"] = 0.5
        self.assertLess(agent_experience.banker_risk_multiplier(base), 1.0)
        self.assertEqual(agent_experience.banker_risk_multiplier({}), 1.0)


class AgentApiTests(unittest.TestCase):
    def setUp(self):
        from web import server as web_server

        self.client = TestClient(web_server.app)
        self.original_controls = dict(state.load().get("controls") or {})

    def tearDown(self):
        app_state = state.load()
        app_state["controls"] = self.original_controls
        state.save(app_state)

    def test_factory_endpoint_lists_templates_and_spawned_agents(self):
        payload = self.client.get("/api/agents/factory").json()
        self.assertIn("CRASH", payload["regimes"])
        self.assertTrue(payload["templates"])
        self.assertIn("spawned", payload)

    def test_experience_endpoint_exposes_the_accuracy_matrix(self):
        payload = self.client.get("/api/agents/experience").json()
        for key in ("agents", "rules", "bankerRiskMultiplier", "trades"):
            self.assertIn(key, payload)
        self.assertIn("CRITIC", payload["agents"])

    def test_controls_clamp_the_user_risk_tolerance(self):
        high = self.client.post("/api/controls", json={"riskTolerance": 0.9}).json()
        self.assertAlmostEqual(high["controls"]["riskTolerance"], 0.10)
        low = self.client.post("/api/controls", json={"riskTolerance": 0.0001}).json()
        self.assertAlmostEqual(low["controls"]["riskTolerance"], 0.005)


class CriticSpawnTests(unittest.TestCase):
    """The CRITIC hires specialists from the factory when its reads miss."""

    def test_critic_spawns_an_auditor_after_weak_accuracy(self):
        agent = agent_factory.spawn_from_critic(
            "RANGE", {"rsi14": 75, "quantConfidence": 0.9}, {"samples": 10, "directionAccuracy": 0.35}, 5, [],
        )
        self.assertIsNotNone(agent)
        self.assertEqual(agent["template"], "critic_auditor")
        self.assertEqual(agent["source"], "critic")
        self.assertLess(agent["bias"], 0)
        self.assertAlmostEqual(agent["critic"]["biasScale"], 0.95, places=4)

    def test_critic_does_not_spawn_without_evidence(self):
        self.assertIsNone(agent_factory.spawn_from_critic("RANGE", {}, {"samples": 0}, 5, []))
        self.assertIsNone(agent_factory.spawn_from_critic(
            "RANGE", {}, {"samples": 10, "directionAccuracy": 0.8}, 5, [],
        ))

    def test_regime_spawn_never_picks_the_critic_only_template(self):
        self.assertIsNone(agent_factory.spawn_for_regime("RANGE", {}, 5, []))

    def test_force_uses_operator_registered_templates(self):
        catalog = agent_factory.custom_templates([
            {"name": "Desk Analyst", "regime": "RANGE", "mission": "Watch the desk", "ruleSet": []},
        ])
        agent = agent_factory.spawn_from_critic("RANGE", {}, {}, 7, [], catalog, force=True)
        self.assertEqual(agent["name"], "Desk Analyst")
        self.assertEqual(agent["source"], "critic")


class BotExperienceTests(unittest.TestCase):
    def test_ledger_sync_is_idempotent(self):
        exp = agent_experience.sync_bot_ledger(agent_experience.default_bot_experience(),
                                               {"roundTrips": 3, "wins": 2})
        self.assertEqual(exp["trades"], 3)
        self.assertEqual(exp["wins"], 2)
        again = agent_experience.sync_bot_ledger(exp, {"roundTrips": 3, "wins": 2})
        self.assertEqual(again["trades"], 3)
        self.assertEqual(again["bankerRiskMultiplier"], exp["bankerRiskMultiplier"])

    def test_backtest_grows_experience(self):
        result = {"backtest": {"capital": 10000, "metrics": {"trades": 4, "winRate": 50.0, "finalEquity": 11000}}}
        exp = agent_experience.observe_backtest(agent_experience.default_bot_experience(), result, 9)
        self.assertEqual(exp["runs"], 1)
        self.assertEqual(exp["trades"], 4)
        self.assertEqual(exp["wins"], 2)
        self.assertGreater(exp["bankerRiskMultiplier"], 1.0)

    def test_calibration_uses_the_banker_manipulator(self):
        exp = agent_experience.default_experience()
        exp["bankerRiskMultiplier"] = 0.8
        out = agent_experience.calibrate_risk(25, exp)
        self.assertAlmostEqual(out["calibratedPct"], 20.0, places=2)
        self.assertEqual(out["multiplier"], 0.8)
        self.assertEqual(out["status"], "reduced")

    def test_bot_experience_multiplier_compounds(self):
        out = agent_experience.calibrate_risk(20, {}, {"trades": 2, "wins": 0, "bankerRiskMultiplier": 0.9})
        self.assertAlmostEqual(out["calibratedPct"], 18.0, places=2)


class UploadedToolTests(unittest.TestCase):
    """Uploaded .py modules become invocable toolbox tools."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="htf-tool-")

    def tearDown(self):
        for name in os.listdir(self.dir):
            uploaded_tools._CACHE.pop(os.path.join(self.dir, name), None)
        shutil.rmtree(self.dir, ignore_errors=True)

    def write(self, name, body):
        path = os.path.join(self.dir, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(textwrap.dedent(body))
        return path

    def test_module_loads_and_invokes(self):
        self.write("spread.py", """
            \"\"\"Close-to-close spread in percent.\"\"\"
            def run(context):
                closes = context["closes"]
                return {"value": round(closes[-1] - closes[0], 4), "params": context["params"]}
        """)
        rows = uploaded_tools.catalog(self.dir)
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["invocable"])
        self.assertEqual(rows[0]["key"], "upload:spread")
        self.assertEqual(rows[0]["source"], "upload")
        self.assertEqual(rows[0]["description"], "Close-to-close spread in percent.")

        out = uploaded_tools.invoke("upload:spread", {"closes": [1.0, 3.0], "bars": [], "params": {"n": 2}}, self.dir)
        self.assertEqual(out["value"], 2.0)
        self.assertEqual(out["params"], {"n": 2})

    def test_default_toolbox_keeps_the_builtin_five(self):
        keys = [row["key"] for row in tools.default_toolbox()]
        self.assertEqual(keys[:5], ["rsi", "macd", "momentum", "anomaly", "predict"])
        self.assertTrue(all(row["source"] == "builtin" for row in tools.default_toolbox()[:5]))

    def test_broken_modules_are_listed_but_not_invocable(self):
        self.write("norun.py", "VALUE = 1\n")
        self.write("explodes.py", "def run(context):\n    return 1 / 0\n")
        rows = {row["key"]: row for row in uploaded_tools.catalog(self.dir)}
        self.assertFalse(rows["upload:norun"]["invocable"])
        self.assertIn("run(context)", rows["upload:norun"]["error"])
        self.assertTrue(rows["upload:explodes"]["invocable"])
        with self.assertRaises(uploaded_tools.ToolError):
            uploaded_tools.invoke("upload:explodes", {}, self.dir)

    def test_non_python_and_unknown_modules_are_rejected(self):
        self.write("notes.txt", "hello")
        rows = {row["key"]: row for row in uploaded_tools.catalog(self.dir)}
        self.assertFalse(rows["upload:notes"]["invocable"])
        with self.assertRaises(uploaded_tools.ToolError):
            uploaded_tools.invoke("upload:missing", {}, self.dir)
        with self.assertRaises(uploaded_tools.ToolError):
            uploaded_tools.invoke("../escape", {}, self.dir)


class DeleteUploadedToolTests(unittest.TestCase):
    """Built-in dispatch and deleting an uploaded tool end-to-end."""

    def setUp(self):
        from web import server as web_server

        self.web_server = web_server
        self.client = TestClient(web_server.app)
        self.dir = uploaded_tools.upload_dir()
        os.makedirs(self.dir, exist_ok=True)
        self.path = os.path.join(self.dir, "test_delete_tool.py")
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write("def run(context):\n    return {'ok': True}\n")
        # Seed the extensions row the same way _register_upload does.
        db.execute(
            "INSERT INTO extensions (id, kind, name, meta, active) VALUES (?,?,?,?,1) "
            "ON CONFLICT(id) DO UPDATE SET meta=excluded.meta, active=1",
            ("tool:test_delete_tool.py", "tool", "test_delete_tool.py", "{}"),
        )

    def tearDown(self):
        uploaded_tools._CACHE.pop(self.path, None)
        if os.path.exists(self.path):
            os.remove(self.path)
        db.execute("DELETE FROM extensions WHERE id = ?", ("tool:test_delete_tool.py",))

    def test_delete_removes_file_row_and_listing(self):
        listing = self.client.get("/api/toolbox").json()
        self.assertIn("upload:test_delete_tool", [row["key"] for row in listing["uploaded"]])
        self.assertTrue(bool(db.query("SELECT id FROM extensions WHERE id = 'tool:test_delete_tool.py'")))

        deleted = self.client.delete("/api/tools/upload:test_delete_tool")
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(deleted.json()["removed"], "test_delete_tool.py")
        self.assertFalse(os.path.exists(self.path))
        self.assertFalse(bool(db.query("SELECT id FROM extensions WHERE id = 'tool:test_delete_tool.py'")))
        after = self.client.get("/api/toolbox").json()
        self.assertNotIn("upload:test_delete_tool", [row["key"] for row in after["uploaded"]])

        repeat = self.client.delete("/api/tools/upload:test_delete_tool")
        self.assertEqual(repeat.status_code, 404)
        builtin = self.client.delete("/api/tools/rsi")
        self.assertEqual(builtin.status_code, 404)

    def test_builtin_dispatch_runs_and_unknown_raises(self):
        closes = [100.0 + i for i in range(30)]
        value = tools.invoke_builtin("rsi", {"closes": closes, "params": {}})
        self.assertIsInstance(value, (int, float))
        with self.assertRaises(uploaded_tools.ToolError):
            tools.invoke_builtin("nope", {"closes": closes, "params": {}})

    def test_toolbox_lists_connectors_with_evidence(self):
        listing = self.client.get("/api/toolbox").json()
        self.assertIn("connectors", listing)
        self.assertEqual(len(listing["connectors"]), 3)
        market = listing["connectors"][0]
        self.assertIn("bars", market["evidence"])
        self.assertIn("uploaded", market)


class ExtensionApiTests(unittest.TestCase):
    def setUp(self):
        from web import server as web_server

        self.client = TestClient(web_server.app)

    def test_connection_create_persists_and_lists_exchanges(self):
        created = self.client.post("/api/connections", json={
            "name": "Desk Feed", "exchange": "Desk", "apiKey": "abcd1234efgh", "mode": "paper",
        }).json()
        self.assertEqual(created["connection"]["exchange"], "Desk")
        listing = self.client.get("/api/connections").json()
        self.assertIn("Desk", listing["exchanges"])
        self.assertTrue(any(item["id"] == created["connection"]["id"] for item in listing["items"]))
        removed = self.client.delete(f"/api/connections/{created['connection']['id']}").json()
        self.assertEqual(removed["removed"], 1)

    def test_agent_spawn_endpoint_returns_a_team_or_reason(self):
        payload = self.client.post("/api/agents/spawn", json={"symbol": "AAPL", "force": True}).json()
        self.assertIn("spawned", payload)
        if payload["spawned"]:
            self.assertEqual(payload["spawned"]["source"], "critic")

    def test_connector_upload_validates_the_spec(self):
        missing = self.client.post(
            "/api/upload/connector",
            files={"file": ("feed.json", b'{"name": "Desk"}', "application/json")},
        )
        self.assertEqual(missing.status_code, 400)
        self.assertIn("exchange", missing.json()["error"])
        self.assertIn("transport", missing.json()["error"])

        not_json = self.client.post(
            "/api/upload/connector", files={"file": ("feed.json", b"nope", "application/json")},
        )
        self.assertEqual(not_json.status_code, 400)
        self.assertIn("not valid JSON", not_json.json()["error"])

    def test_tool_upload_rejects_files_the_toolbox_cannot_invoke(self):
        rejected = self.client.post(
            "/api/upload/tool", files={"file": ("notes.txt", b"hello", "text/plain")},
        )
        self.assertEqual(rejected.status_code, 400)
        self.assertIn("not an invocable tool", rejected.json()["error"])
        self.assertFalse(os.path.exists(os.path.join(uploaded_tools.upload_dir(), "notes.txt")))

    def test_invoke_endpoint_runs_an_uploaded_tool(self):
        directory = uploaded_tools.upload_dir()
        os.makedirs(directory, exist_ok=True)
        path = os.path.join(directory, "test_bar_count.py")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("def run(context):\n    return {'bars': len(context['bars']), 'symbol': context['symbol']}\n")
        try:
            payload = self.client.post(
                "/api/tools/upload:test_bar_count/invoke",
                json={"bars": [{"t": 1, "c": 100.0}, {"t": 2, "c": 101.0}]},
            ).json()
            self.assertEqual(payload["result"]["bars"], 2)
            self.assertEqual(payload["bars"], 2)
        finally:
            uploaded_tools._CACHE.pop(path, None)
            os.remove(path)

    def test_bot_detail_exposes_experience_and_calibration(self):
        bot_id = self.client.get("/api/bots").json()["items"][0]["id"]
        detail = self.client.get(f"/api/bots/{bot_id}").json()
        self.assertIn("experience", detail["bot"])
        self.assertIn("calibratedPct", detail["bot"]["riskCalibration"])
        self.assertIn("agents", detail)


class MarketPageTests(unittest.TestCase):
    """Market rows must equal the stored bars, pins and open paper Banker trades."""

    def setUp(self):
        from web import server as web_server

        self.client = TestClient(web_server.app)
        self._saved_state = state.load()
        db.execute("DELETE FROM bars")
        db.execute("DELETE FROM news_pins")
        db.execute("DELETE FROM companies")
        db.execute(
            "INSERT INTO companies (ticker, name, sector) VALUES ('AAPL', 'Apple Inc.', 'Technology')")
        db.save_bars(
            [
                {"symbol": "AAPL", "tf": "1m", "t": 1_700_000_000_000 + i * 60_000,
                 "o": close, "h": close, "l": close, "c": close, "v": 10, "source": "test"}
                for i, close in enumerate([100.0, 101.0, 103.0])
            ]
            + [
                {"symbol": "MSFT", "tf": "1m", "t": 1_700_000_000_000 + i * 60_000,
                 "o": close, "h": close, "l": close, "c": close, "v": 10, "source": "test"}
                for i, close in enumerate([200.0, 198.0])
            ]
        )
        db.execute(
            "INSERT INTO news_pins (id, ticker, title, pinned_at) VALUES (?,?,?,?)",
            ("pin-market-1", "AAPL", "Apple test pin", "2026-12-13T00:00:00Z"),
        )
        app_state = state.load()
        app_state["harvester"]["symbols"] = ["AAPL", "MSFT", "NVDA"]
        app_state["harvester"]["timeframe"] = "1m"
        app_state["bots"] = []
        app_state["banker"] = {
            "capital": 100000.0,
            "open": {"trade-1": {"ticker": "AAPL", "action": "BUY", "shares": 10, "entry_price": 99.5}},
            "history": [],
        }
        state.save(app_state)

    def tearDown(self):
        db.execute("DELETE FROM bars")
        db.execute("DELETE FROM news_pins")
        db.execute("DELETE FROM companies")
        state.save(self._saved_state)

    def test_watchlist_trending_and_known_rows_match_seeded_data(self):
        payload = self.client.get("/api/market").json()
        self.assertEqual(payload["timeframe"], "1m")
        self.assertEqual(payload["summary"], {
            "symbols": 3, "withBars": 2, "heldSymbols": 1, "openTrades": 1,
            "totalBars": 5, "totalPins": 1,
        })
        self.assertEqual(payload["watchlist"], [{
            "symbol": "AAPL", "name": "Apple Inc.", "sector": "Technology",
            "price": 103.0, "changePct": 1.9802,
            "spark": [100.0, 101.0, 103.0], "bars": 3,
            "barsLatestAt": 1_700_000_120_000, "pins": 1,
            "pinsLatestAt": "2026-12-13T00:00:00Z", "activity": 4,
            "heldQty": 10, "heldTrades": 1, "avgEntry": 99.5, "actions": ["BUY"],
        }])
        self.assertEqual(
            [(row["symbol"], row["activity"], row["bars"], row["pins"]) for row in payload["trending"]],
            [("AAPL", 4, 3, 1), ("MSFT", 2, 2, 0)],
        )
        self.assertEqual([row["symbol"] for row in payload["markets"]], ["AAPL", "MSFT", "NVDA"])
        rows = {row["symbol"]: row for row in payload["markets"]}
        self.assertEqual((rows["MSFT"]["price"], rows["MSFT"]["changePct"]), (198.0, -1.0))
        self.assertEqual(
            (rows["MSFT"]["heldQty"], rows["MSFT"]["heldTrades"], rows["MSFT"]["avgEntry"]),
            (0, 0, None),
        )
        self.assertEqual(
            (rows["NVDA"]["price"], rows["NVDA"]["changePct"], rows["NVDA"]["bars"],
             rows["NVDA"]["activity"], rows["NVDA"]["name"]),
            (None, None, 0, 0, "NVDA"),
        )


class NewsStreamTests(unittest.TestCase):
    """Alpaca WebSocket mapping and topic-tagged news import."""

    def test_topic_tagging_uses_text_and_symbols(self):
        self.assertEqual(alpaca_stream.topic_for("Inflation cools in June"), "economic")
        self.assertEqual(alpaca_stream.topic_for("Apple beats estimates", "", True), "commercial")
        self.assertEqual(alpaca_stream.topic_for("Markets close mixed"), "financial")
        self.assertEqual(alpaca_stream.topic_for("US CPI rises", "stock rally", True), "economic")

    def test_stream_messages_map_to_bars_and_news(self):
        bar = alpaca_stream.bar_from_stream({
            "T": "b", "S": "AAPL", "o": 1, "h": 2, "l": 0.5, "c": 1.5, "v": 10,
            "t": "2026-12-13T15:00:00Z",
        }, "1m")
        self.assertEqual((bar["symbol"], bar["tf"], bar["c"], bar["source"]),
                         ("AAPL", "1m", 1.5, "alpaca_ws"))
        self.assertGreater(bar["t"], 0)

        item = alpaca_stream.news_from_stream({
            "T": "n", "id": 7, "headline": "Apple raises guidance", "summary": "Strong demand",
            "url": "https://example.test/a", "source": "fiscal.ai",
            "created_at": "2026-12-13T15:00:00Z", "symbols": ["aapl"],
        })
        self.assertEqual((item["ticker"], item["topic"]), ("AAPL", "commercial"))
        self.assertGreater(item["timestamp"], 0)

        macro = alpaca_stream.news_from_stream({
            "T": "n", "id": 8, "headline": "US CPI rises", "content": "Inflation up",
            "symbols": [],
        })
        self.assertEqual((macro["ticker"], macro["topic"]), ("MARKET", "economic"))
        self.assertIsNone(alpaca_stream.news_from_stream({"T": "n", "headline": ""}))

    def test_stream_symbols_follow_the_alpaca_plan(self):
        allowed, error = alpaca_stream.plan_symbols([f"S{i}" for i in range(31)], "iex")
        self.assertEqual(len(allowed), 30)
        self.assertEqual(allowed[-1], "S29")
        self.assertIn("30 symbols", error)
        self.assertEqual(alpaca_stream.plan_symbols(["AAPL"], "iex"), (["AAPL"], None))
        wide = [f"S{i}" for i in range(50)]
        self.assertEqual(alpaca_stream.plan_symbols(wide, "sip"), (wide, None))

    def test_connectors_report_websocket_transports(self):
        from environment.environment import Environment

        rows = {row["type"]: row for row in Environment(load_plugins=False).harvester.connectors()}
        self.assertEqual(rows["market_data"]["transport"], "WebSocket")
        self.assertEqual(rows["news"]["transport"], "WebSocket")
        self.assertEqual(rows["company"]["transport"], "REST")

    def test_stream_news_stores_a_pin_with_its_topic(self):
        from environment.environment import Environment

        env = Environment(load_plugins=False)
        saved = state.load()
        db.execute("DELETE FROM news_pins")
        try:
            app_state = state.load()
            app_state["harvester"]["screener"] = {"minConfidence": 0.0, "dedupThreshold": 1.0}
            state.save(app_state)
            item = alpaca_stream.news_from_stream({
                "T": "n", "id": 99, "headline": "US CPI rises again",
                "content": "Inflation data", "symbols": [], "source": "alpaca",
                "created_at": "2026-12-13T15:00:00Z",
            })
            pinned = asyncio.run(env.harvester.ingest_news(state.load()["harvester"], [item]))
            self.assertEqual(pinned, 1)
            rows = db.query("SELECT ticker, topic FROM news_pins")
            self.assertEqual([(r["ticker"], r["topic"]) for r in rows], [("MARKET", "economic")])
            self.assertEqual(db.query("SELECT topic FROM news_pins")[0]["topic"], "economic")
        finally:
            db.execute("DELETE FROM news_pins")
            state.save(saved)


if __name__ == "__main__":
    unittest.main()
