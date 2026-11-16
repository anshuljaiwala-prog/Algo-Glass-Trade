import { loadAppState, saveAppState, loadBars, saveBars, loadPins, savePins, loadCompanies, saveCompany, defaultHarvesterConfig, type AppStateRecord, type HarvesterConfig, type HistoricBar, type PinRecord } from './db/stores'
import { fetchHistoricBars, fetchNews, fetchCompany, connectMarketStream, pushHarvesterConfigToProxy } from './harvester/proxy'
import { createScreenerState, processEvents, type ScreenerEvent, type ScreenerState } from './core/screener'
import { decayPins, aggregateSentiment, type Pin } from './core/decay'
import { forwardChain, backwardUpdate, DEFAULT_WEIGHTS, type LearnedWeights, type MarketFact } from './core/inference'
import { detectAnomaly } from './core/tools'

export interface EnvSnapshot {
  generatedAt: number
  controls: { paused: boolean; pauseBuys: boolean }
  config: HarvesterConfig
  markets: { symbol: string; price: number; changePct: number; bars: number; anomaly: string }[]
  pins: (Pin & { weight: number; effectiveSentiment: number })[]
  read: any
  screenerStats: { accepted: number; rejected: Record<string, number> }
  learning: { weights: LearnedWeights; brier: number | null }
  connected: { stream: boolean; lastPollAt: number | null; errors: string[] }
}

type Listener = () => void

class EnvRuntime {
  state: AppStateRecord | null = null
  bars: Record<string, HistoricBar[]> = {}
  pins: PinRecord[] = []
  companies: Record<string, any> = {}
  screenerState: ScreenerState | null = null
  screenerStats = { accepted: 0, rejected: {} as Record<string, number> }
  controls = { paused: false, pauseBuys: false }
  connected = { stream: false, lastPollAt: null as number | null, errors: [] as string[] }
  listeners = new Set<Listener>()
  stopStream: (() => void) | null = null
  pollTimer: any = null

  subscribe(fn: Listener) { this.listeners.add(fn); return () => this.listeners.delete(fn) }
  emit() { for (const fn of this.listeners) try { fn() } catch {} }

  async init() {
    if (this.state) return
    this.state = await loadAppState()
    this.pins = await loadPins()
    const comps = await loadCompanies()
    for (const c of comps) this.companies[c.ticker] = c
    for (const s of this.state.harvester.symbols) {
      this.bars[s] = await loadBars(s, this.state.harvester.timeframe).catch(() => [])
    }
    const cfg = this.state.harvester.screener
    this.screenerState = createScreenerState(Date.now(), {
      bucketCapacity: 20, refillPerSec: 0.5, minConfidence: cfg.minConfidence,
      dedupWindowMs: cfg.dedupWindowMs, dedupThreshold: cfg.dedupThreshold, maxQueue: 200,
    })
  }

  getState() { return this.state }
  async saveState(next?: AppStateRecord) {
    if (next) this.state = next
    if (this.state) await saveAppState(this.state)
    this.emit()
  }
  getBars(symbol?: string) {
    if (symbol) return this.bars[symbol] ?? []
    return this.bars
  }
  getCompanies() { return this.companies }
  getPins() { return this.pins }
  getConfig() { return this.state?.harvester ?? defaultHarvesterConfig }

  async updateConfig(next: HarvesterConfig) {
    await this.init()
    this.state!.harvester = next
    await saveAppState(this.state!)
    await pushHarvesterConfigToProxy(next).catch(() => {})
    this.emit()
  }

  async start() {
    await this.init()
    const cfg = this.getConfig()
    this.connected.errors = []
    await Promise.all(cfg.symbols.map(async (s) => {
      try {
        const bars = await fetchHistoricBars(cfg, s)
        if (bars.length) {
          this.bars[s] = mergeBars(this.bars[s] ?? [], bars)
          await saveBars(bars)
        }
      } catch (e: any) { this.connected.errors.push(`bars ${s}: ${e?.message ?? e}`) }
      try {
        const c = await fetchCompany(cfg, s)
        if (c) { this.companies[s] = c; await saveCompany(c) }
      } catch (e: any) { this.connected.errors.push(`company ${s}: ${e?.message ?? e}`) }
    }))
    await this.pollNews()
    if (this.pollTimer) clearInterval(this.pollTimer)
    this.pollTimer = setInterval(() => this.pollNews().catch(() => {}), Math.max(15000, cfg.finnhub.pollMs || 60000))
    if (this.stopStream) this.stopStream()
    this.stopStream = connectMarketStream(cfg, (bar) => {
      this.bars[bar.symbol] = mergeBars(this.bars[bar.symbol] ?? [], [bar])
      saveBars([bar]).catch(() => {})
      this.connected.stream = true
      this.emit()
    })
    this.emit()
  }

  stop() {
    if (this.stopStream) { this.stopStream(); this.stopStream = null }
    if (this.pollTimer) { clearInterval(this.pollTimer); this.pollTimer = null }
    this.connected.stream = false
    this.emit()
  }

  async pollNews() {
    await this.init()
    const cfg = this.getConfig()
    try {
      const news = await fetchNews(cfg)
      this.connected.lastPollAt = Date.now()
      const events: ScreenerEvent[] = news.map((n) => ({
        id: n.id, text: `${n.title}. ${n.summary}`, source: n.source, confidence: n.confidence,
        impact: n.impact, at: n.timestamp, ticker: n.ticker,
      }))
      const scfg = cfg.screener
      const res = processEvents(events, this.screenerState!, Date.now(), {
        bucketCapacity: 20, refillPerSec: 0.5, minConfidence: scfg.minConfidence,
        dedupWindowMs: scfg.dedupWindowMs, dedupThreshold: scfg.dedupThreshold, maxQueue: 200,
      })
      this.screenerStats.accepted += res.accepted.length
      for (const r of res.rejected) this.screenerStats.rejected[r.reason] = (this.screenerStats.rejected[r.reason] ?? 0) + 1
      const newPins: PinRecord[] = res.accepted.map((e) => {
        const src = news.find((n) => n.id === e.id)
        return {
          id: e.id, ticker: e.ticker || cfg.symbols[0] || 'MKT', title: (src?.title ?? e.text).slice(0, 140),
          summary: (src?.summary ?? e.text).slice(0, 300), source: e.source, timestamp: e.at,
          impactLevel: e.impact, sentiment: src?.sentiment ?? 0, confidence: e.confidence,
        }
      })
      if (newPins.length) {
        const byId = new Map(this.pins.map((p) => [p.id, p]))
        for (const p of newPins) byId.set(p.id, p)
        this.pins = Array.from(byId.values()).sort((a, b) => b.timestamp - a.timestamp).slice(0, 200)
        await savePins(this.pins)
      }
    } catch (e: any) {
      this.connected.errors.push(`news: ${e?.message ?? e}`)
    }
    this.emit()
  }

  getWeights(): LearnedWeights {
    return (this.state?.weights?.['global'] as LearnedWeights) ?? { ...DEFAULT_WEIGHTS }
  }

  async runBackwardLearningOnDemand() {
    await this.init()
    const cfg = this.getConfig()
    let w = this.getWeights()
    for (const s of cfg.symbols) {
      const series = this.bars[s] ?? []
      if (series.length < 10) continue
      for (let i = 8; i < series.length - 1; i++) {
        const windowBars = series.slice(0, i + 1).map((b) => ({ t: b.t, o: b.o, h: b.h, l: b.l, c: b.c, v: b.v }))
        const now = series[i]!.t
        const decayed = decayPins(this.pins.filter((p) => p.ticker === s) as any as Pin[], now) as any
        const market: MarketFact = { symbol: s, bars: windowBars, ownershipBias: ownershipBias(this.companies[s]) }
        const fwd = forwardChain(market, decayed, w)
        const realized = ((series[i + 1]!.c - series[i]!.c) / series[i]!.c) * 100
        w = backwardUpdate(w, { predictedUpProb: fwd.prediction.probability, realizedReturnPct: realized, contributing: fwd.proposals.filter(p=>p.conviction>0.2).map(p=>p.agent) as any })
      }
    }
    this.state!.weights['global'] = w
    await saveAppState(this.state!)
    this.emit()
    return w
  }

  snapshot(focus?: string): EnvSnapshot {
    const cfg = this.getConfig()
    const now = Date.now()
    const decayed = decayPins(this.pins as any as Pin[], now).map((p) => ({ ...p }))
    const activePins = decayed.filter((p) => p.weight >= 0.01).sort((a, b) => b.weight - a.weight)
    const markets = cfg.symbols.map((s) => {
      const series = this.bars[s] ?? []
      const last = series[series.length - 1]
      const prev = series[Math.max(0, series.length - 2)]
      const changePct = last && prev && prev.c ? ((last.c - prev.c) / prev.c) * 100 : 0
      const anomaly = detectAnomaly(series.slice(-30).map((b) => ({ t: b.t, o: b.o, h: b.h, l: b.l, c: b.c, v: b.v })))
      return { symbol: s, price: last?.c ?? 0, changePct, bars: series.length, anomaly: anomaly.signal }
    })
    const focusSymbol = focus && cfg.symbols.includes(focus) ? focus : cfg.symbols[0] || 'AAPL'
    const focusBars = (this.bars[focusSymbol] ?? []).slice(-120).map((b) => ({ t: b.t, o: b.o, h: b.h, l: b.l, c: b.c, v: b.v }))
    const focusPins = activePins.filter((p) => p.ticker === focusSymbol) as any
    const market: MarketFact = { symbol: focusSymbol, bars: focusBars, ownershipBias: ownershipBias(this.companies[focusSymbol]) }
    const fwd = forwardChain(market, focusPins, this.getWeights())
    const company = this.companies[focusSymbol] ?? { ticker: focusSymbol, ownership: [], affiliations: [], updatedAt: 0 }
    const regime = fwd.verdict.bias > 0.2 ? 'RISK_ON_BOOM' : fwd.verdict.bias < -0.2 ? 'RISK_OFF_CONTAGION' : 'NEUTRAL'
    const weights = this.getWeights()
    return {
      generatedAt: now,
      controls: this.controls,
      config: cfg,
      markets,
      pins: activePins.slice(0, 20) as any,
      read: {
        regime,
        markets: markets.map((m) => ({ symbol: m.symbol, changePct: m.changePct, rsi: 50, anomaly: { signal: m.anomaly } })),
        pins: activePins.slice(0, 20).map((p) => ({ id: p.id, ticker: p.ticker, title: p.title, source: p.source, impactLevel: p.impactLevel, sentiment: p.sentiment, timestamp: p.timestamp, reads: 1, firstSeen: p.timestamp, lastSeen: p.timestamp, summary: p.summary })),
        inferences: fwd.proposals.map((p) => ({ inferredFact: p.rationale, bias: p.bias > 0 ? 'bullish' : p.bias < 0 ? 'bearish' : 'neutral', salience: p.conviction, nextAction: p.bias > 0 ? 'consider long' : p.bias < 0 ? 'consider hedge' : 'hold', triggeredByRule: p.agent })),
        proposals: fwd.proposals,
        verdict: fwd.verdict,
        nextMove: { move: fwd.prediction.move, probability: fwd.prediction.probability, rationale: fwd.prediction.rationale, factsAvailable: true, candidates: [{ move: fwd.prediction.move, probability: fwd.prediction.probability, rationale: fwd.prediction.rationale }] },
        company: { ticker: focusSymbol, ownership: company.ownership ?? [], affiliations: company.affiliations ?? [], sentimentScore: aggregateSentiment(focusPins), institutionalPct: ownershipBias(company), factsAvailable: (company.ownership ?? []).length > 0 || (company.affiliations ?? []).length > 0 },
        screened: { rejectedBars: 0, rejectedPins: Object.values(this.screenerStats.rejected).reduce((a,b)=>a+b,0), barReasons: {}, pinReasons: { ...this.screenerStats.rejected } },
      },
      screenerStats: { ...this.screenerStats },
      learning: { weights, brier: weights.samples ? weights.brierSum / weights.samples : null },
      connected: this.connected,
    }
  }

  setControls(patch: Partial<{ paused: boolean; pauseBuys: boolean }>) {
    this.controls = { ...this.controls, ...patch }
    this.emit()
  }
}

function mergeBars(existing: HistoricBar[], incoming: HistoricBar[]): HistoricBar[] {
  const map = new Map<string, HistoricBar>()
  for (const b of existing) map.set(`${b.t}`, b)
  for (const b of incoming) if (Number.isFinite(b.c)) map.set(`${b.t}`, b)
  return Array.from(map.values()).sort((a, b) => a.t - b.t).slice(-5000)
}
function ownershipBias(company: any): number {
  const own = company?.ownership
  if (!Array.isArray(own) || own.length === 0) return 0
  const inst = own.filter((o: any) => /institution/i.test(String(o.holderType ?? o.type ?? ''))).reduce((s: number, o: any) => s + Number(o.percentage ?? o.pct ?? 0), 0)
  return Math.max(-1, Math.min(1, inst > 0.3 ? 0.3 : inst > 0 ? 0.1 : 0))
}

export const runtime = new EnvRuntime()
