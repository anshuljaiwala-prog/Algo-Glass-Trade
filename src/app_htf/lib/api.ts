// @ts-nocheck
import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import type {
  Backtest, Bot, BotEdge, BotEvent, Connection, CustomStrategySummary,
  Dashboard, EquityPoint, Me, Portfolio, Position, SearchResults, Strategy, SymbolMeta,
  Timeframe, Trade, Playbook, BookEntry,
} from '../../shared_htf/types'
import { runtime } from '../../env/runtime'
import { defaultHarvesterConfig } from '../../env/db/stores'
import { computeBotEdge, computeBookSignals, computeFleetPatterns, detectRegime, optimizeOverBars, runBacktestFromBars } from '../../env/core/analysis'
import { loadBars } from '../../env/db/stores'

export class ApiError extends Error {
  constructor(public status: number, message: string, public code?: string) { super(message) }
}

export async function api<T>(_path: string, _init?: RequestInit & { json?: unknown }): Promise<T> {
  return {} as T
}

const defaultMe: Me = {
  user: { sub: 'demo', email: 'demo@htf.local', name: 'Demo Operator' },
  workspace: { id: 'ws-demo', name: 'HTF Workspace' },
  capabilities: { auth: 'development', database: true, files: false } as any,
} as Me

export function useRuntimeSnapshot(focus?: string) {
  const [v, setV] = useState(() => runtime.snapshot(focus))
  useEffect(() => runtime.subscribe(() => setV(runtime.snapshot(focus))), [focus])
  useEffect(() => { runtime.init().catch(() => {}) }, [])
  return v
}

const baseStrategies: Strategy[] = [
  { key: 'momentum', name: 'Momentum Follower', summary: 'Rides short-term trend strength', description: 'Uses momentum and RSI confirmation with anomaly-aware gating.', risk: 'medium', tags: ['trend', 'momentum'], timeframes: ['1m','5m','15m','1h'], params: [
    { key: 'lookback', label: 'Lookback', type: 'number', default: 14, min: 5, max: 50, step: 1 },
    { key: 'threshold', label: 'Momentum threshold', type: 'number', default: 1.5, min: 0.2, max: 10, step: 0.1, unit: '%' },
  ] },
  { key: 'mean_reversion', name: 'Mean Reversion', summary: 'Fades stretched moves', description: 'Buys oversold, trims overbought using RSI.', risk: 'low', tags: ['reversion'], timeframes: ['5m','15m','1h','4h'], params: [
    { key: 'rsiLow', label: 'RSI low', type: 'number', default: 30, min: 10, max: 45, step: 1 },
    { key: 'rsiHigh', label: 'RSI high', type: 'number', default: 70, min: 55, max: 90, step: 1 },
  ] },
  { key: 'breakout', name: 'Breakout', summary: 'Trades range expansions', description: 'Enters on volatility expansion and directional confirmation.', risk: 'high', tags: ['breakout', 'volatility'], timeframes: ['15m','1h','4h','1d'], params: [
    { key: 'window', label: 'Window', type: 'number', default: 20, min: 5, max: 100, step: 1 },
  ] },
  { key: 'news_shock', name: 'News Shock', summary: 'Responds to high-impact pins', description: 'Uses screener-approved pins and decay-weighted sentiment.', risk: 'high', tags: ['news', 'event'], timeframes: ['1m','5m','15m','1h'], params: [
    { key: 'threshold', label: 'Momentum threshold', type: 'number', default: 1.0, min: 0.2, max: 10, step: 0.1, unit: '%' },
  ] },
]
const strategyNames = Object.fromEntries(baseStrategies.map(s => [s.key, s.name]))

const builtinPlans: Playbook[] = [
  { id: 'pb-crash', name: 'Defensive Hedge', regime: 'crash', strategyKey: 'mean_reversion', params: { rsiLow: 25, rsiHigh: 65 }, timeframe: '15m', riskPct: 10, note: 'Reduce exposure and wait for capitulation exhaustion.', source: 'builtin', createdAt: 0 },
  { id: 'pb-selloff', name: 'Controlled Re-entry', regime: 'selloff', strategyKey: 'mean_reversion', params: { rsiLow: 28, rsiHigh: 68 }, timeframe: '15m', riskPct: 12, note: 'Scale in carefully on oversold selloffs.', source: 'builtin', createdAt: 0 },
  { id: 'pb-hype', name: 'Trend Ride', regime: 'hype', strategyKey: 'momentum', params: { lookback: 14, threshold: 1.2 }, timeframe: '15m', riskPct: 20, note: 'Follow confirmed upside momentum with tight risk.', source: 'builtin', createdAt: 0 },
  { id: 'pb-breakout', name: 'Breakout Follow', regime: 'breakout', strategyKey: 'breakout', params: { window: 20 }, timeframe: '1h', riskPct: 18, note: 'Enter on expansion with confirmation.', source: 'builtin', createdAt: 0 },
  { id: 'pb-squeeze', name: 'Breakout Watch', regime: 'squeeze', strategyKey: 'breakout', params: { window: 20 }, timeframe: '1h', riskPct: 15, note: 'Prepare for expansion; enter only on confirmed break.', source: 'builtin', createdAt: 0 },
  { id: 'pb-uptrend', name: 'Uptrend Continuation', regime: 'uptrend', strategyKey: 'momentum', params: { lookback: 12, threshold: 0.8 }, timeframe: '1h', riskPct: 15, note: 'Stay with the prevailing trend.', source: 'builtin', createdAt: 0 },
  { id: 'pb-downtrend', name: 'Downtrend Defense', regime: 'downtrend', strategyKey: 'mean_reversion', params: { rsiLow: 22, rsiHigh: 60 }, timeframe: '1h', riskPct: 8, note: 'Defensive posture in sustained downside.', source: 'builtin', createdAt: 0 },
  { id: 'pb-range', name: 'Range Fade', regime: 'range', strategyKey: 'mean_reversion', params: { rsiLow: 35, rsiHigh: 65 }, timeframe: '1h', riskPct: 12, note: 'Fade extremes inside a range.', source: 'builtin', createdAt: 0 },
]

function now() { return Date.now() }
function makeBot(id: string, name: string, stage: any = 'paper', symbol = 'AAPL', strategyKey = 'momentum'): Bot {
  const t = now()
  return {
    id, name, strategyKey, strategyName: strategyNames[strategyKey] || strategyKey, symbols: [symbol], timeframe: '15m',
    params: {}, capital: 10000, riskPct: 20, mode: stage === 'live' ? 'live' : 'paper', stage,
    status: 'running', position: 0, connectionId: null, connectionName: null, venueIds: [], venues: [],
    riskOffStreak: 0, cash: 10000, equity: 10000, initialEquity: 10000, netDeposits: 0, realizedPnl: 0,
    roundTrips: 0, wins: 0, openPositions: 0, lastEvent: 'Initialized from runtime', createdAt: t,
    startedAt: t, lastTickAt: t, updatedAt: t,
  } as Bot
}

async function ensureAppState() {
  await runtime.init()
  const st = runtime.getState()!
  if (!Array.isArray(st.bots) || st.bots.length === 0) {
    const syms = st.harvester.symbols.length ? st.harvester.symbols : ['AAPL','MSFT','NVDA']
    st.bots = [
      { ...makeBot('bot-alpha', 'Alpha Predictor', 'paper', syms[0], 'momentum'), symbols: syms.slice(0,2) },
      { ...makeBot('bot-beta', 'Beta Harvester', 'backtest', syms[1] || syms[0], 'news_shock'), symbols: syms.slice(0,2) },
    ]
  }
  if (!Array.isArray(st.plans)) st.plans = []
  if (!st.bookOverrides || typeof st.bookOverrides !== 'object') st.bookOverrides = {}
  return st
}

async function barsBySymbol(symbols?: string[]) {
  await runtime.init()
  const cfg = runtime.getConfig()
  const syms = symbols && symbols.length ? symbols : cfg.symbols
  const out: Record<string, any[]> = {}
  for (const s of syms) {
    const mem = runtime.getBars(s) as any[]
    if (mem && mem.length) out[s] = mem
    else out[s] = await loadBars(s, cfg.timeframe).catch(() => [])
  }
  return out
}

function getPlans(st: any): Playbook[] { return [...builtinPlans, ...(Array.isArray(st.plans) ? st.plans : [])] as Playbook[] }
function getBookItems(st: any): BookEntry[] {
  const plans = getPlans(st)
  const regimes = ['crash','selloff','hype','breakout','squeeze','uptrend','downtrend','range']
  return regimes.map((regime) => {
    const def = builtinPlans.find(p=>p.regime===regime) || builtinPlans[0]
    const chosenId = st.bookOverrides?.[regime] || def.id
    const playbook = plans.find(p=>p.id===chosenId) || def
    const strategyName = strategyNames[playbook.strategyKey] || playbook.strategyKey
    return { regime, playbook, strategyName, overridden: Boolean(st.bookOverrides?.[regime]) } as any
  })
}

export const useMe = () => useQuery({ queryKey: ['me'], queryFn: async () => defaultMe, retry: false, staleTime: 60_000 })

export const useEnvironment = (focus?: string) => {
  const snap = useRuntimeSnapshot(focus)
  return useQuery({
    queryKey: ['environment', focus, snap.generatedAt, snap.markets.map(m=>m.price).join(',')],
    queryFn: async () => ({
      controls: snap.controls, read: snap.read, pins: snap.read.pins, markets: snap.markets,
      config: snap.config, screenerStats: snap.screenerStats, learning: snap.learning, connected: snap.connected,
    }),
    staleTime: 2000,
  })
}
export const useEnvironmentTrace = (focus?: string) => {
  const snap = useRuntimeSnapshot(focus)
  return useQuery({
    queryKey: ['environment-trace', focus, snap.generatedAt],
    queryFn: async () => ({ traces: [], calibration: { resolved: snap.learning.weights.samples, brier: snap.learning.brier, baseline: 0.25, bins: [], latest: [] } }),
  })
}
export const setEnvironmentControls = async (controls: any) => { runtime.setControls(controls); return { ok: true } }

export const useHarvesterConfig = () => useQuery({
  queryKey: ['harvester-config'],
  queryFn: async () => { await runtime.init(); return runtime.getConfig() },
})
export const saveHarvesterConfig = async (cfg: any) => { await runtime.updateConfig({ ...defaultHarvesterConfig, ...cfg }); return { ok: true } }
export const startHarvester = async () => { await runtime.start(); return { ok: true } }
export const stopHarvester = async () => { runtime.stop(); return { ok: true } }
export const runLearningNow = async () => runtime.runBackwardLearningOnDemand()

export const useStrategies = () => useQuery({
  queryKey: ['strategies'],
  queryFn: async () => {
    await runtime.init()
    const cfg = runtime.getConfig()
    return {
      strategies: baseStrategies,
      symbols: cfg.symbols.map((s) => ({ symbol: s, kind: 'equity' })) as SymbolMeta[],
      timeframes: [ { key: '1m' as Timeframe, label: '1 minute' }, { key: '5m' as Timeframe, label: '5 minutes' }, { key: '15m' as Timeframe, label: '15 minutes' }, { key: '1h' as Timeframe, label: '1 hour' }, { key: '4h' as Timeframe, label: '4 hours' }, { key: '1d' as Timeframe, label: '1 day' } ],
    }
  },
  staleTime: 60_000,
})

export const useBots = () => useQuery({
  queryKey: ['bots'],
  queryFn: async () => { const st = await ensureAppState(); return { items: st.bots as Bot[] } },
})
export const useBot = (id?: string) => useQuery({
  queryKey: ['bot', id],
  queryFn: async () => { const st = await ensureAppState(); const bot = (st.bots as Bot[]).find(b=>b.id===id) ?? null; return { bot, positions: [] as Position[], trades: [] as Trade[], events: [] as BotEvent[], equity: [] as EquityPoint[] } },
  enabled: Boolean(id),
})

export const useDashboard = (_days = 30) => {
  const snap = useRuntimeSnapshot()
  return useQuery({
    queryKey: ['dashboard', _days, snap.generatedAt],
    queryFn: async () => {
      const st = await ensureAppState()
      const bots = st.bots as Bot[]
      const total = bots.length
      const active = bots.filter(b=>b.status==='running').length
      const equity = snap.markets.map((m) => ({ label: m.symbol, value: m.price || 0 }))
      const events = snap.pins.slice(0,5).map((p:any)=>({ id: p.id, botId: bots[0]?.id ?? null, botName: bots[0]?.name ?? 'Bot', level: p.impactLevel==='CRITICAL'?'error':'info', message: p.title, at: p.timestamp }))
      const data: Dashboard = {
        kpis: { capitalDeployed: bots.reduce((s,b)=>s+(b.capital||0),0), liveBots: bots.filter(b=>b.mode==='live').length, activeBots: active, todayPnl: 0, winRate: null, openPositions: 0 } as any,
        equity,
        stageTotals: [ {stage:'draft',count:bots.filter(b=>b.stage==='draft').length}, {stage:'backtest',count:bots.filter(b=>b.stage==='backtest').length}, {stage:'paper',count:bots.filter(b=>b.stage==='paper').length}, {stage:'live',count:bots.filter(b=>b.stage==='live').length} ] as any,
        fleet: { running: active, paused: bots.filter(b=>b.status==='paused').length, grounded: bots.filter(b=>b.status==='stopped').length, training: bots.filter(b=>b.stage==='backtest'||b.stage==='draft').length, hangar: bots.filter(b=>b.status!=='running'&&b.mode==='paper').length, paper: bots.filter(b=>b.mode==='paper').length, live: bots.filter(b=>b.mode==='live').length, total } as any,
        attention: bots.slice(0,3),
        events,
      }
      return data
    },
  })
}

export const useConnections = () => useQuery({
  queryKey: ['connections'],
  queryFn: async () => {
    await runtime.init()
    const cfg = runtime.getConfig()
    const items: Connection[] = [
      { id: 'conn-alpaca', name: 'Alpaca Market Data (via proxy)', exchange: 'Alpaca', keyMasked: cfg.alpaca.keyId ? `••••${cfg.alpaca.keyId.slice(-4)}` : 'not set', mode: 'paper', environment: 'sandbox', createdAt: now() } as any,
      { id: 'conn-finnhub', name: 'Finnhub News (via proxy)', exchange: 'Finnhub', keyMasked: cfg.finnhub.token ? `••••${cfg.finnhub.token.slice(-4)}` : 'not set', mode: 'paper', environment: 'sandbox', createdAt: now() } as any,
      { id: 'conn-sec', name: 'SEC EDGAR (via proxy)', exchange: 'SEC EDGAR', keyMasked: 'public', mode: 'paper', environment: 'production', createdAt: now() } as any,
    ]
    return { items }
  },
})

// Toolbox & Book (persisted)
export const useToolbox = () => {
  const snap = useRuntimeSnapshot()
  return useQuery({ queryKey: ['toolbox', snap.generatedAt], queryFn: async () => {
    const st = await ensureAppState()
    const items = getPlans(st)
    const book = getBookItems(st)
    return { items, bookCoverage: new Set(book.map(b=>b.regime)).size }
  }})
}
export const useBook = () => {
  const snap = useRuntimeSnapshot()
  return useQuery({ queryKey: ['book', snap.generatedAt], queryFn: async () => {
    const st = await ensureAppState(); return { items: getBookItems(st) }
  }})
}
export const useBookSignals = () => {
  const snap = useRuntimeSnapshot()
  return useQuery({ queryKey: ['book-signals', snap.generatedAt], queryFn: async () => {
    const st = await ensureAppState()
    const bars = await barsBySymbol()
    const book = getBookItems(st)
    const items = computeBookSignals(st.bots || [], bars as any, book, strategyNames)
    return { items }
  }})
}
export const createPlan = async (draft: any) => {
  const st = await ensureAppState()
  const p: Playbook = { id: `plan-${now()}`, name: draft.name, regime: draft.regime, strategyKey: draft.strategyKey, params: draft.params||{}, timeframe: draft.timeframe||null, riskPct: draft.riskPct||25, note: draft.note||'', source: 'custom', createdAt: now() }
  st.plans = [p, ...(st.plans || [])]
  await runtime.saveState(st)
  return { playbook: p }
}
export const deletePlan = async (id: string) => {
  const st = await ensureAppState()
  st.plans = (st.plans || []).filter((p: any) => p.id !== id)
  for (const k of Object.keys(st.bookOverrides || {})) if (st.bookOverrides[k] === id) delete st.bookOverrides[k]
  await runtime.saveState(st)
  return { ok: true }
}
export const assignPlan = async (regime: string, playbookId: string) => {
  const st = await ensureAppState(); st.bookOverrides = { ...(st.bookOverrides || {}), [regime]: playbookId }; await runtime.saveState(st); return { ok: true }
}
export const clearBookEntry = async (regime: string) => {
  const st = await ensureAppState(); const bo = { ...(st.bookOverrides || {}) }; delete bo[regime]; st.bookOverrides = bo; await runtime.saveState(st); return { ok: true }
}
export const executePlan = async (input: any) => {
  const st = await ensureAppState()
  const plans = getPlans(st)
  const p = plans.find(x=>x.id===input.playbookId) || plans[0]
  // launch/update a paper bot as execution of the plan
  const id = `bot-exec-${now()}`
  const bot = { ...makeBot(id, `${p?.name || 'Plan'} · ${input.symbol}`, 'paper', input.symbol, p?.strategyKey || 'momentum'), capital: input.capital || 10000, cash: input.capital || 10000, equity: input.capital || 10000, initialEquity: input.capital || 10000, timeframe: p?.timeframe || '15m', params: p?.params || {}, lastEvent: `Executed plan ${p?.name || ''}` }
  st.bots = [bot, ...(st.bots || [])]
  await runtime.saveState(st)
  return { executed: { plan: p?.name || 'plan', symbol: input.symbol } }
}

// Derived bots analytics
export const useBotEdge = () => {
  const snap = useRuntimeSnapshot()
  return useQuery({ queryKey: ['bot-edge', snap.generatedAt], queryFn: async () => {
    const st = await ensureAppState()
    const bars = await barsBySymbol()
    const bots = (st.bots || []).map((b: any) => ({ botId: b.id, name: b.name, strategyName: b.strategyName || strategyNames[b.strategyKey] || b.strategyKey, symbol: b.symbols?.[0] || null, timeframe: b.timeframe || '1h' }))
    return computeBotEdge(bots, bars as any)
  }})
}
export const useFleetPatterns = () => {
  const snap = useRuntimeSnapshot()
  return useQuery({ queryKey: ['fleet-patterns', snap.generatedAt], queryFn: async () => {
    const st = await ensureAppState()
    const bars = await barsBySymbol()
    return computeFleetPatterns(st.bots || [], bars as any)
  }})
}

export const patchBot = async (id: string, patch: any) => {
  const st = await ensureAppState()
  st.bots = (st.bots || []).map((b: any) => b.id === id ? { ...b, ...patch, updatedAt: now(), lastEvent: patch.stage ? `Moved to ${patch.stage}` : patch.mode ? `Mode ${patch.mode}` : b.lastEvent } : b)
  await runtime.saveState(st)
  return { bot: (st.bots || []).find((b: any) => b.id === id) }
}

// Training / optimizer (real derived over stored historic bars)
export const optimizeTraining = async (input: any) => {
  await runtime.init()
  const st = await ensureAppState()
  let symbol = input.symbol
  let timeframe = input.timeframe || '1h'
  let strategyKey = input.strategyKey || 'momentum'
  let label = 'New config'
  let baseParams: Record<string, any> = {}
  let botRef: any = null
  if (input.botId) {
    botRef = (st.bots || []).find((b: any) => b.id === input.botId)
    if (botRef) {
      symbol = botRef.symbols?.[0] || symbol
      timeframe = botRef.timeframe || timeframe
      strategyKey = botRef.strategyKey || strategyKey
      label = botRef.name
      baseParams = { ...(botRef.params || {}) }
    }
  }
  const strat = baseStrategies.find(s=>s.key===strategyKey) || baseStrategies[0]
  const strategyName = strat.name
  const knobsMeta = (strat.params || []).filter((p:any)=>p.type==='number').map((p:any)=>({ key: p.key, label: p.label, unit: p.unit }))
  const bars = await loadBars(symbol, runtime.getConfig().timeframe).catch(() => runtime.getBars(symbol) as any[])
  const result = optimizeOverBars({
    bars: (bars && bars.length ? bars : runtime.getBars(symbol)) as any,
    symbol, timeframe, strategyKey, strategyName, label,
    days: Number(input.days || 180), objective: input.objective || 'sharpe',
    vary: Array.isArray(input.vary) ? input.vary : [],
    baseParams: { ...(strat.params || []).reduce((acc:any,p:any)=>{acc[p.key]=p.default;return acc}, {}), ...baseParams },
    knobsMeta,
  })
  return result
}

export const useBacktests = () => {
  const snap = useRuntimeSnapshot()
  return useQuery({ queryKey: ['backtests', snap.generatedAt], queryFn: async () => {
    const st = await ensureAppState()
    const items = ([...(st.backtests || [])] as Backtest[]).sort((a: any, b: any) => (b.createdAt || 0) - (a.createdAt || 0))
    const used = items.reduce((s: number, b: any) => s + (Number(b.capital) || 0), 0)
    const total = 1_000_000
    return { items, sim: { total, used, available: Math.max(0, total - used), limit: total } as any }
  }})
}
export const useBacktest = (id?: string) => useQuery({
  queryKey: ['backtest', id],
  queryFn: async () => {
    if (!id) return null
    const st = await ensureAppState()
    const backtest = (st.backtests || []).find((b: any) => b.id === id) || null
    return backtest ? { backtest } : null
  },
  enabled: Boolean(id),
})
export const useBacktestDetail = (id?: string) => useBacktest(id)
export const useBacktestMarket = (id?: string) => useQuery({
  queryKey: ['backtest-market', id],
  queryFn: async () => {
    if (!id) return { candles: [], bars: 0 }
    const st = await ensureAppState()
    const bt = (st.backtests || []).find((b: any) => b.id === id)
    if (!bt) return { candles: [], bars: 0 }
    const bars = await loadBars(bt.symbol, runtime.getConfig().timeframe).catch(() => runtime.getBars(bt.symbol) as any[])
    const use = (bars || []).filter((b: any) => b.t >= bt.from && b.t <= bt.to)
    const src = use.length ? use : (bars || []).slice(-Math.max(30, Math.min((bars || []).length, 1000)))
    const maxCandles = 400
    let candles = src.map((b: any) => ({ t: b.t, o: b.o, h: b.h, l: b.l, c: b.c, v: b.v ?? 0 }))
    if (candles.length > maxCandles) {
      const bucket = Math.ceil(candles.length / maxCandles)
      const out: any[] = []
      for (let i = 0; i < candles.length; i += bucket) {
        const chunk = candles.slice(i, i + bucket)
        out.push({ t: chunk[0]!.t, o: chunk[0]!.o, h: Math.max(...chunk.map((x:any)=>x.h)), l: Math.min(...chunk.map((x:any)=>x.l)), c: chunk[chunk.length-1]!.c, v: chunk.reduce((s:number,x:any)=>s+(x.v||0),0) })
      }
      candles = out
    }
    return { candles, bars: src.length }
  },
  enabled: Boolean(id),
})

export const usePaperBook = () => {
  const snap = useRuntimeSnapshot()
  return useQuery({ queryKey: ['paper-book', snap.generatedAt], queryFn: async () => {
    const st = await ensureAppState()
    const bots = (st.bots || []).filter((b:any)=>b.mode==='paper')
    const capital = bots.reduce((s:number,b:any)=>s+(b.capital||0),0)
    const equity = bots.reduce((s:number,b:any)=>s+(b.equity||b.capital||0),0)
    const pnl = equity - capital
    return {
      summary: { bots: bots.length, capital, equity, pnl, realizedPnl: 0, unrealizedPnl: pnl, fees: 0, fills: 0, roundTrips: 0, wins: 0, winRate: null, netFunding: 0, openPositions: 0 },
      equity: snap.markets.map(m=>({ label: m.symbol, value: m.price || 0 })),
      bots, funding: [],
    } as any
  }})
}
export const usePortfolio = () => useQuery({ queryKey: ['portfolio'], queryFn: async () => ({ summary: { startingCapital:0,currentEquity:0,launchCapital:0,netPnl:0,netPnlPct:0,realizedPnl:0,unrealizedPnl:0,deposits:0,withdrawals:0,netFunding:0,fees:0,grossProfit:0,grossLoss:0,profitFactor:null,expectedWinRate:null,roundTrips:0,wins:0,fills:0,bots:0,activeBots:0,openPositions:0 }, equity: [], weekly: [], bots: [], positions: [], transactions: [], funding: [] } as Portfolio) })

export const useSearch = (q: string) => useQuery({ queryKey: ['search', q], queryFn: async () => {
  const st = await ensureAppState(); const qq = q.toLowerCase()
  return { bots: (st.bots||[]).filter((b:any)=>b.name.toLowerCase().includes(qq)).map((b:any)=>({id:b.id,name:b.name,strategyName:b.strategyName})) as any, strategies: baseStrategies.filter(s=>s.name.toLowerCase().includes(qq)).map(s=>({key:s.key,name:s.name,risk:s.risk})) as any } as SearchResults
}, enabled: q.trim().length > 0 })

export const useApiMutation = (fn: any, keys?: any, opts?: any) => {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: fn,
    onSuccess: async (...a: any[]) => { if (Array.isArray(keys)) for (const k of keys) await qc.invalidateQueries({ queryKey: [k] }); opts?.onSuccess?.(...a) },
    onError: opts?.onError,
  })
}

// misc/compat
export const useCustomStrategies = () => useQuery({ queryKey: ['custom-strategies'], queryFn: async () => ({ items: [] as CustomStrategySummary[] }) })
export const useCustomStrategy = (_id?: string) => useQuery({ queryKey: ['custom-strategy', _id], queryFn: async () => null as any, enabled: false })
export const uploadCustomStrategy = async (_rules: unknown) => ({ strategy: {} as any, detail: {}, durable: false })
export const deleteCustomStrategy = async (_id: string) => ({ ok: true as const, removed: 0 })
export const useBotAccuracy = (_id?: string) => useQuery({ queryKey: ['bot-accuracy', _id], queryFn: async () => null as any, enabled: false })
export const useBotPatterns = (_id?: string) => useQuery({ queryKey: ['bot-patterns', _id], queryFn: async () => null as any, enabled: false })
export const useInstruments = () => useQuery({ queryKey: ['instruments'], queryFn: async () => ({}) as any })
export const useCandles = (_s?: string) => useQuery({ queryKey: ['candles', _s], queryFn: async () => ([] as any[]), enabled: false })
export const signOut = async () => {}
export const useSignOut = () => ({ mutate: () => {}, isPending: false } as any)
export const addDemoConnections = async () => ({ added: 0 })
export const deleteConnection = async (_id: string) => ({ grounded: 0 })
export const refreshInstrumentMaster = async () => ({ contracts: 0 })
export const testConnection = async (_id: string) => ({ ok: true, message: 'Configured via local proxy. Save config and Start Harvester to ingest live data.' })
export const useInstrumentMaster = () => useQuery({ queryKey: ['instrument-master'], queryFn: async () => ({ contracts: 0, syncedAt: null, ttlMs: 0, underlyings: [] } as any) })
export const adjustFunding = async (_id: string, _amount: number) => ({})
export const controlBot = async (_id: string, _action: string) => ({})
export type BotPatch = any
export type OptimizeResult = any
export type OptimizeRunRow = any
export const usePlans = () => useQuery({ queryKey: ['plans'], queryFn: async () => { const st = await ensureAppState(); return { items: st.plans || [] } as any } })
export const useTrainingStatus = () => {
  const snap = useRuntimeSnapshot()
  return useQuery({ queryKey: ['training-status', snap.generatedAt], queryFn: async () => ({ learning: snap.learning, bars: snap.markets.reduce((s,m)=>s+m.bars,0), symbols: snap.markets.length }) })
}
export const useEnvironmentControls = () => useQuery({ queryKey: ['env-controls'], queryFn: async () => runtime.controls })
export const usePortfolioBots = () => useQuery({ queryKey: ['portfolio-bots'], queryFn: async () => ({ items: [] } as any) })
export const useConnectionsList = useConnections
export const useStrategiesList = useStrategies
export const runBacktest = async (input: any) => {
  await runtime.init()
  const st = await ensureAppState()
  const symbol = input.symbol || runtime.getConfig().symbols[0] || 'AAPL'
  const timeframe = input.timeframe || runtime.getConfig().timeframe || '1h'
  const strategyKey = input.strategyKey || 'momentum'
  const strat = baseStrategies.find(s => s.key === strategyKey)
  const strategyName = strategyKey === 'custom' ? (input?.rules?.name || 'Custom rules') : (strat?.name || strategyKey)
  const bars = await loadBars(symbol, runtime.getConfig().timeframe).catch(() => runtime.getBars(symbol) as any[])
  const src = (bars && bars.length ? bars : runtime.getBars(symbol)) as any[]
  const days = Math.max(1, Number(input.days || 30))
  const to = src.length ? src[src.length - 1]!.t : Date.now()
  const from = to - days * 24 * 3600 * 1000
  const baseParams = strat ? (strat.params || []).reduce((acc: any, p: any) => { acc[p.key] = p.default; return acc }, {}) : {}
  const params = { ...baseParams, ...(input.params || {}) }
  const capital = Number(input.capital || 10000)
  const id = `bt-${now()}-${Math.random().toString(36).slice(2, 7)}`
  const name = `${strategyName} · ${symbol} · ${timeframe}`
  const result = runBacktestFromBars({ id, name, strategyKey, strategyName, symbol, timeframe, params, capital, bars: src, from, to })
  // store full backtest (with trades/curve/metrics/accuracy)
  st.backtests = [result.backtest, ...(st.backtests || [])].slice(0, 100)
  await runtime.saveState(st)
  // list endpoint can be treated as lightweight but we keep shape simple
  return { backtest: result.backtest }
}
export const createBot = async (_input: any) => ({ id: 'demo' })
export const updateBot = async (_id: string, _input: any) => patchBot(_id, _input)
export const botAction = async (_id: string, _action: string) => ({})
export const createConnection = async (_input: any) => ({})
export type BacktestInput = any
export type ImportIntent = any
export type LaunchInput = any
export const deleteBacktest = async (id: string) => {
  const st = await ensureAppState()
  st.backtests = (st.backtests || []).filter((b: any) => b.id !== id)
  await runtime.saveState(st)
  return { ok: true }
}
export const deleteBot = async (_id: string) => {
  const st = await ensureAppState(); st.bots = (st.bots || []).filter((b:any)=>b.id!==_id); await runtime.saveState(st); return { ok: true }
}
export const fetchMarketHistory = async (_s: string, _t?: any) => ([])
export const importBots = async (_input: any) => ({ imported: 0, errors: [] })
export const importBotsFromGithub = async (_url: string) => ({ imported: 0, errors: [] })
export const launchBot = async (_input: any) => ({ id: 'demo' })
export const updateConnection = async (_id: string, _input: any) => ({})
export const uploadConnections = async (_input: any) => ({})
export const useRunBacktest = () => ({ mutate: () => {}, mutateAsync: async () => ({}), isPending: false } as any)
export const useCreateBot = () => ({ mutate: () => {}, mutateAsync: async () => ({}), isPending: false } as any)
export const useUpdateBot = () => ({ mutate: () => {}, mutateAsync: async () => ({}), isPending: false } as any)
export const useDeleteBot = () => ({ mutate: () => {}, mutateAsync: async () => ({}), isPending: false } as any)
export const useBotAction = () => ({ mutate: () => {}, mutateAsync: async () => ({}), isPending: false } as any)
export const useCreateConnection = () => ({ mutate: () => {}, mutateAsync: async () => ({}), isPending: false } as any)
export const useDeleteConnection = () => ({ mutate: () => {}, mutateAsync: async () => ({}), isPending: false } as any)
export const useSeedDemo = () => ({ mutate: () => {}, mutateAsync: async () => ({}), isPending: false } as any)
export const useClearDemo = () => ({ mutate: () => {}, mutateAsync: async () => ({}), isPending: false } as any)
export type BookSignal = any
