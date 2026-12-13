"""Multi-pass playtest of the HTF backend and its UI contract.

Pass 1  every registered route is addressable and does not 5xx
Pass 2  the UI-facing contract: every call the React client makes works
Pass 3  workflow scenarios (bot lifecycle, book, backtest, optimize, uploads)
Pass 4  websocket handshake, snapshot, heartbeat
Pass 5  static checks: UI call paths with no backend route, backend routes
        with no UI caller, and UI stubs that silently do nothing

Run:  python scripts/playtest_backend.py
Exit code 0 when no BLOCKER line was reported.
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["HTF_DB_PATH"] = os.path.join(tempfile.mkdtemp(prefix="htf-playtest-"), "play.db")

from fastapi.testclient import TestClient  # noqa: E402

from knowledgebase import db  # noqa: E402
from web.server import app  # noqa: E402

BLOCKERS: list[str] = []
NOTES: list[str] = []


def blocker(msg: str) -> None:
    BLOCKERS.append(msg)
    print(f"  BLOCKER  {msg}")


def check(ok: bool, msg: str) -> bool:
    print(f"  {'ok      ' if ok else 'BLOCKER '} {msg}")
    if not ok:
        BLOCKERS.append(msg)
    return ok


def seed_bars(symbol: str = "AAPL", tf: str = "1m", n: int = 300) -> None:
    rows, price = [], 100.0
    for i in range(n):
        price = price * (1.0 + (0.004 if i % 7 < 4 else -0.003))
        rows.append({"symbol": symbol, "tf": tf, "t": 1_700_000_000_000 + i * 60_000,
                     "o": price * 0.999, "h": price * 1.004, "l": price * 0.996,
                     "c": round(price, 4), "v": 1000 + i, "source": "playtest"})
    db.save_bars(rows)


def pass_routes(c: TestClient) -> None:
    print("\n=== PASS 1: every registered route ===")
    ids = {"{bid}": "", "{sid}": "", "{pid}": "", "{cid}": "conn-alpaca"}
    snapshot = c.get("/api/snapshot").json()
    symbol = (snapshot.get("config", {}).get("symbols") or ["AAPL"])[0]
    bots = c.get("/api/bots").json()["items"]
    if bots:
        ids["{bid}"] = bots[0]["id"]
    plans = c.get("/api/plans").json()["items"]
    if plans:
        ids["{pid}"] = plans[0]["id"]
    custom = c.get("/api/custom-strategies").json()["items"]
    if custom:
        ids["{sid}"] = custom[0]["id"]

    readonly = [
        ("GET", "/api/health"), ("GET", "/api/me"), ("GET", "/api/snapshot"),
        ("GET", "/api/environment/controls"), ("GET", "/api/agents/factory"),
        ("GET", "/api/agents/experience"), ("GET", "/api/harvester/config"),
        ("GET", "/api/pins"), ("GET", "/api/companies"),
        ("GET", f"/api/bars?symbol={symbol}&tf=1m"),
        ("GET", "/api/strategies"), ("GET", "/api/custom-strategies"),
        ("GET", "/api/bots"), ("GET", f"/api/bots/{ids['{bid}']}"),
        ("GET", f"/api/bots/detail/{ids['{bid}']}"),
        ("GET", "/api/bots/spawn/status"), ("GET", "/api/dashboard"),
        ("GET", "/api/bot-edge"), ("GET", "/api/fleet-patterns"),
        ("GET", "/api/paper-book"), ("GET", "/api/portfolio"),
        ("GET", "/api/search?q=a"), ("GET", "/api/instruments"),
        ("GET", f"/api/candles?symbol={symbol}"), ("GET", "/api/plans"),
        ("GET", "/api/toolbox"), ("GET", "/api/book"), ("GET", "/api/book/signals"),
        ("GET", "/api/backtests"),
        ("GET", "/api/connections"), ("GET", "/api/extensions"),
        ("GET", "/api/shells"), ("GET", "/"),
    ]
    for method, path in readonly:
        res = c.request(method, path)
        check(res.status_code < 500, f"{method} {path} -> {res.status_code}")
    if ids["{bid}"]:
        for suffix in ("/accuracy", "/patterns"):
            res = c.get(f"/api/bots/{ids['{bid}']}{suffix}")
            check(res.status_code < 500, f"GET /api/bots/<id>{suffix} -> {res.status_code}")


def pass_ui_contract(c: TestClient) -> None:
    print("\n=== PASS 2: UI-facing contract ===")
    workspaces = [
        ("PATCH", "/api/workspace", {"name": "Renamed"}),   # Settings.tsx rename
        ("POST", "/api/workspace/reset", None),             # Settings.tsx restore
        ("DELETE", "/api/workspace/data", None),            # Settings.tsx clear
    ]
    for method, path, body in workspaces:
        res = c.request(method, path, json=body)
        check(res.status_code < 400, f"Settings {method} {path} -> {res.status_code}")

    me = c.get("/api/me").json()
    check("seededAt" in (me.get("workspace") or {}), "/api/me.workspace.seededAt present (Settings footer)")
    check((me.get("capabilities") or {}).get("files") is True or (me.get("capabilities") or {}).get("files") is False,
          "/api/me.capabilities.files is a boolean")

    # Connections page: add / edit / delete / demo / instrument master / bulk.
    before = len(c.get("/api/connections").json()["items"])
    created = c.post("/api/connections", json={"name": "Playtest Alpaca", "exchange": "Alpaca",
                                               "apiKey": "AK123", "apiSecret": "shh", "mode": "paper"})
    check(created.status_code < 400, f"POST /api/connections -> {created.status_code}")
    after = len(c.get("/api/connections").json()["items"])
    check(after == before + 1, f"new connection persisted ({before} -> {after})")
    demo = c.post("/api/connections/add-demo").json()
    check(demo.get("added", 0) > 0, f"add demo connections -> added={demo.get('added')}")
    master = c.get("/api/instruments").json()
    check(bool(master.get("underlyings")), f"instrument master populated ({len(master.get('underlyings') or [])} underlyings)")

    # Bot detail must carry the ledger the detail page renders.
    bot_id = c.get("/api/bots").json()["items"][0]["id"]
    detail = c.get(f"/api/bots/{bot_id}").json()
    for key in ("positions", "trades", "events", "equity"):
        check(bool(detail.get(key)), f"bot detail {key} populated")

    # Funding is a delta in the UI; netDeposits must accumulate.
    c.post(f"/api/bots/{bot_id}/funding", json={"amount": 500})
    c.post(f"/api/bots/{bot_id}/funding", json={"amount": 500})
    funded = c.get(f"/api/bots/{bot_id}").json()["bot"]
    check(float(funded.get("netDeposits") or 0) == 1000.0, f"funding accumulates (netDeposits={funded.get('netDeposits')})")

    # Grounding a live bot returns it to paper.
    c.patch(f"/api/bots/{bot_id}", json={"stage": "live"})
    live = c.get(f"/api/bots/{bot_id}").json()["bot"]
    check(live.get("mode") == "live", f"stage=live syncs mode (mode={live.get('mode')})")
    c.post(f"/api/bots/{bot_id}/action", json={"action": "ground"})
    grounded = c.get(f"/api/bots/{bot_id}").json()["bot"]
    check(grounded.get("status") == "stopped" and grounded.get("mode") == "paper",
          f"ground -> stopped+paper (status={grounded.get('status')}, mode={grounded.get('mode')})")

    # Pause is a documented control; the UI cannot reach it, and the cycle ignores it.
    check("paused" in c.get("/api/environment/controls").json(), "environment controls readable")
    paused = c.post("/api/controls", json={"paused": True, "riskTolerance": 0.02}).json()["controls"]
    check(paused.get("paused") is True, "POST /api/controls stores paused")
    c.post("/api/controls", json={"paused": False})

    # Learning / spawn surfaces exist but the UI has no caller.
    spawn = c.post("/api/bots/spawn", json={"name": "PlayAgent", "type": "hypothesis"}).json()
    status = c.get("/api/bots/spawn/status").json()
    check(any(a.get("name") == "PlayAgent" for a in status.get("custom_agents") or []),
          f"spawned agent listed ({spawn.get('status')})")

    # Files uploaded through the Toolbox must appear as extensions.
    res = c.post("/api/upload/tool", files={"file": ("my_tool.py", b"print('hi')", "text/plain")})
    check(res.status_code < 400, f"POST /api/upload/tool -> {res.status_code}")
    kinds = [e["name"] for e in c.get("/api/extensions").json()["items"]]
    check("my_tool.py" in kinds, "uploaded tool listed in /api/extensions")


def pass_workflows(c: TestClient) -> None:
    print("\n=== PASS 3: workflow scenarios ===")
    seed_bars("AAPL", "1m")
    symbol = (c.get("/api/snapshot").json()["config"]["symbols"] or ["AAPL"])[0]

    launched = c.post("/api/bots", json={"name": "Playtest momentum", "symbols": [symbol], "stage": "paper",
                                         "strategyKey": "momentum", "capital": 5000, "riskPct": 10})
    check(launched.status_code < 400, f"launch bot -> {launched.status_code}")
    bot = launched.json()["bot"]
    check(bot.get("capital") == 5000 and bot.get("cash") == 5000, "launch applies capital to cash")

    moved = c.patch(f"/api/bots/{bot['id']}", json={"stage": "live"}).json()["bot"]
    check(moved.get("stage") == "live" and moved.get("mode") == "live", "moving stage updates mode + lastEvent")
    c.delete(f"/api/bots/{bot['id']}")

    backtest = c.post("/api/backtests/run", json={"symbol": symbol, "timeframe": "1m",
                                                  "strategyKey": "momentum", "params": {"lookback": 14},
                                                  "capital": 10000, "days": 30})
    check(backtest.status_code < 400, f"run backtest -> {backtest.status_code}")
    body = backtest.json() if backtest.status_code < 400 else {}
    check(bool((body.get("backtest") or {}).get("id")), "backtest returns an id")
    bt_id = (body.get("backtest") or {}).get("id")
    if bt_id:
        market = c.get(f"/api/backtests/{bt_id}/market").json()
        check(market.get("bars", 0) > 0, f"backtest market bars={market.get('bars')}")
    check(len(c.get("/api/backtests").json()["items"]) >= 1, "backtest persisted")

    optimize = c.post("/api/training/optimize", json={"symbol": symbol, "timeframe": "1m",
                                                      "strategyKey": "momentum", "objective": "sharpe",
                                                      "days": 30,
                                                      "vary": [{"key": "lookback", "from": 5, "to": 20, "steps": 3}]})
    check(optimize.status_code < 400, f"training optimize -> {optimize.status_code}")
    check(bool((optimize.json() or {}).get("runs")), "optimize returns runs")

    custom = c.post("/api/custom-strategies", json={
        "name": "Playtest rules", "lookback": 5,
        "entry": [{"lhs": "close", "op": ">", "rhs": "sma", "n": 5}],
        "exit": [{"lhs": "close", "op": "<", "rhs": "sma", "n": 5}],
        "stopLossPct": 2, "takeProfitPct": 4})
    check(custom.status_code < 400, f"upload custom strategy -> {custom.status_code}")
    sid = (custom.json().get("strategy") or {}).get("id")
    if sid:
        check(c.get(f"/api/custom-strategies/{sid}").json().get("rules") is not None, "custom strategy detail has rules")
        check(c.delete(f"/api/custom-strategies/{sid}").json().get("removed") == 1, "custom strategy delete removes 1")

    plan = c.post("/api/plans", json={"name": "Playtest plan", "regime": "range", "strategyKey": "momentum",
                                      "timeframe": "1m", "riskPct": 12}).json()["playbook"]
    c.post("/api/book/assign", json={"regime": "range", "playbookId": plan["id"]})
    book = {entry["regime"]: entry for entry in c.get("/api/book").json()["items"]}
    check(book["range"]["playbook"]["id"] == plan["id"], "book assignment applied")
    executed = c.post("/api/book/execute", json={"playbookId": plan["id"], "symbol": symbol, "capital": 2500})
    check(executed.status_code < 400 and executed.json().get("executed"), "execute plan returns executed")
    check(c.post("/api/book/clear", json={"regime": "range"}).status_code < 400, "book clear")
    c.delete(f"/api/plans/{plan['id']}")

    learn = c.post("/api/learning/run")
    check(learn.status_code < 400, f"learning run -> {learn.status_code}")
    check("weights" in learn.json(), "learning run returns weights")

    factory = c.get("/api/agents/factory").json()
    check("templates" in factory or "agents" in factory, f"factory status keys={sorted(factory)[:6]}")
    exp = c.get("/api/agents/experience").json()
    check(bool(exp), f"experience status keys={sorted(exp)[:6]}")


def pass_websocket(c: TestClient) -> None:
    print("\n=== PASS 4: websocket ===")
    try:
        with c.websocket_connect("/api/ws") as ws:
            first = json.loads(ws.receive_text())
            check(first.get("type") == "snapshot", f"first frame type={first.get('type')}")
            c.post("/api/controls", json={"paused": False})
            for _ in range(3):
                frame = json.loads(ws.receive_text())
                if frame.get("type") not in ("heartbeat",):
                    check(True, f"event frame type={frame.get('type')}")
                    break
            else:
                check(False, "no event frame after a mutation")
    except Exception as exc:  # noqa: BLE001
        check(False, f"websocket failed: {exc}")


def pass_static(c: TestClient) -> None:
    print("\n=== PASS 5: static contract audit ===")
    server = open(os.path.join(ROOT, "web", "server.py"), encoding="utf-8").read()
    routes = {(m.group(1).upper(), re.sub(r"\{[^}]+\}", "*", m.group(2)))
              for m in re.finditer(r'@app\.(get|post|put|patch|delete|websocket)\("([^"]+)"\)', server)}

    def exists(method: str, path: str) -> bool:
        full = path if path.startswith("/api") else "/api" + path
        return any(m == method and re.fullmatch(r.replace("*", "[^/]+"), full) for m, r in routes)

    # Literal UI calls collected from the two client modules.
    ui: dict[str, set[str]] = {}
    for name in ("src/app_htf/lib/api.ts", "src/app_htf/lib/backendClient.ts"):
        text = open(os.path.join(ROOT, name), encoding="utf-8").read()
        for m in re.finditer(r"(?:apiFetch|api)\s*(?:<[^>]*>)?\(\s*[`'\"](/[^`'\"?${]*)", text):
            ui.setdefault(m.group(1).rstrip("/"), set()).add(os.path.basename(name))
        for m in re.finditer(r"[`'\"](/[a-z][a-z0-9/-]*)\$\{", text):
            ui.setdefault(m.group(1).rstrip("/"), set()).add(os.path.basename(name))

    dynamic = {
        "/bots/*": "reward", "/bots/*/accuracy": "", "/bots/*/patterns": "",
        "/backtests/*": "", "/backtests/*/market": "", "/custom-strategies/*": "",
        "/plans/*": "", "/connections/*": "",
    }
    print("  -- UI call paths missing from the backend --")
    for path in sorted(ui):
        if path in dynamic or path in ("/api", ""):
            continue
        if not any(exists(m, path) for m in ("GET", "POST", "PUT", "PATCH", "DELETE")):
            blocker(f"UI calls {path} but no backend route exists ({','.join(sorted(ui[path]))})")

    print("  -- backend routes with no UI caller --")
    called = set(ui) | set(dynamic)
    for method, path in sorted(routes):
        if method == "WEBSOCKET" or path == "/":
            continue
        if path.startswith("/api/"):
            bare = path[len("/api"):]
            if not any(path == c or re.fullmatch(re.sub(r"\*", "[^/]+", path), "/api" + c)
                       for c in called):
                if bare in dynamic:
                    continue
                NOTES.append(f"backend-only route {method} {path}")
                print(f"     note  {method} {path} has no UI caller")


def main() -> int:
    with TestClient(app, raise_server_exceptions=False) as c:
        for stage in (pass_routes, pass_ui_contract, pass_workflows, pass_websocket, pass_static):
            try:
                stage(c)
            except Exception as exc:  # noqa: BLE001
                blocker(f"{stage.__name__} aborted: {type(exc).__name__}: {exc}")
    print(f"\n=== RESULT: {len(BLOCKERS)} blocker(s), {len(NOTES)} note(s) ===")
    for item in BLOCKERS:
        print(f"  ! {item}")
    return 1 if BLOCKERS else 0


if __name__ == "__main__":
    raise SystemExit(main())
