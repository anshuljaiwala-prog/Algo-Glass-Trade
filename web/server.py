"""FastAPI surface consumed by the HTF UI shell (`src/app_htf/lib/api.ts`).

The UI/UX shell is unchanged: these endpoints return the same shapes the
previous in-browser runtime produced. Provider keys live server-side only.
"""
from __future__ import annotations

import asyncio
import json
import os
import random
import urllib.parse
from typing import Any, Dict, List, Optional

import httpx

from fastapi import Body, FastAPI, File, Query, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from web.shell_manager import ShellManager
from knowledgebase import db
from hangar import engine
from environment import state
from hangar.toolbox import toolbox as tools
from hangar.toolbox.tools import uploaded as uploaded_tools
from environment.config import merge_config, redact_config
from environment.environment import environment
from hangar.agents import core_agents, experience, factory

app = FastAPI(title="HTF Expert Environment Backend", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UPLOAD_ROOT = os.path.join(PROJECT_ROOT, "data", "uploads")

# Pluggable UI/UX shells: the built React app is registered as the `htf` shell;
# HTML shells dropped into web/shells/<name>/index.html are discovered too.
shell_manager = ShellManager(shells_dir=os.path.join(PROJECT_ROOT, "web", "shells"), active_shell="htf")
_DIST_DIR = os.path.join(PROJECT_ROOT, "dist")
if shell_manager.register_static_shell("htf", _DIST_DIR):
    shell_manager.set_active_shell("htf")
if os.path.isdir(os.path.join(_DIST_DIR, "assets")):
    app.mount("/assets", StaticFiles(directory=os.path.join(_DIST_DIR, "assets")), name="assets")


@app.on_event("startup")
async def _warm_pipeline() -> None:
    """Build tracker/quant state for tracked symbols so the shell has a pipeline
    on first load (honest empty evidence until the harvester ingests data)."""
    try:
        for symbol in _state()["harvester"].get("symbols") or []:
            environment.hangar.cycle(symbol)
    except Exception as exc:
        print(f"[startup] pipeline warm-up skipped: {exc}")


# --- helpers -----------------------------------------------------------------
now_ms = state.now_ms


def _bot(symbol: str, name: str, stage: str = "paper", strategy: str = "momentum", idx: int = 0) -> Dict[str, Any]:
    ts = now_ms()
    bot_id = f"bot-{'alpha' if idx == 0 else 'beta'}" if idx in (0, 1) else f"bot-{ts}-{random.randint(100, 999)}"
    return {
        "id": bot_id,
        "name": name, "strategyKey": strategy, "strategyName": strategy.replace("_", " ").title(),
        "symbols": [symbol], "timeframe": "15m", "params": {}, "capital": 10000, "riskPct": 20,
        "mode": "live" if stage == "live" else "paper", "stage": stage, "status": "running",
        "position": 0, "connectionId": None, "connectionName": None, "venueIds": [], "venues": [],
        "riskOffStreak": 0, "cash": 10000, "equity": 10000, "initialEquity": 10000, "netDeposits": 0,
        "realizedPnl": 0, "roundTrips": 0, "wins": 0, "openPositions": 0,
        "lastEvent": "Initialized from backend runtime", "createdAt": ts, "startedAt": ts,
        "lastTickAt": ts, "updatedAt": ts,
        "factoryEnabled": True, "experience": experience.default_bot_experience(),
    }


STRATEGIES = [
    {"key": "momentum", "name": "Momentum Follower", "summary": "Rides short-term trend strength",
     "description": "Uses momentum and RSI confirmation with anomaly-aware gating.", "risk": "medium",
     "tags": ["trend", "momentum"], "timeframes": ["1m", "5m", "15m", "1h"],
     "params": [{"key": "lookback", "label": "Lookback", "type": "number", "default": 14, "min": 5, "max": 50, "step": 1},
                {"key": "threshold", "label": "Momentum threshold", "type": "number", "default": 1.5, "min": 0.2, "max": 10, "step": 0.1, "unit": "%"}]},
    {"key": "mean_reversion", "name": "Mean Reversion", "summary": "Fades stretched moves",
     "description": "Buys oversold, trims overbought using RSI.", "risk": "low",
     "tags": ["reversion"], "timeframes": ["5m", "15m", "1h", "4h"],
     "params": [{"key": "rsiLow", "label": "RSI low", "type": "number", "default": 30, "min": 10, "max": 45, "step": 1},
                {"key": "rsiHigh", "label": "RSI high", "type": "number", "default": 70, "min": 55, "max": 90, "step": 1}]},
    {"key": "breakout", "name": "Breakout", "summary": "Trades range expansions",
     "description": "Enters on volatility expansion and directional confirmation.", "risk": "high",
     "tags": ["breakout", "volatility"], "timeframes": ["15m", "1h", "4h", "1d"],
     "params": [{"key": "window", "label": "Window", "type": "number", "default": 20, "min": 5, "max": 100, "step": 1}]},
    {"key": "news_shock", "name": "News Shock", "summary": "Responds to high-impact pins",
     "description": "Uses screener-approved pins and decay-weighted sentiment.", "risk": "high",
     "tags": ["news", "event"], "timeframes": ["1m", "5m", "15m", "1h"],
     "params": [{"key": "threshold", "label": "Momentum threshold", "type": "number", "default": 1.0, "min": 0.2, "max": 10, "step": 0.1, "unit": "%"}]},
]

STRATEGY_NAMES = {s["key"]: s["name"] for s in STRATEGIES}

BUILTIN_PLANS = [
    {"id": "pb-crash", "name": "Defensive Hedge", "regime": "crash", "strategyKey": "mean_reversion", "params": {"rsiLow": 25, "rsiHigh": 65}, "timeframe": "15m", "riskPct": 10, "note": "Reduce exposure and wait for capitulation exhaustion.", "source": "builtin", "createdAt": 0},
    {"id": "pb-selloff", "name": "Controlled Re-entry", "regime": "selloff", "strategyKey": "mean_reversion", "params": {"rsiLow": 28, "rsiHigh": 68}, "timeframe": "15m", "riskPct": 12, "note": "Scale in carefully on oversold selloffs.", "source": "builtin", "createdAt": 0},
    {"id": "pb-hype", "name": "Trend Ride", "regime": "hype", "strategyKey": "momentum", "params": {"lookback": 14, "threshold": 1.2}, "timeframe": "15m", "riskPct": 20, "note": "Follow confirmed upside momentum with tight risk.", "source": "builtin", "createdAt": 0},
    {"id": "pb-breakout", "name": "Breakout Follow", "regime": "breakout", "strategyKey": "breakout", "params": {"window": 20}, "timeframe": "1h", "riskPct": 18, "note": "Enter on expansion with confirmation.", "source": "builtin", "createdAt": 0},
    {"id": "pb-squeeze", "name": "Breakout Watch", "regime": "squeeze", "strategyKey": "breakout", "params": {"window": 20}, "timeframe": "1h", "riskPct": 15, "note": "Prepare for expansion; enter only on confirmed break.", "source": "builtin", "createdAt": 0},
    {"id": "pb-uptrend", "name": "Uptrend Continuation", "regime": "uptrend", "strategyKey": "momentum", "params": {"lookback": 12, "threshold": 0.8}, "timeframe": "1h", "riskPct": 15, "note": "Stay with the prevailing trend.", "source": "builtin", "createdAt": 0},
    {"id": "pb-downtrend", "name": "Downtrend Defense", "regime": "downtrend", "strategyKey": "mean_reversion", "params": {"rsiLow": 22, "rsiHigh": 60}, "timeframe": "1h", "riskPct": 8, "note": "Defensive posture in sustained downside.", "source": "builtin", "createdAt": 0},
    {"id": "pb-range", "name": "Range Fade", "regime": "range", "strategyKey": "mean_reversion", "params": {"rsiLow": 35, "rsiHigh": 65}, "timeframe": "1h", "riskPct": 12, "note": "Fade extremes inside a range.", "source": "builtin", "createdAt": 0},
]

REGIMES = ["crash", "selloff", "hype", "breakout", "squeeze", "uptrend", "downtrend", "range"]


def _state() -> Dict[str, Any]:
    app_state = state.load()
    if not app_state.get("bots"):
        symbols = app_state["harvester"].get("symbols") or ["AAPL", "MSFT", "NVDA"]
        app_state["bots"] = [
            _bot(symbols[0], "Alpha Predictor", "paper", "momentum", 0),
            _bot(symbols[1] if len(symbols) > 1 else symbols[0], "Beta Harvester", "backtest", "news_shock", 1),
        ]
        state.save(app_state)
    return app_state


def _plans(app_state: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [*BUILTIN_PLANS, *(app_state.get("plans") or [])]


def _book_items(app_state: Dict[str, Any]) -> List[Dict[str, Any]]:
    plans = _plans(app_state)
    overrides = app_state.get("bookOverrides") or {}
    items = []
    for regime in REGIMES:
        default = next((p for p in BUILTIN_PLANS if p["regime"] == regime), BUILTIN_PLANS[0])
        chosen = overrides.get(regime) or default["id"]
        plan = next((p for p in plans if p["id"] == chosen), default)
        items.append({
            "regime": regime, "playbook": plan,
            "strategyName": STRATEGY_NAMES.get(plan["strategyKey"], plan["strategyKey"]),
            "overridden": bool(overrides.get(regime)),
        })
    return items


def _bars(symbol: Optional[str], timeframe: Optional[str]) -> List[Dict[str, Any]]:
    cfg = _state()["harvester"]
    return db.load_bars(symbol or (cfg.get("symbols") or ["AAPL"])[0], timeframe or cfg.get("timeframe", "1m"))


def _bots() -> List[Dict[str, Any]]:
    return _state().get("bots") or []


def _find(items: Optional[List[Dict[str, Any]]], key: str, value: Any) -> Optional[Dict[str, Any]]:
    return next((item for item in items or [] if item.get(key) == value), None)


def _count(items: List[Dict[str, Any]], **match: Any) -> int:
    return sum(1 for item in items if all(item.get(k) == v for k, v in match.items()))


def _totals(bots: List[Dict[str, Any]]) -> Dict[str, float]:
    capital = sum(float(b.get("capital") or 0) for b in bots)
    equity = sum(float(b.get("equity") or b.get("capital") or 0) for b in bots)
    return {"capital": capital, "equity": equity, "pnl": equity - capital}


def _bot_view(bot: Dict[str, Any], app_state: Dict[str, Any]) -> Dict[str, Any]:
    """A bot with its experience folded in and its risk calibrated by the
    BANKER risk manipulator (global outcomes × this bot's own trade record)."""
    bot_exp = experience.sync_bot_ledger(bot.get("experience"), bot)
    calibration = experience.calibrate_risk(bot.get("riskPct"), app_state.get("experience") or {}, bot_exp)
    return {**bot, "experience": experience.bot_summary(bot_exp), "riskCalibration": calibration}


def _bot_agents(app_state: Dict[str, Any], bot: Dict[str, Any]) -> Dict[str, Any]:
    if not bot.get("factoryEnabled", True):
        return {"agents": [], "regime": None, "critic": {}}
    symbol = (bot.get("symbols") or [None])[0]
    sym = ((app_state.get("agentPipeline") or {}).get("symbols") or {}).get(symbol) or {}
    return {"agents": sym.get("spawnedAgents") or [], "regime": sym.get("regime"),
            "critic": sym.get("critic") or {}}


def _bot_backtest(bot: Dict[str, Any]) -> tuple[List[Dict[str, Any]], str, Dict[str, Any]]:
    symbol = (bot.get("symbols") or ["AAPL"])[0]
    series = _bars(symbol, bot.get("timeframe"))
    return series, symbol, engine.run_backtest(
        series, symbol, bot.get("timeframe", "1h"), bot.get("strategyKey", "momentum"),
        bot.get("strategyName", "Momentum"), bot.get("params") or {}, 10000, 365, None,
    )


# --- system ------------------------------------------------------------------
@app.get("/api/health")
async def health() -> Dict[str, Any]:
    app_state = _state()
    return {
        "ok": True,
        "time": now_ms(),
        "backend": "python",
        "harvester": environment.harvester.is_running,
        "symbols": app_state["harvester"].get("symbols"),
        "storage": "sqlite+indexeddb-mirror",
    }


@app.get("/api/me")
async def me() -> Dict[str, Any]:
    return {
        "user": {"sub": "local", "email": "local@htf", "name": "Local Operator"},
        "workspace": {"id": "ws-local", "name": "HTF Workspace"},
        "capabilities": {"auth": "development", "database": True, "files": False},
    }


@app.get("/api/snapshot")
async def snapshot(focus: Optional[str] = None) -> Dict[str, Any]:
    return environment.snapshot(focus)


# --- environment -------------------------------------------------------------
@app.post("/api/controls")
async def set_controls(payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    app_state = _state()
    app_state["controls"] = {**app_state.get("controls", {}), **payload}
    if "riskTolerance" in payload:
        app_state["controls"]["riskTolerance"] = experience.user_risk(payload)
    state.save(app_state)
    await environment.bus.publish("controls:changed", app_state["controls"])
    return {"ok": True, "controls": app_state["controls"]}


@app.get("/api/environment/controls")
async def get_controls() -> Dict[str, Any]:
    return _state().get("controls", {"paused": False, "pauseBuys": False})


# --- agents: dynamic factory + experience calibration -------------------------
@app.get("/api/agents/factory")
async def agents_factory() -> Dict[str, Any]:
    """Sub-agent templates plus the agents each bot spawned for its regime."""
    return environment.hangar.factory_status()


@app.get("/api/agents/experience")
async def agents_experience() -> Dict[str, Any]:
    """CRITIC accuracy matrix per agent/rule and the BANKER risk multiplier."""
    return environment.hangar.experience_status()


@app.post("/api/learning/run")
async def learning_run() -> Dict[str, Any]:
    result = environment.hangar.run_backward_learning()
    await environment.bus.publish("learning:updated", {"samples": result["weights"].get("samples")})
    return result


# --- harvester ---------------------------------------------------------------
@app.get("/api/harvester/config")
async def get_harvester_config() -> Dict[str, Any]:
    return redact_config(_state()["harvester"])


@app.put("/api/harvester/config")
async def put_harvester_config(payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    app_state = _state()
    merged = merge_config(app_state["harvester"], payload or {})
    # Keep already-configured secrets when the UI sends the masked placeholder.
    incoming = payload.get("alpaca") or {}
    if not incoming.get("secretKey") or str(incoming.get("secretKey")).startswith("••••"):
        merged["alpaca"]["secretKey"] = app_state["harvester"].get("alpaca", {}).get("secretKey", "")
    fin = payload.get("finnhub") or {}
    if not fin.get("token") or str(fin.get("token")).startswith("••••"):
        merged["finnhub"]["token"] = app_state["harvester"].get("finnhub", {}).get("token", "")
    if str(merged["alpaca"].get("keyId", "")).startswith("••••"):
        merged["alpaca"]["keyId"] = app_state["harvester"].get("alpaca", {}).get("keyId", "")
    if str(merged["finnhub"].get("token", "")).startswith("••••"):
        merged["finnhub"]["token"] = app_state["harvester"].get("finnhub", {}).get("token", "")
    app_state["harvester"] = merged
    state.save(app_state)
    await environment.bus.publish("config:updated", {"symbols": merged.get("symbols")})
    return {"ok": True, "config": redact_config(merged)}


@app.post("/api/harvester/start")
async def harvester_start() -> Dict[str, Any]:
    await environment.start()
    return {"ok": True}


@app.post("/api/harvester/stop")
async def harvester_stop() -> Dict[str, Any]:
    await environment.stop()
    return {"ok": True}


@app.post("/api/harvester/tick")
async def harvester_tick(tickers: str = Query(default="")) -> Dict[str, Any]:
    tracked = [t.strip().upper() for t in tickers.split(",") if t.strip()] or None
    harvested = await environment.harvester.tick(tracked)
    return {"status": "completed", "harvested": harvested}


@app.get("/api/pins")
async def pins(limit: int = 100) -> Dict[str, Any]:
    return {"items": environment.librarian.get_all_pins(limit)}


@app.get("/api/companies")
async def companies() -> Dict[str, Any]:
    return {"items": environment.librarian.get_all_companies()}


@app.get("/api/bars")
async def bars(symbol: Optional[str] = None, tf: Optional[str] = None) -> Dict[str, Any]:
    return {"items": _bars(symbol, tf)}


# --- strategies / custom -----------------------------------------------------
@app.get("/api/strategies")
async def get_strategies() -> Dict[str, Any]:
    cfg = _state()["harvester"]
    return {
        "strategies": STRATEGIES,
        "symbols": [{"symbol": s, "kind": "equity"} for s in cfg.get("symbols") or []],
        "timeframes": [{"key": k, "label": k} for k in ["1m", "5m", "15m", "1h", "4h", "1d"]],
    }


@app.get("/api/custom-strategies")
async def custom_strategies() -> Dict[str, Any]:
    items = sorted(_state().get("customStrategies") or [], key=lambda s: s.get("createdAt", 0), reverse=True)
    return {"items": items}


@app.get("/api/custom-strategies/{sid}")
async def custom_strategy(sid: str) -> Dict[str, Any]:
    entry = _find(_state().get("customStrategies"), "id", sid)
    return {"strategy": entry, "rules": (entry or {}).get("rules_blob")} if entry else JSONResponse({"error": "not found"}, status_code=404)


@app.post("/api/custom-strategies")
async def upload_custom_strategy(payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    app_state = _state()
    name = str(payload.get("name") or "Unnamed strategy")
    entry_rules = payload.get("entry") if isinstance(payload.get("entry"), list) else []
    exit_rules = payload.get("exit") if isinstance(payload.get("exit"), list) else []
    lookback = max([2, int(payload.get("lookback") or 0)] + [int(r.get("n") or 0) for r in entry_rules + exit_rules])
    existing = [s for s in app_state.get("customStrategies") or [] if s.get("name") == name]
    version = max([int(s.get("version") or 1) for s in existing], default=0) + 1
    summary = {
        "id": f"custom-{'-'.join(''.join(c if c.isalnum() else ' ' for c in name.lower()).split())[:40]}-v{version}",
        "name": name, "lookback": lookback, "createdAt": now_ms(),
        "rules": len(entry_rules) + len(exit_rules), "version": version,
        "versions": len(existing) + 1, "rules_blob": json.loads(json.dumps(payload)),
    }
    app_state["customStrategies"] = [summary, *(app_state.get("customStrategies") or [])]
    state.save(app_state)
    return {"strategy": summary, "detail": {"rules": summary["rules_blob"]}, "durable": True}


@app.delete("/api/custom-strategies/{sid}")
async def delete_custom_strategy(sid: str) -> Dict[str, Any]:
    app_state = _state()
    before = len(app_state.get("customStrategies") or [])
    app_state["customStrategies"] = [s for s in app_state.get("customStrategies") or [] if s["id"] != sid]
    state.save(app_state)
    return {"ok": True, "removed": before - len(app_state["customStrategies"])}


# --- bots --------------------------------------------------------------------
@app.get("/api/bots")
async def list_bots() -> Dict[str, Any]:
    app_state = _state()
    return {"items": [_bot_view(bot, app_state) for bot in app_state.get("bots") or []]}


@app.get("/api/bots/detail/{bid}")
async def get_bot_detail(bid: str) -> Dict[str, Any]:
    app_state = _state()
    bot = _find(app_state.get("bots"), "id", bid)
    if not bot:
        return {"bot": None, "positions": [], "trades": [], "events": [], "equity": [],
                "agents": [], "regime": None, "critic": {}, "factoryEnabled": False}
    return {"bot": _bot_view(bot, app_state), "positions": [], "trades": [], "events": [], "equity": [],
            **_bot_agents(app_state, bot), "factoryEnabled": bool(bot.get("factoryEnabled", True))}


@app.get("/api/bots/{bid}")
async def get_bot(bid: str) -> Dict[str, Any]:
    return await get_bot_detail(bid)


@app.post("/api/bots")
async def create_bot(payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    app_state = _state()
    symbol = (payload.get("symbols") or ["AAPL"])[0]
    bot = _bot(symbol, str(payload.get("name") or "New bot"), payload.get("stage", "draft"), payload.get("strategyKey", "momentum"), random.randint(2, 99))
    bot.update({k: v for k, v in payload.items() if k in ("name", "symbols", "timeframe", "params", "capital", "riskPct", "stage", "strategyKey", "factoryEnabled")})
    app_state["bots"] = [bot, *(app_state.get("bots") or [])]
    state.save(app_state)
    return {"bot": bot, "id": bot["id"]}


@app.patch("/api/bots/{bid}")
async def patch_bot(bid: str, payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    app_state = _state()
    bots = app_state.get("bots") or []
    for idx, bot in enumerate(bots):
        if bot["id"] == bid:
            updated = {**bot, **payload, "updatedAt": now_ms()}
            if payload.get("stage"):
                updated["lastEvent"] = f"Moved to {payload['stage']}"
            if payload.get("mode"):
                updated["lastEvent"] = f"Mode {payload['mode']}"
            bots[idx] = updated
            app_state["bots"] = bots
            state.save(app_state)
            return {"bot": updated}
    return JSONResponse({"error": "not found"}, status_code=404)


@app.delete("/api/bots/{bid}")
async def delete_bot(bid: str) -> Dict[str, Any]:
    app_state = _state()
    app_state["bots"] = [b for b in app_state.get("bots") or [] if b["id"] != bid]
    state.save(app_state)
    return {"ok": True}


@app.post("/api/bots/{bid}/action")
async def bot_action(bid: str, payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    action = str(payload.get("action") or payload.get("_action") or "toggle")
    status = "paused" if action in ("pause", "stop") else "running"
    res = await patch_bot(bid, {"status": status, "lastEvent": f"Action {action}"})
    return res if isinstance(res, dict) else {"ok": True}


@app.post("/api/bots/{bid}/funding")
async def bot_funding(bid: str, payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    return await patch_bot(bid, {"netDeposits": float(payload.get("amount", 0) or 0)})


@app.get("/api/bots/{bid}/accuracy")
async def bot_accuracy(bid: str) -> Optional[Dict[str, Any]]:
    bot = _find(_bots(), "id", bid)
    if not bot:
        return None
    series, symbol, res = _bot_backtest(bot)
    return {"accuracy": res["backtest"]["accuracy"],
            "window": {"bars": len(series), "symbol": symbol, "timeframe": bot.get("timeframe", "1h")}}


@app.get("/api/bots/{bid}/patterns")
async def bot_patterns(bid: str) -> Optional[Dict[str, Any]]:
    return None


@app.get("/api/bots/spawn/status")
async def spawn_status() -> Dict[str, Any]:
    return {"custom_agents": _state().get("customAgents") or []}


@app.post("/api/agents/spawn")
async def agents_spawn(payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    """Ask the factory for a specialist now (operator button / critic request)."""
    app_state = _state()
    pipeline = app_state.get("agentPipeline")
    if not isinstance(pipeline, dict) or not isinstance(pipeline.get("symbols"), dict):
        pipeline = core_agents.default_pipeline()
        app_state["agentPipeline"] = pipeline
    symbols = pipeline["symbols"]
    symbol = payload.get("symbol") or next(iter(symbols), None) or ((app_state["harvester"].get("symbols") or ["AAPL"])[0])
    sym = symbols.setdefault(symbol, core_agents.default_symbol_state(symbol))
    facts = core_agents.factory_facts(sym.get("quant") or {}, sym.get("tracker") or {})
    regime = str(payload.get("regime") or sym.get("regime") or factory.detect_regime(facts)).upper()
    catalog = factory.template_catalog(app_state.get("customAgents") or [])
    active = list(sym.get("spawnedAgents") or [])
    agent = factory.spawn_from_critic(
        regime, facts, sym.get("critic") or {}, now_ms(), active, catalog, force=bool(payload.get("force", True)),
    )
    if not agent:
        return {"spawned": None, "symbol": symbol, "regime": regime,
                "reason": f"team is full ({factory.MAX_ACTIVE}) or no template left for {regime}"}
    sym["spawnedAgents"] = [*(factory.evaluate(item, facts) for item in active), agent][-factory.MAX_ACTIVE:]
    sym["regime"] = regime
    app_state["criticSpawns"] = [*app_state.get("criticSpawns", []),
                                 {"symbol": symbol, "agent": agent["name"], "regime": regime,
                                  "accuracy": None, "at": now_ms(), "manual": True}][-50:]
    state.save(app_state)
    await environment.bus.publish("agent:spawned", {"name": agent["name"], "type": agent.get("source"), "symbol": symbol})
    return {"spawned": agent, "symbol": symbol, "regime": regime, "team": sym["spawnedAgents"]}


# --- dashboard / derived -----------------------------------------------------
@app.get("/api/dashboard")
async def dashboard() -> Dict[str, Any]:
    snap = environment.snapshot()
    bots = _bots()
    equity = [{"label": m["symbol"], "value": m["price"]} for m in snap["markets"]]
    return {
        "kpis": {
            "capitalDeployed": _totals(bots)["capital"],
            "liveBots": _count(bots, mode="live"),
            "activeBots": _count(bots, status="running"), "todayPnl": 0, "winRate": None, "openPositions": 0,
        },
        "equity": equity,
        "stageTotals": [{"stage": s, "count": _count(bots, stage=s)} for s in ("draft", "backtest", "paper", "live")],
        "fleet": {
            "running": _count(bots, status="running"),
            "paused": _count(bots, status="paused"),
            "grounded": _count(bots, status="stopped"),
            "training": len([b for b in bots if b.get("stage") in ("backtest", "draft")]),
            "hangar": len([b for b in bots if b.get("status") != "running" and b.get("mode") == "paper"]),
            "paper": _count(bots, mode="paper"),
            "live": _count(bots, mode="live"),
            "total": len(bots),
        },
        "attention": bots[:3],
        "events": [{"id": p["id"], "botId": bots[0]["id"] if bots else None, "botName": bots[0]["name"] if bots else "Bot",
                    "level": "error" if p.get("impactLevel") == "CRITICAL" else "info", "message": p.get("title"), "at": p.get("timestamp")}
                   for p in (snap.get("pins") or [])[:5]],
    }


@app.get("/api/bot-edge")
async def bot_edge() -> Dict[str, Any]:
    rows = []
    for idx, bot in enumerate(_bots()):
        _, symbol, res = _bot_backtest(bot)
        rows.append({
            "rank": idx + 1, "botId": bot["id"], "name": bot["name"], "strategyName": bot.get("strategyName"),
            "symbol": symbol, "timeframe": bot.get("timeframe", "1h"), "status": bot.get("status", "running"),
            "stage": bot.get("stage", "paper"), "accuracy": res["backtest"]["accuracy"],
            "live": {"wins": int(bot.get("wins") or 0), "roundTrips": int(bot.get("roundTrips") or 0), "hitRate": None},
        })
    return {"items": rows}


@app.get("/api/fleet-patterns")
async def fleet_patterns() -> Dict[str, Any]:
    app_state = _state()
    cfg = app_state["harvester"]
    bots = app_state.get("bots") or []
    counts = {"crash": 0, "hype": 0, "squeeze": 0}
    items = []
    scanned = len(bots)
    active = 0
    positions = 0
    for bot in bots:
        if bot.get("status") == "running":
            active += 1
        symbols = bot.get("symbols") or []
        best = None
        breakdown = {"crash": 0, "hype": 0, "squeeze": 0}
        for symbol in symbols:
            series = _bars(symbol, bot.get("timeframe") or cfg.get("timeframe"))
            if len(series) < 20:
                continue
            closes = [float(b["c"]) for b in series[-120:]]
            high, low, last = max(closes), min(closes), closes[-1]
            drawdown = ((high - last) / high * 100) if high else 0.0
            runup = ((last - low) / low * 100) if low else 0.0
            recent = ((last - closes[-6]) / closes[-6] * 100) if len(closes) > 6 and closes[-6] else 0.0
            change = ((last - closes[0]) / closes[0] * 100) if closes[0] else 0.0
            rets = [((closes[i] - closes[i - 1]) / closes[i - 1]) for i in range(1, len(closes)) if closes[i - 1]]
            vol_now = (sum(r * r for r in rets[-20:]) / max(1, len(rets[-20:]))) ** 0.5
            vol_all = (sum(r * r for r in rets) / max(1, len(rets))) ** 0.5
            vol_percentile = round(min(100.0, (vol_now / vol_all * 50) if vol_all else 0.0), 1)
            regime = None
            if drawdown >= 10 and recent <= -2:
                regime = "crash"
            elif runup >= 12 and recent >= 2:
                regime = "hype"
            elif vol_percentile <= 20:
                regime = "squeeze"
            if regime:
                breakdown[regime] += 1
                intensity = round(min(100.0, drawdown if regime == "crash" else runup if regime == "hype" else 100 - vol_percentile), 1)
                candidate = {
                    "regime": regime, "symbol": symbol, "score": intensity,
                    "confidence": round(min(100.0, intensity * 1.2), 1), "intensity": intensity,
                    "changePct": round(change, 3), "recentPct": round(recent, 3),
                    "drawdownPct": round(drawdown, 3), "runupPct": round(runup, 3),
                    "volPercentile": vol_percentile, "spark": [round(c, 3) for c in closes[-20:]],
                }
                if best is None or candidate["score"] > best["score"]:
                    best = candidate
        if not best:
            continue
        for regime, count in breakdown.items():
            counts[regime] += count
        if int(bot.get("openPositions") or 0) > 0:
            positions += 1
        items.append({
            "rank": 0, "botId": bot["id"], "name": bot.get("name"),
            "strategyName": bot.get("strategyName"), "status": bot.get("status", "running"),
            "stage": bot.get("stage", "paper"), "mode": bot.get("mode", "paper"),
            "timeframe": bot.get("timeframe", "1h"), "symbol": best["symbol"],
            "regime": best["regime"], "score": best["score"], "confidence": best["confidence"],
            "intensity": best["intensity"], "positionQty": int(bot.get("position") or 0),
            "others": [], "breakdown": breakdown, "changePct": best["changePct"],
            "recentPct": best["recentPct"], "drawdownPct": best["drawdownPct"],
            "runupPct": best["runupPct"], "volPercentile": best["volPercentile"],
            "volZ": None, "liquidityVacuum": best["volPercentile"] <= 10,
            "evidence": [f"{best['regime']} read on {best['symbol']}"], "spark": best["spark"],
        })
    items.sort(key=lambda item: item["score"], reverse=True)
    for idx, item in enumerate(items):
        item["rank"] = idx + 1
    return {"items": items, "counts": counts, "matched": len(items), "scanned": scanned,
            "active": active, "positions": positions, "bars": 120, "generatedAt": now_ms()}


@app.get("/api/paper-book")
async def paper_book() -> Dict[str, Any]:
    snap = environment.snapshot()
    bots = [b for b in _bots() if b.get("mode") == "paper"]
    totals = _totals(bots)
    return {
        "summary": {"bots": len(bots), "capital": totals["capital"], "equity": totals["equity"], "pnl": totals["pnl"],
                    "realizedPnl": 0, "unrealizedPnl": totals["pnl"], "fees": 0, "fills": 0,
                    "roundTrips": 0, "wins": 0, "winRate": None, "netFunding": 0, "openPositions": 0},
        "equity": [{"label": m["symbol"], "value": m["price"]} for m in snap["markets"]],
        "bots": bots, "funding": [],
    }


@app.get("/api/market")
async def market() -> Dict[str, Any]:
    """Market page payload: stored bars, companies/news, and open paper Banker trades.

    No external feed and no invented values. A symbol with no stored bar has
    price/change = None. "Trending" is stored activity only (bars + pins).
    """
    app_state = _state()
    cfg = app_state["harvester"]
    tf = str(cfg.get("timeframe") or "1m")
    try:
        company_rows = db.query(
            "SELECT ticker, name, sector FROM companies ORDER BY ticker ASC")
        companies = {str(r["ticker"]): dict(r) for r in company_rows}
    except Exception:
        companies = {}
    try:
        pin_rows = db.query(
            "SELECT ticker, COUNT(*) AS pins, MAX(pinned_at) AS latest FROM news_pins GROUP BY ticker")
        pins_by = {str(r["ticker"]): {"pins": int(r["pins"] or 0),
                                      "latest": str(r["latest"]) if r["latest"] else None}
                   for r in pin_rows}
    except Exception:
        pins_by = {}
    try:
        bar_rows = db.query(
            "SELECT symbol, COUNT(*) AS bars, MAX(t) AS latest FROM bars GROUP BY symbol")
        bars_by = {str(r["symbol"]): {"bars": int(r["bars"] or 0), "latest": r["latest"]}
                   for r in bar_rows}
    except Exception:
        bars_by = {}

    watch_symbols = set()
    for symbol in cfg.get("symbols") or []:
        if symbol:
            watch_symbols.add(str(symbol))
    for bot in app_state.get("bots") or []:
        for symbol in bot.get("symbols") or []:
            if symbol:
                watch_symbols.add(str(symbol))
    watch_symbols.update(companies)
    # "MARKET" labels market-wide news; it is not a stock.
    watch_symbols.update(symbol for symbol in pins_by if symbol not in ("", "MARKET"))
    watch_symbols.update(bars_by)

    # Watchlist = current open paper positions with their bot book. Bot list
    # position rows are not exposed by /api/portfolio, so aggregate Banker.
    open_trades = list((app_state.get("banker") or {}).get("open", {}).values())
    holdings: Dict[str, Dict[str, Any]] = {}
    for trade in open_trades:
        symbol = str(trade.get("ticker") or "")
        if not symbol:
            continue
        signed = int(trade.get("shares") or 0)
        if str(trade.get("action") or "").upper() == "SELL":
            signed = -signed
        row = holdings.setdefault(symbol, {"symbol": symbol, "qty": 0,
                                           "entryPrices": [], "actions": [], "trades": 0})
        row["qty"] += signed
        row["entryPrices"].append(float(trade.get("entry_price") or 0))
        row["actions"].append(str(trade.get("action") or ""))
        row["trades"] += 1
        watch_symbols.add(symbol)

    markets: List[Dict[str, Any]] = []
    for symbol in sorted(watch_symbols):
        series = _bars(symbol, tf)
        prices = [float(b["c"]) for b in series if b.get("c") is not None]
        price = prices[-1] if prices else None
        change = None
        if len(prices) >= 2 and prices[-2]:
            change = round((prices[-1] - prices[-2]) / prices[-2] * 100, 4)
        hold = holdings.get(symbol)
        avg_entry = None
        if hold and hold["entryPrices"]:
            avg_entry = round(sum(hold["entryPrices"]) / len(hold["entryPrices"]), 4)
        pin_info = pins_by.get(symbol, {"pins": 0, "latest": None})
        bar_info = bars_by.get(symbol, {"bars": len(series), "latest": series[-1]["t"] if series else None})
        company = companies.get(symbol, {})
        markets.append({
            "symbol": symbol,
            "name": str(company.get("name") or symbol),
            "sector": str(company.get("sector") or ""),
            "price": price,
            "changePct": change,
            # Last closes for the UI sparkline. Stored bars only, so the shape
            # is as real as the price above it.
            "spark": [round(p, 4) for p in prices[-40:]],
            "bars": int(bar_info.get("bars", len(series))),
            "barsLatestAt": bar_info.get("latest"),
            "pins": int(pin_info.get("pins", 0)),
            "pinsLatestAt": pin_info.get("latest"),
            "activity": int(bar_info.get("bars", len(series))) + int(pin_info.get("pins", 0)),
            "heldQty": hold["qty"] if hold else 0,
            "heldTrades": hold["trades"] if hold else 0,
            "avgEntry": avg_entry,
            "actions": hold["actions"] if hold else [],
        })

    watchlist = [m for m in markets if m["heldTrades"] > 0]
    watchlist.sort(key=lambda m: m["symbol"])
    trending = sorted(markets, key=lambda m: (-m["activity"], m["symbol"]))[:10]
    trending = [m for m in trending if m["activity"] > 0]
    return {
        "generatedAt": now_ms(),
        "timeframe": tf,
        "summary": {
            "symbols": len(markets),
            "withBars": sum(1 for m in markets if m["bars"] > 0),
            "heldSymbols": len(watchlist),
            "openTrades": len(open_trades),
            "totalBars": sum(m["bars"] for m in markets),
            "totalPins": sum(m["pins"] for m in markets),
        },
        "watchlist": watchlist,
        "trending": trending,
        "markets": markets,
    }


@app.get("/api/portfolio")
async def portfolio() -> Dict[str, Any]:
    bots = _bots()
    totals = _totals(bots)
    return {
        "summary": {"startingCapital": totals["capital"], "currentEquity": totals["equity"], "launchCapital": totals["capital"],
                    "netPnl": totals["pnl"], "netPnlPct": (totals["pnl"] / totals["capital"] * 100) if totals["capital"] else 0,
                    "realizedPnl": 0, "unrealizedPnl": totals["pnl"], "deposits": 0, "withdrawals": 0,
                    "netFunding": 0, "fees": 0, "grossProfit": max(0, totals["pnl"]), "grossLoss": min(0, totals["pnl"]),
                    "profitFactor": None, "expectedWinRate": None, "roundTrips": 0, "wins": 0,
                    "fills": 0, "bots": len(bots), "activeBots": _count(bots, status="running"),
                    "openPositions": 0},
        "equity": [], "weekly": [], "bots": bots, "positions": [], "transactions": [], "funding": [],
    }


@app.get("/api/search")
async def search(q: str = "") -> Dict[str, Any]:
    query = q.lower().strip()
    if not query:
        return {"bots": [], "strategies": []}
    bots = [{"id": b["id"], "name": b["name"], "strategyName": b.get("strategyName")}
            for b in _bots() if query in b.get("name", "").lower()]
    strategies = [{"key": s["key"], "name": s["name"], "risk": s["risk"]}
                  for s in STRATEGIES if query in s["name"].lower()]
    return {"bots": bots, "strategies": strategies}


@app.get("/api/instruments")
async def instruments() -> Dict[str, Any]:
    return {"contracts": 0, "syncedAt": None, "ttlMs": 0, "underlyings": []}


@app.get("/api/candles")
async def candles(symbol: Optional[str] = None) -> List[Dict[str, Any]]:
    return _bars(symbol, _state()["harvester"].get("timeframe"))


# --- plans / book / toolbox --------------------------------------------------
@app.get("/api/plans")
async def plans() -> Dict[str, Any]:
    return {"items": _state().get("plans") or []}


@app.post("/api/plans")
async def create_plan(payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    app_state = _state()
    plan = {
        "id": f"plan-{now_ms()}", "name": str(payload.get("name") or "Untitled plan"),
        "regime": payload.get("regime", "range"), "strategyKey": payload.get("strategyKey", "momentum"),
        "params": payload.get("params") or {}, "timeframe": payload.get("timeframe"),
        "riskPct": payload.get("riskPct", 25), "note": payload.get("note", ""),
        "source": "custom", "createdAt": now_ms(),
    }
    app_state["plans"] = [plan, *(app_state.get("plans") or [])]
    state.save(app_state)
    return {"playbook": plan}


@app.delete("/api/plans/{pid}")
async def delete_plan(pid: str) -> Dict[str, Any]:
    app_state = _state()
    app_state["plans"] = [p for p in app_state.get("plans") or [] if p["id"] != pid]
    overrides = {k: v for k, v in (app_state.get("bookOverrides") or {}).items() if v != pid}
    app_state["bookOverrides"] = overrides
    state.save(app_state)
    return {"ok": True}


def _toolbox_connectors() -> List[Dict[str, Any]]:
    """Connectors projected from live harvester specs and stored DB evidence."""
    rows = environment.harvester.connectors()
    connectors: List[Dict[str, Any]] = []
    try:
        bar_row = db.query("SELECT COUNT(*) AS bars, COUNT(DISTINCT symbol) AS symbols, MAX(t) AS latest FROM bars")[0]
        pin_row = db.query("SELECT COUNT(*) AS pins, MAX(pinned_at) AS latest FROM news_pins")[0]
        company_row = db.query("SELECT COUNT(*) AS companies, MAX(last_updated) AS latest FROM companies")[0]
        extension_rows = db.query(
            "SELECT id, name, meta FROM extensions WHERE kind = 'connector' ORDER BY name")
    except Exception:
        bar_row = {"bars": 0, "symbols": 0, "latest": None}
        pin_row = {"pins": 0, "latest": None}
        company_row = {"companies": 0, "latest": None}
        extension_rows = []
    uploaded_connectors: List[Dict[str, Any]] = []
    for row in extension_rows:
        try:
            meta = json.loads(row["meta"] or "{}")
        except Exception:
            meta = {}
        uploaded_connectors.append({
            "id": row["id"], "name": row["name"], "file": os.path.basename(str(meta.get("path") or row["name"])),
            "connectionId": meta.get("connectionId"),
        })
    for row in rows:
        name = row.get("name", "")
        ctype = row.get("type", "")
        if ctype == "market_data":
            evidence = {"bars": int(bar_row["bars"] or 0), "symbols": int(bar_row["symbols"] or 0),
                        "barsLatestAt": bar_row["latest"], "source": "harvester"}
            uploaded: List[Dict[str, Any]] = []
        elif ctype == "news":
            evidence = {"pins": int(pin_row["pins"] or 0), "pinsLatestAt": pin_row["latest"]}
            uploaded = []
        elif ctype == "company":
            evidence = {"companies": int(company_row["companies"] or 0), "companiesLatestAt": company_row["latest"]}
            uploaded = uploaded_connectors
        else:
            evidence = {}
            uploaded = []
        connectors.append({
            "name": name, "type": ctype, "transport": row.get("transport", ""),
            "evidence": evidence, "uploaded": uploaded,
        })
    return connectors


@app.get("/api/toolbox")
async def toolbox() -> Dict[str, Any]:
    app_state = _state()
    book = _book_items(app_state)
    uploaded = uploaded_tools.catalog()
    return {"items": _plans(app_state), "bookCoverage": len(book),
            "tools": tools.default_toolbox(), "uploaded": uploaded,
            "strategies": list(tools.STRATEGIES.keys()), "connectors": _toolbox_connectors()}


@app.post("/api/tools/{key}/invoke")
async def invoke_tool(key: str, payload: Dict[str, Any] = Body(default={})) -> Any:
    """Run an uploaded tool module against stored (or supplied) bars."""
    supplied = payload.get("bars")
    if isinstance(supplied, list) and supplied:
        series = supplied
        symbol = payload.get("symbol")
    else:
        symbol = payload.get("symbol") or (_state()["harvester"].get("symbols") or ["AAPL"])[0]
        series = _bars(symbol, payload.get("timeframe"))
    context = {
        "symbol": symbol, "timeframe": payload.get("timeframe"),
        "bars": series, "closes": [b["c"] for b in series if "c" in b],
        "params": payload.get("params") or {},
    }
    try:
        result = tools.invoke_builtin(key, context)
    except uploaded_tools.ToolError:
        try:
            result = uploaded_tools.invoke(key, context)
        except uploaded_tools.ToolError as exc:
            message = str(exc)
            if message.startswith("unknown tool ") and key == message[len("unknown tool "):]:
                return JSONResponse({"error": message}, status_code=404)
            return JSONResponse({"error": message}, status_code=400)
    return {"key": key, "symbol": symbol, "bars": len(series), "result": result}


@app.delete("/api/tools/{key}")
async def delete_tool(key: str) -> Dict[str, Any]:
    """Remove an uploaded tool: its module file and its extensions row."""
    try:
        filename = uploaded_tools.remove(key)
    except uploaded_tools.ToolError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)
    db.execute("DELETE FROM extensions WHERE id = ?", (f"tool:{filename}",))
    return {"ok": True, "removed": filename}


@app.get("/api/book")
async def book() -> Dict[str, Any]:
    return {"items": _book_items(_state())}


@app.get("/api/book/signals")
async def book_signals() -> Dict[str, Any]:
    cfg = _state()["harvester"]
    items = []
    for entry in _book_items(_state()):
        plan = entry["playbook"]
        symbol = (cfg.get("symbols") or ["AAPL"])[0]
        series = _bars(symbol, plan.get("timeframe") or cfg.get("timeframe"))
        signal = 0
        if len(series) > 30:
            signal = 1 if tools.momentum_pct([b["c"] for b in series], 5) and tools.momentum_pct([b["c"] for b in series], 5) > 0 else -1
        items.append({"regime": entry["regime"], "playbookId": plan["id"], "strategyName": entry["strategyName"],
                      "symbol": symbol, "signal": signal, "action": "BUY" if signal > 0 else ("SELL" if signal < 0 else "HOLD")})
    return {"items": items}


@app.post("/api/book/assign")
async def book_assign(payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    app_state = _state()
    regime = payload.get("regime")
    playbook_id = payload.get("playbookId") or payload.get("id")
    if regime and playbook_id:
        app_state["bookOverrides"] = {**(app_state.get("bookOverrides") or {}), regime: playbook_id}
        state.save(app_state)
    return {"ok": True}


@app.post("/api/book/clear")
async def book_clear(payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    app_state = _state()
    overrides = dict(app_state.get("bookOverrides") or {})
    overrides.pop(payload.get("regime"), None)
    app_state["bookOverrides"] = overrides
    state.save(app_state)
    return {"ok": True}


@app.post("/api/book/execute")
async def book_execute(payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    app_state = _state()
    plans = _plans(app_state)
    plan = next((p for p in plans if p["id"] == payload.get("playbookId")), plans[0])
    symbol = payload.get("symbol") or (app_state["harvester"].get("symbols") or ["AAPL"])[0]
    capital = float(payload.get("capital", 10000) or 10000)
    bot = _bot(symbol, f"{plan['name']} · {symbol}", "paper", plan["strategyKey"], random.randint(100, 999))
    bot.update({"capital": capital, "cash": capital, "equity": capital, "initialEquity": capital,
                "timeframe": plan.get("timeframe") or "15m", "params": plan.get("params") or {},
                "lastEvent": f"Executed plan {plan['name']}"})
    app_state["bots"] = [bot, *(app_state.get("bots") or [])]
    state.save(app_state)
    return {"executed": {"plan": plan["name"], "symbol": symbol}}


# --- backtests / training ----------------------------------------------------
@app.get("/api/backtests")
async def backtests() -> Dict[str, Any]:
    items = sorted(_state().get("backtests") or [], key=lambda b: b.get("createdAt", 0), reverse=True)
    used = sum(float(b.get("capital") or 0) for b in items)
    total = 1_000_000
    return {"items": items, "sim": {"total": total, "used": used, "available": max(0, total - used), "limit": total}}


@app.get("/api/backtests/{bid}")
async def backtest_detail(bid: str) -> Optional[Dict[str, Any]]:
    bt = _find(_state().get("backtests"), "id", bid)
    return {"backtest": bt} if bt else None


@app.get("/api/backtests/{bid}/market")
async def backtest_market(bid: str) -> Dict[str, Any]:
    bt = _find(_state().get("backtests"), "id", bid)
    if not bt:
        return {"candles": [], "bars": 0}
    series = _bars(bt.get("symbol"), bt.get("timeframe"))
    selected = [b for b in series if bt.get("from", 0) <= b["t"] <= bt.get("to", 10**20)]
    src = selected or series[-400:]
    return {"candles": [{"t": b["t"], "o": b["o"], "h": b["h"], "l": b["l"], "c": b["c"], "v": b.get("v", 0)} for b in src[-400:]],
            "bars": len(src)}


@app.post("/api/backtests/run")
async def run_backtest(payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    result = environment.hangar.backtest(payload)
    app_state = _state()
    app_state["backtests"] = [result["backtest"], *(app_state.get("backtests") or [])][:100]
    # A bot that ran a backtest grows its experience from the replayed trades.
    if payload.get("botId"):
        bots = app_state.get("bots") or []
        for idx, bot in enumerate(bots):
            if bot.get("id") == payload["botId"]:
                bots[idx] = {**bot, "experience": experience.observe_backtest(bot.get("experience"), result, now_ms())}
                break
    state.save(app_state)
    await environment.bus.publish("backtest:completed", {"id": result["backtest"]["id"]})
    return result


@app.delete("/api/backtests/{bid}")
async def delete_backtest(bid: str) -> Dict[str, Any]:
    app_state = _state()
    app_state["backtests"] = [b for b in app_state.get("backtests") or [] if b["id"] != bid]
    state.save(app_state)
    return {"ok": True}


@app.post("/api/training/optimize")
async def training_optimize(payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    app_state = _state()
    cfg = app_state["harvester"]
    bot = next((b for b in app_state.get("bots") or [] if b.get("id") == payload.get("botId")), None)
    symbol = payload.get("symbol") or ((bot or {}).get("symbols") or [None])[0] or (cfg.get("symbols") or ["AAPL"])[0]
    timeframe = payload.get("timeframe") or (bot or {}).get("timeframe") or cfg.get("timeframe", "1m")
    rules = payload.get("rules") if isinstance(payload.get("rules"), dict) else None
    if not rules and (bot or {}).get("params", {}).get("rules"):
        try:
            rules = json.loads(bot["params"]["rules"])
        except Exception:
            rules = None
    strategy_key = payload.get("strategyKey") or (bot or {}).get("strategyKey") or "momentum"
    base = payload.get("baseParams") or (bot or {}).get("params") or {}
    bars = db.load_bars(symbol, timeframe) or db.load_bars(symbol, cfg.get("timeframe", "1m"))
    label = payload.get("label") or (bot or {}).get("name") or "New config"
    try:
        result = engine.optimize(
            bars, symbol, timeframe,
            "custom" if rules else strategy_key,
            str((rules or {}).get("name") or payload.get("strategyName") or strategy_key),
            base, payload.get("vary") or [], payload.get("objective", "sharpe"), rules,
            label=label, days=int(payload.get("days") or 365 * 5),
        )
        return result
    except ValueError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=400)


# --- connections -------------------------------------------------------------
@app.get("/api/connections")
async def connections() -> Dict[str, Any]:
    app_state = _state()
    cfg = redact_config(app_state["harvester"])
    items = [
        {"id": "conn-alpaca", "name": "Alpaca Market Data (backend)", "exchange": "Alpaca",
         "keyMasked": cfg["alpaca"].get("keyId") or "not set", "mode": "paper", "environment": "sandbox", "createdAt": now_ms()},
        {"id": "conn-finnhub", "name": "Finnhub News (backend)", "exchange": "Finnhub",
         "keyMasked": cfg["finnhub"].get("token") or "not set", "mode": "paper", "environment": "sandbox", "createdAt": now_ms()},
        {"id": "conn-sec", "name": "SEC EDGAR (backend)", "exchange": "SEC EDGAR",
         "keyMasked": "public", "mode": "paper", "environment": "production", "createdAt": now_ms()},
        *(app_state.get("connections") or []),
    ]
    exchanges = list(dict.fromkeys([*EXCHANGES, *(item.get("exchange") for item in items if item.get("exchange"))]))
    return {"items": items, "exchanges": exchanges}


@app.post("/api/connections/test")
async def test_connection(payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    cfg = _state()["harvester"]
    ok = bool(cfg.get("alpaca", {}).get("keyId") or os.environ.get("ALPACA_API_KEY_ID"))
    return {"ok": ok, "message": "Keys are held server-side. Save config and Start Harvester to ingest live data." if ok else "Alpaca keys not configured yet (set ALPACA_API_KEY_ID / ALPACA_API_SECRET_KEY)."}


@app.post("/api/connections/add-demo")
async def add_demo_connections() -> Dict[str, Any]:
    app_state = _state()
    existing = {item.get("id") for item in app_state.get("connections") or []}
    demos = [
        {"id": "conn-demo-alpaca", "name": "Alpaca paper (demo)", "exchange": "Alpaca", "keyMasked": "demo••••01",
         "mode": "paper", "environment": "sandbox", "createdAt": now_ms(), "source": "demo"},
        {"id": "conn-demo-binance", "name": "Binance testnet (demo)", "exchange": "Binance", "keyMasked": "demo••••02",
         "mode": "paper", "environment": "sandbox", "createdAt": now_ms(), "source": "demo"},
    ]
    added = [item for item in demos if item["id"] not in existing]
    if added:
        app_state["connections"] = [*(app_state.get("connections") or []), *added]
        state.save(app_state)
    return {"added": len(added), "items": added}


@app.post("/api/connections")
async def create_connection(payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    app_state = _state()
    item = {
        "id": f"conn-{now_ms()}",
        "name": str(payload.get("name") or "Connection"),
        "exchange": str(payload.get("exchange") or "Alpaca"),
        "keyMasked": _connection_key_mask(payload.get("apiKey")),
        "mode": str(payload.get("mode") or "paper"),
        "environment": str(payload.get("environment") or "production"),
        "createdAt": now_ms(), "source": "manual",
    }
    app_state["connections"] = [*(app_state.get("connections") or []), item]
    state.save(app_state)
    await environment.bus.publish("connection:created", {"id": item["id"], "name": item["name"]})
    return {"ok": True, "connection": item}


@app.patch("/api/connections/{cid}")
async def update_connection(cid: str, payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    app_state = _state()
    for idx, item in enumerate(app_state.get("connections") or []):
        if item.get("id") != cid:
            continue
        updated = {**item, **{k: v for k, v in payload.items() if k in ("name", "exchange", "mode", "environment")}}
        if payload.get("apiKey"):
            updated["keyMasked"] = _connection_key_mask(payload["apiKey"])
        app_state["connections"][idx] = updated
        state.save(app_state)
        return {"ok": True, "connection": updated}
    return JSONResponse({"error": "not found"}, status_code=404)


@app.delete("/api/connections/{cid}")
async def delete_connection(cid: str) -> Dict[str, Any]:
    app_state = _state()
    before = len(app_state.get("connections") or [])
    app_state["connections"] = [item for item in app_state.get("connections") or [] if item.get("id") != cid]
    grounded = 0
    bots = app_state.get("bots") or []
    for idx, bot in enumerate(bots):
        if bot.get("connectionId") != cid and cid not in (bot.get("venueIds") or []):
            continue
        updated = {**bot, "connectionId": None,
                   "venueIds": [v for v in (bot.get("venueIds") or []) if v != cid],
                   "updatedAt": now_ms()}
        if updated.get("mode") == "live":
            updated.update({"mode": "paper", "stage": "paper", "lastEvent": "Ground to paper: connection deleted"})
            grounded += 1
        bots[idx] = updated
    app_state["bots"] = bots
    state.save(app_state)
    return {"grounded": grounded, "removed": before - len(app_state["connections"])}


# --- extensions / uploads ----------------------------------------------------
@app.get("/api/extensions")
async def extensions() -> Dict[str, Any]:
    rows = db.query("SELECT id, kind, name, meta, active FROM extensions ORDER BY kind, name")
    return {"items": [dict(r) for r in rows],
            "plugins": environment.plugin_manager.list_plugins(),
            "connectors": environment.harvester.connectors(),
            "tools": tools.default_toolbox(), "strategies": list(tools.STRATEGIES.keys()),
            "customAgents": _state().get("customAgents") or []}


EXCHANGES = ["Alpaca", "Finnhub", "SEC EDGAR", "Interactive Brokers", "Binance", "Coinbase", "Upstox"]


def _connection_key_mask(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return "not set"
    return f"{text[:4]}••••{text[-2:]}" if len(text) > 8 else "••••••"


async def _store_upload(kind: str, file: UploadFile) -> Dict[str, Any]:
    filename = os.path.basename(file.filename or f"{kind}.bin")
    data = await file.read()
    if len(data) > 2_000_000:
        return JSONResponse({"error": "file too large"}, status_code=413)
    return await _register_upload(kind, filename, data)


CONNECTOR_REQUIRED = ("name", "exchange", "type", "transport")


def _connector_spec(data: bytes) -> Dict[str, Any]:
    """Parse a connector spec, failing loudly on bad JSON or missing fields."""
    try:
        spec = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"connector spec is not valid JSON: {exc}") from exc
    if not isinstance(spec, dict):
        raise ValueError("connector spec must be a JSON object")
    missing = [field for field in CONNECTOR_REQUIRED if not str(spec.get(field) or "").strip()]
    if missing:
        raise ValueError("connector spec is missing required fields: " + ", ".join(missing))
    return spec


async def _register_upload(kind: str, filename: str, data: bytes) -> Dict[str, Any]:
    spec: Optional[Dict[str, Any]] = None
    if kind == "connector":
        try:
            spec = _connector_spec(data)
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
    folder = os.path.join(UPLOAD_ROOT, kind)
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, filename)
    with open(path, "wb") as handle:
        handle.write(data)
    if kind == "tool":
        # A tool only counts once it is importable with a run(context) entry
        # point — reject anything the toolbox could never invoke.
        try:
            uploaded_tools.validate(path)
        except uploaded_tools.ToolError as exc:
            os.remove(path)
            return JSONResponse({"error": f"{filename} is not an invocable tool: {exc}"}, status_code=400)
    meta: Dict[str, Any] = {"path": path, "bytes": len(data)}
    registered: Optional[Dict[str, Any]] = None
    # A connector upload is also a routing connection: register the validated
    # spec so the Connectors page and live bots can use it.
    if kind == "connector" and spec is not None:
        app_state = _state()
        registered = {
            "id": f"conn-upload-{now_ms()}",
            "name": str(spec["name"]),
            "exchange": str(spec["exchange"]),
            "keyMasked": _connection_key_mask(spec.get("apiKey")),
            "mode": str(spec.get("mode") or "paper"),
            "environment": str(spec.get("environment") or "sandbox"),
            "createdAt": now_ms(), "source": "upload", "file": filename,
            "type": str(spec["type"]),
            "transport": str(spec["transport"]),
        }
        app_state["connections"] = [*(app_state.get("connections") or []), registered]
        state.save(app_state)
        meta["connectionId"] = registered["id"]
    db.execute("INSERT INTO extensions (id, kind, name, meta, active) VALUES (?,?,?,?,1) "
               "ON CONFLICT(id) DO UPDATE SET meta=excluded.meta, active=1",
               (f"{kind}:{filename}", kind, filename, json.dumps(meta)))
    await environment.bus.publish("extension:registered", {"kind": kind, "name": filename})
    return {"status": "registered", "kind": kind, "filename": filename, "connection": registered}


@app.post("/api/upload/tool")
async def upload_tool(file: UploadFile = File(...)) -> Dict[str, Any]:
    return await _store_upload("tool", file)


GITHUB_RAW_HOSTS = {"raw.githubusercontent.com", "gist.githubusercontent.com"}


def _github_raw_url(url: str) -> str:
    """Normalise a GitHub file link (blob page or raw link) to its raw content URL."""
    parsed = urllib.parse.urlparse(url.strip())
    if parsed.scheme not in ("http", "https"):
        raise ValueError("GitHub link must start with https://")
    host = (parsed.hostname or "").lower()
    parts = [part for part in parsed.path.split("/") if part]
    if not parts:
        raise ValueError("GitHub link has no file path")
    if host in GITHUB_RAW_HOSTS:
        return urllib.parse.urlunparse(parsed._replace(query="", fragment=""))
    if host not in ("github.com", "www.github.com"):
        raise ValueError("Only GitHub links are supported")
    # https://github.com/<owner>/<repo>/(blob|raw)/<ref>/<path...>
    if len(parts) < 5 or parts[2] not in ("blob", "raw"):
        raise ValueError("Use a file link: github.com/<owner>/<repo>/blob/<ref>/<path>")
    owner, repo, _, ref, *rest = parts
    return f"https://raw.githubusercontent.com/{owner}/{repo}/{ref}/{('/'.join(rest))}"


@app.post("/api/upload/tool/github")
async def upload_tool_from_github(payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    """Register a tool module by fetching it from a GitHub file URL."""
    url = str(payload.get("url") or "").strip()
    try:
        raw_url = _github_raw_url(url)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    try:
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
            response = await client.get(raw_url, headers={"Accept": "text/plain"})
    except httpx.HTTPError as exc:
        return JSONResponse({"error": f"GitHub fetch failed: {exc}"}, status_code=502)
    if response.status_code != 200:
        return JSONResponse({"error": f"GitHub returned {response.status_code} for that file"},
                            status_code=502)
    data = response.content
    if len(data) > 2_000_000:
        return JSONResponse({"error": "file too large"}, status_code=413)
    filename = os.path.basename(urllib.parse.urlparse(raw_url).path) or "tool.py"
    result = await _register_upload("tool", filename, data)
    result.update({"source": "github", "url": url})
    return result


@app.post("/api/upload/strategy")
async def upload_strategy(file: UploadFile = File(...)) -> Dict[str, Any]:
    return await _store_upload("strategy", file)


@app.post("/api/upload/plugin")
async def upload_plugin(file: UploadFile = File(...)) -> Dict[str, Any]:
    return await _store_upload("plugin", file)


@app.post("/api/upload/connector")
async def upload_connector(file: UploadFile = File(...)) -> Dict[str, Any]:
    return await _store_upload("connector", file)


@app.post("/api/bots/spawn")
async def spawn_agent(payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    app_state = _state()
    name = str(payload.get("name") or "CustomAgent")
    agent_type = str(payload.get("agent_type") or payload.get("type") or "custom")
    custom = app_state.setdefault("customAgents", [])
    if not any(a.get("name") == name for a in custom):
        custom.append({"name": name, "agent_type": agent_type, "createdAt": now_ms()})
    state.save(app_state)
    await environment.bus.publish("agent:spawned", {"name": name, "type": agent_type})
    return {"status": "spawned", "agent": name, "type": agent_type}


# --- websocket ---------------------------------------------------------------
@app.websocket("/api/ws")
async def websocket_endpoint(ws: WebSocket) -> None:
    await ws.accept()
    queue: asyncio.Queue = asyncio.Queue(maxsize=500)

    def on_event(event: Dict[str, Any]) -> None:
        try:
            queue.put_nowait(event)
        except asyncio.QueueFull:
            pass

    environment.bus.subscribe("*", on_event)
    try:
        await ws.send_text(json.dumps({"type": "snapshot", "data": environment.snapshot()}))
        while True:
            try:
                event = await asyncio.wait_for(queue.get(), timeout=10.0)
                await ws.send_text(json.dumps({"type": event["type"], "data": event["data"], "timestamp": event["timestamp"]}, default=str))
            except asyncio.TimeoutError:
                await ws.send_text(json.dumps({"type": "heartbeat", "data": {"time": now_ms()}}))
    except WebSocketDisconnect:
        pass
    except Exception:
        pass


# --- pluggable UI/UX shells ---------------------------------------------------
@app.get("/api/shells")
async def list_shells() -> Dict[str, Any]:
    return {"active": shell_manager.active_shell_name, "available": shell_manager.available_shells()}


@app.post("/api/shell/switch")
async def switch_shell(name: str = Query(...)) -> Dict[str, Any]:
    ok = shell_manager.set_active_shell(name)
    return {"status": "success" if ok else "failed", "active_shell": shell_manager.active_shell_name}


@app.get("/", response_class=HTMLResponse)
async def serve_ui() -> HTMLResponse:
    """Serves the currently active pluggable UI/UX shell."""
    return shell_manager.render_active_shell()


@app.get("/{path:path}", response_class=HTMLResponse)
async def serve_spa(path: str) -> HTMLResponse:
    """SPA fallback for the active shell (API routes are matched first)."""
    if path.startswith("api"):
        return JSONResponse({"detail": "Not Found"}, status_code=404)
    return shell_manager.render_active_shell()
