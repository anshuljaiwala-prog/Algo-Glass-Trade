import type { HarvesterConfig, HistoricBar, CompanyRecord } from '../db/stores'

export interface NormalizedNews {
  id: string
  ticker: string
  title: string
  summary: string
  source: string
  timestamp: number
  url?: string
  confidence: number
  impact: 'LOW' | 'MEDIUM' | 'HIGH' | 'CRITICAL'
  sentiment: number
}

async function getJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init)
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`)
  return res.json() as Promise<T>
}

export async function fetchHistoricBars(cfg: HarvesterConfig, symbol: string): Promise<HistoricBar[]> {
  const base = cfg.proxyBaseUrl.replace(/\/$/, '')
  const url = `${base}${cfg.alpaca.barsPath}?symbol=${encodeURIComponent(symbol)}&timeframe=${encodeURIComponent(cfg.timeframe)}&feed=${encodeURIComponent(cfg.alpaca.feed)}`
  const data = await getJson<any>(url)
  const bars = (data?.bars ?? data?.items ?? []) as any[]
  return bars.map((b) => ({
    symbol,
    tf: cfg.timeframe,
    t: Number(b.t ?? b.timestamp ?? b.time ?? Date.now()),
    o: Number(b.o ?? b.open),
    h: Number(b.h ?? b.high),
    l: Number(b.l ?? b.low),
    c: Number(b.c ?? b.close),
    v: Number(b.v ?? b.volume ?? 0),
    source: 'alpaca',
  })).filter((b) => Number.isFinite(b.c))
}

export async function fetchNews(cfg: HarvesterConfig): Promise<NormalizedNews[]> {
  const base = cfg.proxyBaseUrl.replace(/\/$/, '')
  const symbols = cfg.symbols.join(',')
  const url = `${base}${cfg.finnhub.newsPath}?symbols=${encodeURIComponent(symbols)}`
  const data = await getJson<any>(url)
  const items = (Array.isArray(data) ? data : data?.items ?? data?.news ?? []) as any[]
  return items.map((n, i) => {
    const headline = String(n.headline ?? n.title ?? '')
    const impact: NormalizedNews['impact'] = /crash|bankrupt|fraud|downgrade|lawsuit|investigation/i.test(headline)
      ? 'CRITICAL'
      : /earnings|guidance|merger|acquisition|upgrade/i.test(headline)
        ? 'HIGH'
        : 'MEDIUM'
    const sentiment = /beat|surge|upgrade|growth|record/i.test(headline) ? 0.6 : /miss|drop|downgrade|lawsuit|fraud|cut/i.test(headline) ? -0.6 : 0
    return {
      id: String(n.id ?? n.url ?? `${n.datetime ?? Date.now()}-${i}`),
      ticker: String(n.related ?? n.ticker ?? n.symbol ?? cfg.symbols[0] ?? ''),
      title: headline,
      summary: String(n.summary ?? headline),
      source: String(n.source ?? 'finnhub'),
      timestamp: Number(n.datetime ? n.datetime * 1000 : n.timestamp ?? Date.now()),
      url: n.url as string | undefined,
      confidence: 0.8,
      impact,
      sentiment,
    }
  }).filter((n) => n.title)
}

export async function fetchCompany(cfg: HarvesterConfig, ticker: string): Promise<CompanyRecord | null> {
  const base = cfg.proxyBaseUrl.replace(/\/$/, '')
  const url = `${base}${cfg.sec.basePath}/company?ticker=${encodeURIComponent(ticker)}`
  try {
    const data = await getJson<any>(url)
    return {
      ticker,
      ownership: Array.isArray(data?.ownership) ? data.ownership : [],
      affiliations: Array.isArray(data?.affiliations) ? data.affiliations : (Array.isArray(data?.peers) ? data.peers : []),
      profile: data?.profile,
      updatedAt: Date.now(),
    }
  } catch {
    return null
  }
}

export async function pushHarvesterConfigToProxy(cfg: HarvesterConfig): Promise<void> {
  const base = cfg.proxyBaseUrl.replace(/\/$/, '')
  // Proxy endpoint expected to store keys/config server-side; browser never persists raw keys beyond this call intent.
  await fetch(`${base}/proxy/config`, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({
      alpaca: cfg.alpaca,
      finnhub: cfg.finnhub,
      sec: cfg.sec,
      symbols: cfg.symbols,
      timeframe: cfg.timeframe,
    }),
  }).catch(() => {})
}

export function connectMarketStream(cfg: HarvesterConfig, onBar: (bar: HistoricBar) => void): () => void {
  if (typeof WebSocket === 'undefined') return () => {}
  const base = cfg.proxyBaseUrl.replace(/\/$/, '')
  const wsUrl = base.replace(/^http/, 'ws') + `${cfg.alpaca.wsPath}?symbols=${encodeURIComponent(cfg.symbols.join(','))}&feed=${encodeURIComponent(cfg.alpaca.feed)}`
  let ws: WebSocket | null = null
  let closed = false
  const open = () => {
    if (closed) return
    try {
      ws = new WebSocket(wsUrl)
      ws.onmessage = (e) => {
        try {
          const msg = JSON.parse(String(e.data))
          const items = Array.isArray(msg) ? msg : msg?.bars ?? msg?.data ?? []
          for (const b of items) {
            const symbol = String(b.S ?? b.symbol ?? b.ticker ?? '')
            if (!symbol) continue
            onBar({
              symbol,
              tf: cfg.timeframe,
              t: Number(b.t ?? b.timestamp ?? Date.now()),
              o: Number(b.o ?? b.open ?? b.c ?? b.price),
              h: Number(b.h ?? b.high ?? b.c ?? b.price),
              l: Number(b.l ?? b.low ?? b.c ?? b.price),
              c: Number(b.c ?? b.close ?? b.price),
              v: Number(b.v ?? b.volume ?? 0),
              source: 'alpaca-ws',
            })
          }
        } catch {}
      }
      ws.onclose = () => { if (!closed) setTimeout(open, 2000) }
      ws.onerror = () => { try { ws?.close() } catch {} }
    } catch {
      setTimeout(open, 3000)
    }
  }
  open()
  return () => { closed = true; try { ws?.close() } catch {} }
}
