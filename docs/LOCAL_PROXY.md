> **Superseded:** ingestion and provider keys now live in the Python backend
> (`harvester/`, `environment/`). See `docs/BACKEND_EXPERT_SYSTEM.md`. The Node
> proxy is no longer on the request path.

# Local Dev Proxy Contract (HTF Bots Environment)

The browser app never calls market/news/company providers directly. Configure a local/dev proxy and point the app to it (Connections / Environment → Harvester config). Keys are stored/used by the proxy; the app stores connection config in the **app-functioning IndexedDB** (`htf-app-db`).

## Reference proxy (included)

A minimal **live-forwarding** reference proxy is provided at `proxy/local-proxy.mjs`.

- Run: `npm run proxy` (defaults to `http://127.0.0.1:8787`, override with `PORT`)
- Stores posted config/keys in memory via `POST /proxy/config`
- Forwards Alpaca bars + WS stream, Finnhub company/general news, and SEC EDGAR company/submissions lookups (compliant `User-Agent`, basic in-memory cache) using the keys you set in the UI; returns clear errors when not configured.

## Base URL
- UI field: `proxyBaseUrl` (e.g. `http://localhost:8787`)

## Endpoints the app expects (defaults, configurable in UI)

### Config push (optional but recommended)
- `POST /proxy/config`
- Body: `{ alpaca, finnhub, sec, symbols, timeframe }`
- Purpose: let the proxy persist/validate keys and connection settings server-side.

### Market data (Alpaca, US equities IEX)
- `GET {alpaca.barsPath}?symbol=AAPL&timeframe=1m&feed=iex`
  - Returns `{ bars: [{ t,o,h,l,c,v }] }` or compatible (historic bars).
- `WS {ws base from proxyBaseUrl}{alpaca.wsPath}?symbols=AAPL,MSFT,NVDA&feed=iex`
  - Streams bar/trade/quote messages; app accepts arrays or `{bars|data:[{S|symbol,t,o,h,l,c,v}]}`.

Proxy should forward to Alpaca (e.g. `https://data.alpaca.markets/v2/stocks/bars`, `wss://stream.data.alpaca.markets/v2/iex`) using `APCA-API-KEY-ID` / `APCA-API-SECRET-KEY`.

### News (Finnhub REST polling)
- `GET {finnhub.newsPath}?symbols=AAPL,MSFT,NVDA`
  - Returns array or `{items|news:[{id,headline,summary,source,datetime,related,url}]}` (company/market news normalized).

Proxy forwards to Finnhub (e.g. `/company-news`, `/news`) with `token`/`X-Finnhub-Token`.

### Company info (SEC EDGAR + optional profile)
- `GET {sec.basePath}/company?ticker=AAPL`
  - Returns `{ ownership:[{holder,percentage,holderType}], affiliations:[...], profile? }`

Proxy fetches from `data.sec.gov` with compliant `User-Agent`, caches/parses 13F/13D/13G as needed, and may enrich with provider profile/peers if available.

## Security
- Keep provider API keys in the proxy environment/config, not in browser bundles.
- Restrict the proxy to localhost during development.
- Do not commit secrets.

## Databases (browser, IndexedDB)
1. `htf-app-db` — app functioning, harvester config, runtime state, learned calibration/weights, pins.
2. `htf-historic-db` — historic stock bars/ticks for backtesting/training.
3. `htf-company-db` — company ownership/affiliation/profile records.
