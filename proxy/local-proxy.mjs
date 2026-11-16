import http from 'node:http'
import https from 'node:https'
import { URL } from 'node:url'
import WebSocket, { WebSocketServer } from 'ws'

const PORT = Number(process.env.PORT || 8787)

let cfg = {
  alpaca: { enabled: true, wsPath: '/proxy/alpaca/stream', barsPath: '/proxy/alpaca/bars', keyId: '', secretKey: '', feed: 'iex' },
  finnhub: { enabled: true, newsPath: '/proxy/finnhub/news', token: '', pollMs: 60000 },
  sec: { enabled: true, basePath: '/proxy/sec', userAgent: 'HTF-Local-Proxy contact@example.com' },
  symbols: ['AAPL', 'MSFT', 'NVDA'],
  timeframe: '1m',
}

function send(res, status, body, headers = {}) {
  const data = typeof body === 'string' ? body : JSON.stringify(body)
  res.writeHead(status, {
    'content-type': typeof body === 'string' ? 'text/plain; charset=utf-8' : 'application/json; charset=utf-8',
    'access-control-allow-origin': '*',
    'access-control-allow-methods': 'GET,POST,OPTIONS',
    'access-control-allow-headers': 'content-type',
    ...headers,
  })
  res.end(data)
}

function readJson(req) {
  return new Promise((resolve, reject) => {
    let buf = ''
    req.on('data', (c) => (buf += c))
    req.on('end', () => {
      try { resolve(buf ? JSON.parse(buf) : {}) } catch (e) { reject(e) }
    })
    req.on('error', reject)
  })
}

function fetchJson(url, opts = {}) {
  return new Promise((resolve, reject) => {
    const u = new URL(url)
    const lib = u.protocol === 'https:' ? https : http
    const req = lib.request(u, { method: opts.method || 'GET', headers: opts.headers || {} }, (res) => {
      let data = ''
      res.on('data', (c) => (data += c))
      res.on('end', () => {
        if (res.statusCode >= 400) return reject(new Error(`${res.statusCode} ${res.statusMessage}: ${data.slice(0, 300)}`))
        try { resolve(data ? JSON.parse(data) : null) } catch { resolve(data) }
      })
    })
    req.on('error', reject)
    if (opts.body) req.write(opts.body)
    req.end()
  })
}

async function handleBars(reqUrl, res) {
  const symbol = reqUrl.searchParams.get('symbol') || 'AAPL'
  const timeframe = reqUrl.searchParams.get('timeframe') || cfg.timeframe || '1Min'
  const feed = reqUrl.searchParams.get('feed') || cfg.alpaca.feed || 'iex'
  if (!cfg.alpaca.keyId || !cfg.alpaca.secretKey) {
    return send(res, 400, { error: 'Alpaca keys not configured. POST /proxy/config with alpaca.keyId and alpaca.secretKey.' })
  }
  const tf = timeframe === '1m' ? '1Min' : timeframe === '5m' ? '5Min' : timeframe === '15m' ? '15Min' : timeframe === '1h' ? '1Hour' : timeframe === '1d' ? '1Day' : timeframe
  const end = new Date().toISOString()
  const start = new Date(Date.now() - 7 * 24 * 3600 * 1000).toISOString()
  const url = `https://data.alpaca.markets/v2/stocks/bars?symbols=${encodeURIComponent(symbol)}&timeframe=${encodeURIComponent(tf)}&start=${encodeURIComponent(start)}&end=${encodeURIComponent(end)}&limit=1000&feed=${encodeURIComponent(feed)}&sort=asc`
  try {
    const json = await fetchJson(url, {
      headers: {
        'APCA-API-KEY-ID': cfg.alpaca.keyId,
        'APCA-API-SECRET-KEY': cfg.alpaca.secretKey,
      },
    })
    const bars = (json?.bars?.[symbol] || []).map((b) => ({ t: new Date(b.t).getTime(), o: b.o, h: b.h, l: b.l, c: b.c, v: b.v }))
    send(res, 200, { bars })
  } catch (e) {
    send(res, 502, { error: `Alpaca bars fetch failed: ${e.message}` })
  }
}

async function handleNews(reqUrl, res) {
  const symbols = (reqUrl.searchParams.get('symbols') || cfg.symbols.join(',')).split(',').map(s=>s.trim()).filter(Boolean)
  if (!cfg.finnhub.token) return send(res, 400, { error: 'Finnhub token not configured. POST /proxy/config with finnhub.token.' })
  const to = new Date()
  const from = new Date(Date.now() - 3 * 24 * 3600 * 1000)
  const fmt = (d) => d.toISOString().slice(0, 10)
  try {
    const all = []
    for (const sym of symbols.slice(0, 5)) {
      const url = `https://finnhub.io/api/v1/company-news?symbol=${encodeURIComponent(sym)}&from=${fmt(from)}&to=${fmt(to)}&token=${encodeURIComponent(cfg.finnhub.token)}`
      const items = await fetchJson(url).catch(() => [])
      for (const n of (Array.isArray(items) ? items : [])) all.push({ ...n, related: n.related || sym, ticker: sym })
    }
    // fallback general news if none
    if (all.length === 0) {
      const url = `https://finnhub.io/api/v1/news?category=general&token=${encodeURIComponent(cfg.finnhub.token)}`
      const items = await fetchJson(url).catch(() => [])
      for (const n of (Array.isArray(items) ? items.slice(0, 30) : [])) all.push({ ...n, related: symbols[0] || '', ticker: symbols[0] || '' })
    }
    send(res, 200, { items: all.slice(0, 50) })
  } catch (e) {
    send(res, 502, { error: `Finnhub news fetch failed: ${e.message}` })
  }
}

const secCache = new Map()
async function handleSecCompany(reqUrl, res) {
  const ticker = (reqUrl.searchParams.get('ticker') || 'AAPL').toUpperCase()
  const cacheKey = ticker
  const cached = secCache.get(cacheKey)
  if (cached && Date.now() - cached.at < 10 * 60 * 1000) return send(res, 200, cached.data)
  const ua = cfg.sec.userAgent || 'HTF-Local-Proxy contact@example.com'
  try {
    // Resolve ticker -> CIK
    const tickers = await fetchJson('https://www.sec.gov/files/company_tickers.json', { headers: { 'User-Agent': ua, 'Accept': 'application/json' } })
    const entries = Object.values(tickers || {})
    const match = entries.find((e) => String(e.ticker || '').toUpperCase() === ticker)
    let profile = null, ownership = [], affiliations = []
    if (match) {
      const cik = String(match.cik_str).padStart(10, '0')
      const subs = await fetchJson(`https://data.sec.gov/submissions/CIK${cik}.json`, { headers: { 'User-Agent': ua, 'Accept': 'application/json' } }).catch(() => null)
      profile = { name: match.title, ticker, cik, sic: subs?.sic, sicDescription: subs?.sicDescription, exchanges: subs?.exchanges }
      const recent = subs?.filings?.recent
      const forms = recent?.form || []
      const dates = recent?.filingDate || []
      const acc = recent?.accessionNumber || []
      for (let i = 0; i < Math.min(forms.length, 40); i++) {
        if (['13F-HR','13D','13D/A','13G','13G/A','SC 13D','SC 13G'].includes(forms[i])) {
          ownership.push({ holder: forms[i], percentage: 0, holderType: forms[i].startsWith('13F') ? 'institutional' : 'beneficial', filingDate: dates[i], accession: acc[i] })
        }
      }
      // affiliations/peers best-effort from company facts category context (minimal)
      affiliations = (subs?.tickers || []).filter((t) => t && t !== ticker).slice(0, 10)
    } else {
      profile = { ticker }
    }
    const data = { ticker, profile, ownership, affiliations, source: 'sec-edgar', updatedAt: Date.now() }
    secCache.set(cacheKey, { at: Date.now(), data })
    send(res, 200, data)
  } catch (e) {
    send(res, 502, { error: `SEC fetch failed: ${e.message}`, ticker, ownership: [], affiliations: [] })
  }
}

const server = http.createServer(async (req, res) => {
  if (req.method === 'OPTIONS') return send(res, 204, '')
  const reqUrl = new URL(req.url || '/', `http://localhost:${PORT}`)
  try {
    if (req.method === 'POST' && reqUrl.pathname === '/proxy/config') {
      const body = await readJson(req)
      cfg = {
        ...cfg,
        ...body,
        alpaca: { ...cfg.alpaca, ...(body.alpaca || {}) },
        finnhub: { ...cfg.finnhub, ...(body.finnhub || {}) },
        sec: { ...cfg.sec, ...(body.sec || {}) },
      }
      return send(res, 200, { ok: true, config: { ...cfg, alpaca: { ...cfg.alpaca, keyId: cfg.alpaca.keyId ? '***' : '', secretKey: cfg.alpaca.secretKey ? '***' : '' }, finnhub: { ...cfg.finnhub, token: cfg.finnhub.token ? '***' : '' } } })
    }

    const barsPath = cfg.alpaca?.barsPath || '/proxy/alpaca/bars'
    const newsPath = cfg.finnhub?.newsPath || '/proxy/finnhub/news'
    const secBase = cfg.sec?.basePath || '/proxy/sec'

    if (req.method === 'GET' && reqUrl.pathname === barsPath) return await handleBars(reqUrl, res)
    if (req.method === 'GET' && reqUrl.pathname === newsPath) return await handleNews(reqUrl, res)
    if (req.method === 'GET' && reqUrl.pathname === secBase + '/company') return await handleSecCompany(reqUrl, res)

    if (req.method === 'GET' && reqUrl.pathname === '/health') return send(res, 200, { ok: true, now: Date.now() })
    send(res, 404, { error: 'Not found', path: reqUrl.pathname })
  } catch (e) {
    send(res, 500, { error: e.message || String(e) })
  }
})

const wss = new WebSocketServer({ noServer: true })

function connectUpstreamAlpaca(clientWs, reqUrl) {
  const symbols = (reqUrl.searchParams.get('symbols') || cfg.symbols.join(',')).split(',').map(s=>s.trim()).filter(Boolean)
  const feed = reqUrl.searchParams.get('feed') || cfg.alpaca.feed || 'iex'
  if (!cfg.alpaca.keyId || !cfg.alpaca.secretKey) {
    try { clientWs.send(JSON.stringify({ type: 'error', error: 'Alpaca keys not configured' })) } catch {}
    clientWs.close()
    return
  }
  const upstreamUrl = `wss://stream.data.alpaca.markets/v2/${feed}`
  let upstream
  try {
    upstream = new WebSocket(upstreamUrl)
  } catch (e) {
    try { clientWs.send(JSON.stringify({ type: 'error', error: e.message })) } catch {}
    clientWs.close(); return
  }
  upstream.on('open', () => {
    upstream.send(JSON.stringify({ action: 'auth', key: cfg.alpaca.keyId, secret: cfg.alpaca.secretKey }))
    upstream.send(JSON.stringify({ action: 'subscribe', bars: symbols, trades: [], quotes: [] }))
  })
  upstream.on('message', (data) => {
    try { if (clientWs.readyState === WebSocket.OPEN) clientWs.send(data.toString()) } catch {}
  })
  upstream.on('close', () => { try { clientWs.close() } catch {} })
  upstream.on('error', () => { try { clientWs.close() } catch {} })
  clientWs.on('close', () => { try { upstream.close() } catch {} })
  clientWs.on('error', () => { try { upstream.close() } catch {} })
}

server.on('upgrade', (req, socket, head) => {
  const reqUrl = new URL(req.url || '/', `http://localhost:${PORT}`)
  const wsPath = cfg.alpaca?.wsPath || '/proxy/alpaca/stream'
  if (reqUrl.pathname === wsPath) {
    wss.handleUpgrade(req, socket, head, (ws) => connectUpstreamAlpaca(ws, reqUrl))
  } else {
    socket.destroy()
  }
})

server.listen(PORT, '127.0.0.1', () => {
  console.log(`HTF local proxy listening on http://127.0.0.1:${PORT}`)
  console.log(`- POST /proxy/config`)
  console.log(`- GET  ${cfg.alpaca.barsPath}?symbol=AAPL&timeframe=1m&feed=iex`)
  console.log(`- GET  ${cfg.finnhub.newsPath}?symbols=AAPL,MSFT,NVDA`)
  console.log(`- GET  ${cfg.sec.basePath}/company?ticker=AAPL`)
  console.log(`- WS   ${cfg.alpaca.wsPath}?symbols=AAPL,MSFT,NVDA&feed=iex`)
})
