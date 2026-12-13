# Python expert-system backend (HTF shell)

The HTF UI/UX shell (`src/app_htf`) is unchanged. Its data/mutation contract
(`src/app_htf/lib/api.ts`) now calls a Python backend that owns the core
components and connections ported from `E:\demo2\upgraded expert system`.

```
UI shell → src/app_htf/lib/api.ts → /api (Vite proxy) → web/server.py
                                                    ├── environment/ (EventBus, plugins, state)
                                                    ├── knowledgebase/ (Librarian + SQLite KB)
                                                    ├── harvester/ (Screener + apis/ connectors)
                                                    ├── hangar/ (InferenceEngine, agents/, toolbox/)
                                                    └── web/shell_manager.py (pluggable UI shells)
```

The package layout mirrors `E:\demo2\upgraded expert system`: `environment/`,
`knowledgebase/`, `harvester/`, `hangar/`, `web/`, `data/`, `run.py` and
`test_system.py` at the project root.

## Run

```bash
# terminal 1 — server (authoritative core, keys held here, serves the built shell)
python run.py --server            # http://127.0.0.1:8000
python run.py --cli --ticker AAPL # one-shot multi-agent cycle

# terminal 2 — UI shell (dev proxy forwards /api and the WS)
npm run dev                       # http://127.0.0.1:5173
```

`npm run build` still builds the static shell. `npm run preview` proxies `/api`
to the backend as well.

## Provider keys

Set these in the environment (or the backend process environment) before
starting the backend. They are never sent to the browser and are redacted in
`GET /api/harvester/config`.

| Variable | Purpose |
| --- | --- |
| `ALPACA_API_KEY_ID` | Alpaca market data |
| `ALPACA_API_SECRET_KEY` | Alpaca market data |
| `ALPACA_FEED` | `iex` (default) or `sip` |
| `FINNHUB_API_KEY` | Finnhub company news |
| `FINNHUB_POLL_MS` | News poll interval (default 60000) |
| `SEC_USER_AGENT` | Required SEC EDGAR user agent |
| `HTF_DB_PATH` | SQLite path (default `data/knowledgebase.db`) |
| `HTF_BACKEND_PORT` | Backend port (default 8000) |
| `HTF_TIMEFRAME` | Default harvester timeframe |

The old Node proxy (`proxy/local-proxy.mjs`) is no longer on the request path;
ingestion and key storage now live in the backend.

## Storage

- **Authoritative:** SQLite `data/knowledgebase.db` — companies,
  news pins, market telemetry, historic bars, app state (bots, plans,
  backtests, custom strategies, config, learned weights, agent pipeline, paper
  banker book), extension registry.
- **Client mirror (preserved):** `htf-app-db` (config/state/weights/pipeline/pins),
  `htf-historic-db` (bars), `htf-company-db` (companies). `api.ts` writes
  snapshots/bars/companies through as they load; the backend always wins.
  `src/env/db/` is the only browser-side module left; the old in-browser core
  (`src/env/core`, `src/env/harvester`, `src/env/runtime.ts`) was removed when
  the Python core took over.

## Core parity

| Upgraded component | Module |
| --- | --- |
| EventBus | `environment/event_bus.py` |
| Environment orchestrator | `environment/environment.py` |
| Plugin manager / plugins | `environment/plugin_manager.py`, `environment/plugins/` |
| App state, provider config | `environment/state.py`, `environment/config.py` |
| Librarian / KnowledgeBase | `knowledgebase/librarian.py`, `knowledgebase/db.py` |
| Harvester + connectors | `harvester/harvester.py`, `harvester/apis/` |
| Screener (authenticity + Jaccard dedup) | `harvester/screener.py` |
| Hangar | `hangar/hangar.py` |
| InferenceEngine (forward + backward) | `hangar/inference_engine.py` |
| Quant / Tracker / Hypothesist / Banker / Critic | `hangar/agents/core_agents.py` |
| Toolbox / tools / strategies / CustomRules DSL | `hangar/toolbox/toolbox.py`, `toolbox/tools/`, `toolbox/strategies/` |
| Backtest + optimizer | `hangar/engine.py` |
| REST + WebSocket surface | `web/server.py` |
| Pluggable UI/UX shells | `web/shell_manager.py`, `web/shells/` |
| Extension points (upload/spawn) | `web/server.py` (`/api/upload/*`, `/api/bots/spawn`, `/api/extensions`) |

The Hypothesiser always forms its pending hypothesis from the latest bar
*before* the next live tick; the Critic resolves it on the next bar and updates
bias/scale/Brier calibration persisted in the app state.

## Agent pipeline & learning

Each cycle the Hangar runs: Critic resolves the pending hypothesis → Tracker
gathers evidence → Quant scores it → Dynamic Agent Factory spawns regime
specialists → inference engine forward-chains → Hypothesiser forms a hypothesis
→ Banker sizes and places a paper trade.

- **Forward chaining** (`hangar/inference_engine.py`): production rules over
  QUANT/TRACKER premises, e.g. `IF quant.downward_pressure AND
  tracker.negative_news THEN hypothesis(action=SHORT, confidence=0.82)`.
  `resolve_lean` collapses fired rules into the direction/confidence handed to
  the Hypothesiser.
- **Backward chaining**: the Critic starts from `HypothesisFailed(trade_id)`
  and walks the causal tree (QUANT volatility miss, TRACKER contradiction or
  stale news, BANKER risk-limit breach, HYPOTHESIST overconfidence), logging
  each premise in the critique and returning weight penalties.
- **Dynamic Agent Factory** (`hangar/agents/factory.py`): declarative templates
  (fact/operator/threshold rule-sets) spawned when a regime is detected — CRASH,
  LIQUIDITY_STRESS, HIGH_VOLATILITY, NEWS_SHOCK, EXHAUSTION_REVERSAL,
  MOMENTUM_EXPANSION, RANGE. Up to 3 sub-agents per bot; their consensus is
  published as `factory_bias` for the production rules.
- **Experience & weight calibration** (`hangar/agents/experience.py`): the
  Critic keeps accuracy per agent and per rule, tunes rule weights (0.6–1.4)
  and the BANKER risk multiplier (0.5–1.5). Rule weights feed the next forward
  chain; the multiplier scales the user's `riskTolerance` on every trade.

`GET /api/agents/factory` returns templates and spawned agents;
`GET /api/agents/experience` returns the accuracy matrix. `POST /api/controls`
accepts `riskTolerance` (fraction, clamped 0.005–0.10) and `pauseBuys`.

## Constraints

- No real-money or live exchange execution. `BankerAgent` trades are paper
  only (`paper: true`).
- No auth/accounts.
- No fabricated market data: when a provider is unconfigured or disabled the
  API reports that in `connected.errors` instead of inventing ticks.
- Uploaded tool/strategy/plugin/connector files are stored in
  `data/uploads/<kind>` and registered in the extension registry; they are not
  auto-executed. Environment plugins dropped into `environment/plugins/` are
  loaded by the plugin manager at startup.

## Tests

```bash
npm test                    # python test_system.py
npx tsc -b --pretty false   # UI shell typecheck
npm run build               # static shell bundle
```

`test_system.py` covers the core (Librarian arbitration/dedup, Screener gate,
inference, agents, paper Banker, CustomRules DSL, backtest/optimizer) plus the
plugin manager (discovery, activation, failure isolation) and the shell manager
(`/api/shells`, switching, static SPA registration, render fallback).
