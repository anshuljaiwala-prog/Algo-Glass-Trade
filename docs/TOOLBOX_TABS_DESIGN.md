# Toolbox page: tabs, runnable built-ins, delete an uploaded tool

Status: design for approval. No code written yet.

## Goal

`/toolbox` currently renders one long page: a GitHub upload form, an uploaded-tool
list with Run, and a decorative built-in grid whose cards show no data and cannot
do anything. Make it a real toolbox page:

1. one tab per tool type — **Built-in · Uploaded · Connectors**;
2. every built-in tool actually invocable through the backend;
3. the selected tab lives in the URL (`/toolbox?tab=uploaded`);
4. an uploaded tool can be removed (file + extensions row + listing);
5. `ToolboxPanel` (the execution-plan panel rendered inside Bots) is untouched.

Standing constraints: Python backend stays authoritative, React shell unchanged in
style, no fabricated market data, paper trading only, no keys in the browser.

## Data flow

The page never invents evidence. The harvester fetches from its connectors,
persists to SQLite, and the page projects what is stored:

```
Alpaca / Finnhub / SEC  ->  Harvester  ->  knowledgebase/db.py (SQLite)
                                              beds: bars, news_pins, companies
                                                     |
                                        GET /api/toolbox
                                                     |
                                    ToolboxPage (three tabs)
```

So the Connectors tab is a **projection of stored rows**, not a second hardcoded
list: each connector row carries the counts it actually produced in this database
(bar rows, distinct symbols, pins, companies, newest bar timestamp). A connector
with zero rows honestly reads "no data stored yet" instead of implying data.

## Backend

### 1. Built-ins become a dispatch table

`hangar/toolbox/toolbox.py` gets one table that is both the listing and the
dispatcher:

```python
BUILTINS = [
    {"key": "rsi", "name": "RSI", "kind": "indicator",
     "description": "14-period Relative Strength Index",
     "run": lambda ctx: rsi(ctx["closes"], int(ctx["params"].get("period") or 14))},
    {"key": "macd", "name": "MACD", "kind": "indicator", ...,
     "run": lambda ctx: macd(ctx["closes"])},
    {"key": "momentum", "name": "Momentum", "kind": "indicator", ...,
     "run": lambda ctx: momentum_pct(ctx["closes"], int(ctx["params"].get("window") or 5))},
    {"key": "anomaly", "name": "Anomaly Detector", "kind": "detector", ...,
     "run": lambda ctx: detect_anomaly(ctx["bars"])},
    {"key": "predict", "name": "Move Predictor", "kind": "predictor", ...,
     "run": lambda ctx: predict_next_move(ctx["bars"], float(ctx["params"].get("sentiment") or 0),
                                          float(ctx["params"].get("ownershipBias") or 0))},
]
```

- `default_toolbox()` returns the table minus `run`, each entry with
  `source: "builtin"` and `invocable: True` (same field name uploaded rows use,
  so the UI has one contract).
- `invoke_builtin(key, context)` looks the key up and calls its `run`, converting
  nothing: the function signatures differ (`rsi(closes)`, `macd(closes)`,
  `detect_anomaly(bars)`, `predict_next_move(bars, sentiment, ownership_bias)`),
  so each entry adapts the shared context itself. This keeps the adaptation next
  to the tool instead of in a growing if/elif in the route.
- Unknown key raises `ToolError` (imported from `tools.uploaded`) so one error
  type covers both kinds.

### 2. `POST /api/tools/{key}/invoke` handles both kinds

Order: built-in first, then uploaded module, then `404 {"error": "unknown tool
<key>"}`. Everything else stays as today — stored bars from `_bars()`, or an
explicit `bars` body, `params` passed through, response
`{"key", "symbol", "bars", "result"}`. A builtin with too few bars returns its
own neutral result (e.g. `insufficient data`) rather than an error — that is the
honest answer, not a failure.

### 3. `GET /api/toolbox` gains `connectors`

```json
"connectors": [
  {"name": "Alpaca", "type": "market_data", "transport": "REST poll",
   "evidence": {"bars": 1280, "symbols": 3, "barsLatestAt": 1732..., "source": "harvester"}},
  {"name": "Finnhub", "type": "news", "transport": "REST poll",
   "evidence": {"pins": 12, "pinsLatestAt": 1732...}},
  {"name": "SEC EDGAR", "type": "company", "transport": "REST",
   "evidence": {"companies": 3, "companiesLatestAt": "2026-11-21T..."},
   "uploaded": []}
]
```

Built from `harvester.connectors()` (the three live connectors) plus the
connector specs registered by upload (`extensions` rows with `kind = 'connector'`,
each tied to its `source: "upload"` connection). Counts come from
`db.query(...)` — `SELECT COUNT(*), MAX(t) FROM bars`, `COUNT(DISTINCT symbol)`,
`news_pins`, `companies`. All `None`/`0` when the DB is empty, which the tab shows
as "no data stored yet".

`strategies` stays in the payload (the page now ignores it deliberately; the
Strategies page owns strategies). `tools` and `uploaded` keep their shapes.

### 4. `DELETE /api/tools/{key}`

- New `uploaded_tools.path_for(key, folder=None)` — the key→path guard currently
  inlined in `invoke()` (`upload:` prefix strip, `basename` check, `.py` suffix)
  moves here so invoke and delete share one traversal guard.
- New `uploaded_tools.remove(key)` — `path_for`, unlink, drop the `_CACHE` entry,
  return the filename. Raises `ToolError("unknown tool …")` for a bad key and
  `ToolError("tool module … is not registered")` for a missing file, so the route
  answers `404` in both cases and `400`-free otherwise.
- Route deletes the file, then
  `DELETE FROM extensions WHERE id = 'tool:<filename>'`, and returns
  `{"ok": True, "removed": "<filename>"}`. Built-in and `upload:`-less keys can
  never match a file, so they 404 instead of touching the builtin table.

## Frontend

`src/app_htf/pages/Toolbox.tsx`, `ToolboxPage` only:

- `useSearchParams`; `tab = params.get('tab')` → `uploaded` | `connectors` |
  `builtin` (default, `setParams({})`), same `TabButton` markup as
  `Strategies.tsx` / `Training.tsx` (local component, no new shared Tabs).
- `PageHeader` keeps title/subtitle; the GitHub upload card stays at the top of
  the **Uploaded** tab (it is how you add one).
- **Built-in** panel: card per tool — name, `kind` badge, description, Run. Share
  one run-result panel component between Built-in and Uploaded; the Run mutation
  is the same `invokeTool(key, {})` call.
- **Uploaded** panel: existing list + Run/not-invocable badge, plus a trash
  button that opens `ConfirmDialog` ("Remove this tool module? It is deleted from
  the uploads folder and unregistered — bots do not depend on it.") and calls
  `deleteTool(key)` invalidating `['toolbox']` + `['extensions']`.
- **Connectors** panel: one row per connector with type/transport and the stored
  evidence counts; uploaded connector specs listed with their file name; empty
  state: "Nothing stored yet — start the harvester to ingest live data."
- `src/app_htf/lib/api.ts`: add `deleteTool(key)`; extend `useToolbox()` with
  `connectors`. No other call sites change.

## Test

`test_system.py`, alongside `UploadedToolTests`:

`DeleteUploadedToolTests` (temp upload dir, same pattern as the existing tests):
1. writes a module, `catalog()` lists it;
2. `DELETE /api/tools/upload:<stem>` (route function called directly, as the
   existing extension tests do) removes the file and the `tool:<file>` extensions
   row and the catalog no longer lists it;
3. second delete, and a delete of `rsi`, both 404.

Plus one assertion in the existing builtin coverage that
`invoke_builtin("rsi", ctx)` returns a number and
`invoke_builtin("nope", ctx)` raises.

## Out of scope

- Running uploaded code sandboxed (still in-process, unchanged).
- Editing a connector spec or a live-data path for the two uploaded connector
  kinds; the harvester keeps its three real connectors.
- `ToolboxPanel`, plan creation/assignment, strategy upload.
