# HTF playtest report and repair plan

Date: 2026-11-22 · Branch: `freebuff/production-htf-ui-shell-replication`
Scope: the Python backend, the React shell, and the contract between them.

## How this was verified

| Pass | What ran | Result |
| --- | --- | --- |
| 1. Unit suite | `python test_system.py` | `Ran 47 tests ... OK` |
| 2. In-process API playtest | `python scripts/playtest_backend.py` (route sweep, UI contract, workflows, websocket, static audit) | 16 blockers, 20 notes |
| 3. Live HTTP pass | 30 GET endpoints on `127.0.0.1:8010` | 30/30 HTTP 200, shapes inspected |
| 4. Browser playtest | `/`, `/bots`, `/bots/bot-alpha`, `/training`, `/training?tab=paper`, `/strategies`, `/connections`, `/portfolio`, `/settings` | 3 page crashes, 1 endpoint 405, remaining pages clean console |
| 5. Build | `npm run build` (`tsc -b && vite build`) | exit 0 — but 36 of 37 UI files are `@ts-nocheck`, so it proves no contract |

`scripts/playtest_backend.py` is the repeatable harness. It exits non-zero while any blocker is open, so it can become the regression gate for the plan below.

## What is healthy

- Inference engine, rule table, backward chaining, Critic/Banker paper loop, experience calibration, factory templates, Screener gate/dedup, Librarian arbitration, custom-rules DSL, backtest/optimizer math: all covered by the 47 unit tests and exercised through HTTP.
- Read-only routes all answer, the SPA shell serves, the websocket sends a snapshot then real `controls:changed` events.
- Budget: backtest, optimizer, custom strategy CRUD, plan CRUD, book assign/clear/execute, learning run, upload, spawn — those workflows complete server-side.

## Defects

### P0 — crash or false success seen in the browser

1. **Portfolio page crashes.** `bot.winRate === null ? ... : bot.winRate.toFixed()` — `/api/portfolio` bots have no `winRate` (also missing `unrealizedPnl`, `fees`, `fills`). `src/app_htf/pages/Portfolio.tsx:426`, `web/server.py:582`.
2. **Training → Paper portfolio crashes** on the same missing `bot.winRate`. `src/app_htf/pages/Training.tsx:223`, `web/server.py:568`.
3. **"Add connection" crashes the page.** `catalog?.exchanges[1]` — `/api/connections` returns only `{items}`, no `exchanges` catalog. Optional chaining guards `catalog`, not `exchanges`. `src/app_htf/components/form-dialogs/conn.tsx:38`, `web/server.py:793`.
4. **Add/Edit connection reports success but persists nothing.** `createConnection`/`updateConnection`/`uploadConnections` are `async (_input) => ({})`; dialog toasts "Connection saved". `src/app_htf/lib/api.ts:379-381`, `web/server.py:818-828`.
5. **Bulk "Upload APIs (JSON)" no-ops and then throws.** `uploadConnections` returns `{}`; handler reads `result.created.length`. `src/app_htf/components/form-dialogs/bulk.tsx:63`.
6. **Bot import crashes after launching.** Server-side `importBots` posts and returns `{imported, errors}`; the dialog reads `result.launched`, `result.failed`, `result.runs`. `src/app_htf/lib/api.ts:373-377`, `src/app_htf/components/form-dialogs/botimport.tsx:185-225`. GitHub import returns the same wrong shape.
7. **Settings rename/restore/clear are dead.** `PATCH /api/workspace` → 405; `/api/workspace/reset` and `/api/workspace/data` do not exist. `src/app_htf/pages/Settings.tsx:22-35`.
8. **Pause is nowhere.** No UI calls `/api/controls`; `hangar` only honours `pauseBuys`, never `paused`. `hangar/hangar.py:164`, `web/server.py:212`.

### P1 — wrong state

9. **Funding overwrites instead of adding.** Two `+500` posts leave `netDeposits = 500`; `note`, cash, equity and the ledger are ignored. `web/server.py:423`.
10. **Grounding does nothing.** `action: "ground"` falls through to `status = "running"`; mode stays whatever it was. `web/server.py:415-421`.
11. **Stage and mode drift.** `PATCH {stage:"live"}` never sets `mode`, so a Live-stage bot is reported as `training` activity. Observed on `/bots`, reproduced in pass 2. `web/server.py:389-405`.
12. **Launch capital is cosmetic.** `POST /api/bots` updates `capital` only; cash/equity/initialEquity stay 10000. A $5,000 bot reports $10,000 equity. `web/server.py:65-78, 378-383`.
13. **"Clear workspace" can never stay clear.** `_state()` re-seeds two bots on any read when `bots` is empty. `web/server.py:118-127`.
14. **Bot detail ledger is always empty** (`positions`, `trades`, `events`, `equity`). Equity curve, run events, trade log and positions on BotDetail are permanently empty. `web/server.py:367-370`.
15. **Pattern scan is dead on both sides** — client hook is `enabled:false`, endpoint returns `None`. `src/app_htf/lib/api.ts:308`, `web/server.py:438`.
16. **Bot accuracy/edge is measured on the wrong timeframe.** Bots default to `15m`, the harvester stores only `cfg.timeframe` (`1m`), so every accuracy read is `thin-sample` with 0 bars. `web/server.py:130-137`, `harvester/harvester.py`.
17. **Paper book and portfolio summaries are hardcoded zeros** (`realizedPnl`, `roundTrips`, `wins`, `fees`, `fills`, `positions`, `transactions`, `equity`) even though `banker.history` exists. `web/server.py:568-605`.
18. **Delete leaves orphans.** Deleting a bot leaves banker trades and history entries; deleting a connection detaches nothing (it isn't stored at all).
19. **Missing ids answer 200.** `/api/bots/{bad}/accuracy` returns `null`; detail returns `{bot: null}`.
20. **Dashboard events lie**: every pin is attributed to `bots[0]`. `web/server.py:449+`.

### P2 — backend features with no UI surface

21. Routes that exist and are never called by the client: `/api/agents/factory`, `/api/agents/experience`, `/api/controls`, `/api/environment/controls`, `/api/pins`, `/api/companies`, `/api/extensions`, `/api/upload/{tool,plugin,connector,strategy}`, `/api/bots/spawn`, `/api/bots/spawn/status`, `/api/harvester/tick`, `/api/shells`, `/api/shell/switch`, `/api/health`, `/api/instruments`.
22. Spec features are invisible: the Dynamic Agent Factory, CRITIC weight calibration, BANKER risk multiplier and user risk tolerance all have endpoints but no panel.
23. "Bots/tools are uploadable" — only strategy rules have an upload dialog; tool/plugin/connector uploads are dead endpoints, and the extension registry is never listed.
24. Harvester failures are invisible: `connected.errors` is never rendered, so starting without keys silently fails.
25. No knowledgebase view: pins and companies are only visible indirectly through snapshot/dashboard.

### P3 — copy and configuration that no longer describe the system

26. `proxyBaseUrl`, `alpaca.wsPath`, `alpaca.barsPath`, `finnhub.newsPath`, `sec.basePath` are stored but never read by the connectors, which call vendor APIs directly. "Save & push config to proxy" only writes app state. `environment/config.py:21`, `harvester/apis/*`.
27. Default `proxyBaseUrl` is `http://localhost:8000/api/harvester` — port 8000 is the old demo app; the backend runs on 8010.
28. Strategies page says "Six templates"; `/api/strategies` returns four.
29. Settings labels (D1, R2, Freebuff sign-in) do not describe a SQLite + local backend.
30. Training's capital field is ignored: `engine.optimize` always simulates with 10000. `hangar/engine.py:257`.
31. Import intents (`paused` / `backtest` / `train`) are ignored; everything launches as one shape.
32. Permanent client stubs: `addDemoConnections`, `refreshInstrumentMaster`, `importBotsFromGithub`, `useBotPatterns`, `useSignOut`, `useCreateConnection`, `useDeleteConnection`, `useSeedDemo`, `useClearDemo`.

## Root cause

The client was written against the old in-browser runtime's contract — richer bot objects with derived stats, catalogs (`exchanges`), and server-side import intents. The Python backend reimplemented the read shapes it needed and answered the write calls with 200-shaped stubs, while every UI file begins with `@ts-nocheck`, so the shared TypeScript types never checked either side. Fixing symptom by symptom will keep re-breaking; the fix is one contract, one derivation, one transition function.

## Repair plan

Ordered so each batch makes the next one cheaper. Every batch lands with its tests (red first), and the playtest harness must keep its blockers shrinking.

### Batch 0 — Guardrails (no behaviour change)

- Remove `@ts-nocheck` from `lib/api.ts` and `lib/backendClient.ts`; then from each page as it is touched. `tsc -b` becomes the contract authority.
- Move `scripts/playtest_backend.py` checks into `test_system.py` as API-contract classes: per-route status, golden key sets for bot/portfolio/paper-book/detail, and mutation invariants.
- Gate: build fails on any missing field; playtest still lists the known blockers.

### Batch 1 — One derived view for every bot read

- Add `web/views.py` with `bot_view(bot)` and `bot_detail(bot)` computing `winRate`, `unrealizedPnl`, `fees`, `fills`, `lastActivityAt` from a persisted ledger, and `equitySeries` from recorded marks.
- Persist `trades`, `events`, `funding`, `equitySeries` on the bot from the paper/banker loop.
- Route `/bots`, `/bots/{id}`, `/bots/{id}/accuracy`, `/portfolio`, `/paper-book`, `/bot-edge`, `/dashboard` through it.
- Gate: Portfolio and Training→Paper render on a fleet with 0 and with ≥1 closed trade; bot detail shows a fill, an event and a curve point after one banker close.

### Batch 2 — One transition function for bot state

- Add `web/bots.py: apply_bot(bot_id, patch)` used by create/patch/action/funding/delete:
  - `stage` ↔ `mode` ↔ `status` kept consistent (live ⇒ mode live; grounded ⇒ stopped + paper).
  - capital edits move cash/equity by the delta, preserving trading P&L; funding is a **delta** plus a ledger transaction.
  - delete cascades to banker trades/history.
  - explicit actions: `start|pause|resume|stop|ground`.
- Honour `paused` in `Hangar.cycle` (skip the whole cycle) and keep `pauseBuys` for buys only; expose paused/pauseBuys/riskTolerance in Settings with a percent input.
- Gate: funding adds, ground grounds, pause blocks new paper trades, capital edit preserves P&L, both `/portfolio` pages stop crashing.

### Batch 3 — Workspace and connections for real

- `PATCH /api/workspace` (rename), `POST /api/workspace/reset` (reseed starter bots/plans/connections), `DELETE /api/workspace/data` (empty, and **stays** empty — remove lazy seeding, add `botsInitialized`/`seededAt` to `/api/me`).
- Persist connections in state with masked secrets; return `{items, exchanges}`; implement create/update/delete, demo seeder, bulk upload, and a real credential probe. Deleting a connection detaches bots and grounds live ones.
- Instrument master: either serve real contracts or remove the refresh control and the copy that promises it.
- Gate: connection round-trip persists, dialog opens, bulk JSON creates rows, delete grounds a live bot, reset restores exactly the starter set, clear stays clear across reloads.

### Batch 4 — Import and upload surfaces

- One `POST /api/bots/import` accepting `{bots, intent}` and returning `{launched, failed, runs:{queued, training, errors}}`; the dialog calls it once for both file and GitHub (or the GitHub path is disabled with an explicit message instead of a fake error shape).
- Surface tool/plugin/connector uploads in Toolbox and list the extension registry from `/api/extensions`.
- Gate: a 3-row file yields 2 launched + 1 failed with the real reason; each upload kind appears in `/api/extensions` and in the UI list.

### Batch 5 — Make the expert system visible

- Implement `/api/bots/{id}/patterns` from the fleet scan and enable `useBotPatterns`; the BotDetail scan then reports per-symbol regimes.
- Add read-only panels for the factory (templates + spawned agents per bot), experience (rule weights, agent accuracy, banker multiplier), plus spawn-a-custom-agent.
- Add a knowledgebase view (pins + companies) or delete those endpoints and their claims.
- Gate: pattern scan lists every bot symbol; factory/experience panels render server values; no dead endpoint remains.

### Batch 6 — Configuration tells the truth

- Keep one provider base URL and either route connectors through it or delete the path knobs and the "push to proxy" copy. Fix the default port.
- Show `connected.errors` and the last poll on Connections; align bot timeframe with ingested bars (or derive accuracy from the stored timeframe).
- Fix copy counts ("Four templates"), Settings capability labels, and pass `capital` into `engine.optimize`.
- Gate: saving config round-trips only keys the runtime reads; a keyless start shows an error in the UI; accuracy is non-thin once bars exist for the configured timeframe.

### Done when

`python test_system.py` and the playtest harness pass; all nine routes render with clean consoles in a cold browser; every export in `lib/api.ts` resolves to a real route; no `@ts-nocheck` remains in files the plan touched; no backend-only route remains undocumented or unsurfaced.

## Decisions needed

| # | Decision | Recommendation |
| --- | --- | --- |
| 1 | Scope of the first pass: P0/P1 only, or Batches 0-6 | Batches 0-3 now (contract + lifecycles + workspace), 4-6 immediately after |
| 2 | Trading connections: real persisted store, or remove the page section? | Persist them as routing metadata only (no live execution), as today's spec allows |
| 3 | Patterns/factory/experience/knowledgebase: build minimal read-only panels, or descope and delete the endpoints? | Build read-only panels — they are named in the spec |
| 4 | Proxy knobs: route connectors through `proxyBaseUrl`, or remove the knobs? | Remove the per-provider path knobs and the push copy; keep one optional base URL |
| 5 | "Clear workspace" semantics | Clear = zero bots and stays zero; Restore = reseed the starter set |
