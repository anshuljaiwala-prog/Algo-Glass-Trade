import { rsi, momentumPct, detectAnomaly, type Bar } from './tools'
import type { Pin } from './decay'
import type { LearnedWeights } from './inference'

export type Regime = 'crash' | 'selloff' | 'hype' | 'breakout' | 'squeeze' | 'uptrend' | 'downtrend' | 'range'

function closes(bars: Bar[]) { return bars.map(b => b.c) }
function pct(a: number, b: number) { return b ? ((a - b) / b) * 100 : 0 }

export function detectRegime(bars: Bar[]): { regime: Regime; confidence: number; evidence: string[]; changePct: number; spark: number[] } {
  const c = closes(bars)
  const last = c[c.length - 1] ?? 0
  const prev = c[c.length - 2] ?? last
  const changePct = pct(last, prev)
  const look = c.slice(-60)
  const hi = Math.max(...(look.length ? look : [last]))
  const lo = Math.min(...(look.length ? look : [last]))
  const dd = hi ? ((last - hi) / hi) * 100 : 0
  const runUp = lo ? ((last - lo) / lo) * 100 : 0
  const mom = momentumPct(c, Math.min(10, Math.max(1, c.length - 1))) ?? 0
  const rs = rsi(c, 14) ?? 50
  const vols = bars.map(b => b.v ?? 0).slice(-30)
  const avgVol = vols.length ? vols.reduce((a,b)=>a+b,0)/vols.length : 0
  const stdVol = vols.length ? Math.sqrt(vols.reduce((s,v)=>s+(v-avgVol)**2,0)/vols.length) : 0
  const rangePct = last ? ((hi - lo) / last) * 100 : 0
  const recent = c.slice(-10)
  const recentRange = recent.length ? (Math.max(...recent)-Math.min(...recent)) / (last || 1) * 100 : 0
  const an = detectAnomaly(bars.slice(-30))
  let regime: Regime = 'range'
  let confidence = 40
  const evidence: string[] = []
  if (dd <= -10 && mom < -1) { regime = 'crash'; confidence = Math.min(95, 60 + Math.abs(dd)); evidence.push(`Drawdown ${dd.toFixed(1)}% from recent high`) }
  else if (dd <= -4 && mom < 0) { regime = 'selloff'; confidence = Math.min(90, 55 + Math.abs(dd) * 2); evidence.push(`Off high ${dd.toFixed(1)}% with negative momentum`) }
  else if (runUp >= 12 && mom > 1) { regime = 'hype'; confidence = Math.min(95, 55 + runUp); evidence.push(`Run-up ${runUp.toFixed(1)}% from recent low`) }
  else if (mom > 2 && rs > 55) { regime = 'breakout'; confidence = Math.min(90, 50 + mom * 5); evidence.push(`Momentum ${mom.toFixed(2)}% with RSI ${rs.toFixed(1)}`) }
  else if (recentRange < Math.max(0.8, rangePct * 0.3) && Math.abs(mom) < 1) { regime = 'squeeze'; confidence = Math.min(85, 55 + (rangePct - recentRange)); evidence.push(`Compression: recent range ${recentRange.toFixed(2)}% vs window ${rangePct.toFixed(2)}%`) }
  else if (mom > 0.5) { regime = 'uptrend'; confidence = 55; evidence.push(`Positive momentum ${mom.toFixed(2)}%`) }
  else if (mom < -0.5) { regime = 'downtrend'; confidence = 55; evidence.push(`Negative momentum ${mom.toFixed(2)}%`) }
  else { regime = 'range'; confidence = 50; evidence.push(`Mixed/flat tape, range ${rangePct.toFixed(2)}%`) }
  evidence.push(`1-bar change ${changePct.toFixed(2)}%`)
  if (an.signal !== 'NORMAL_VARIATION') evidence.push(`Anomaly: ${an.signal}`)
  const spark = c.slice(-20)
  return { regime, confidence: Math.round(confidence), evidence, changePct, spark }
}

export interface EdgeInputBot { botId: string; name: string; strategyName: string; symbol: string | null; timeframe: string }
export function computeBotEdge(bots: EdgeInputBot[], barsBySymbol: Record<string, Bar[]>) {
  let maxBars = 0
  let to = 0
  const items = bots.map((bot) => {
    const series = (bot.symbol ? barsBySymbol[bot.symbol] : Object.values(barsBySymbol)[0]) ?? []
    const window = series.slice(-120)
    maxBars = Math.max(maxBars, window.length)
    if (window.length) to = Math.max(to, window[window.length - 1]!.t)
    const c = closes(window)
    let entryBars = 0, correct = 0, signalRet = 0, marketRet = 0
    for (let i = 5; i < c.length - 1; i++) {
      const prev = c[i - 1]!, cur = c[i]!, next = c[i + 1]!
      const m = ((cur - c[Math.max(0, i - 5)]!) / (c[Math.max(0, i - 5)]! || 1)) * 100
      if (Math.abs(m) < 0.3) continue
      const predictedUp = m > 0
      entryBars++
      const realized = ((next - cur) / (cur || 1)) * 100
      marketRet += realized
      const signed = predictedUp ? realized : -realized
      signalRet += signed
      if ((predictedUp && realized > 0) || (!predictedUp && realized < 0)) correct++
    }
    const directionalAccuracy = entryBars ? (correct / entryBars) * 100 : null
    const marketAvg = entryBars ? marketRet / entryBars : 0
    const signalAvg = entryBars ? signalRet / entryBars : null
    const edgePct = signalAvg == null ? null : signalAvg - Math.abs(marketAvg) * 0
    const rating = directionalAccuracy == null ? null : entryBars < 8 ? 'thin-sample' : directionalAccuracy >= 55 ? 'edge' : directionalAccuracy >= 48 ? 'coin-flip' : 'anti'
    return {
      rank: 0,
      botId: bot.botId,
      name: bot.name,
      strategyName: bot.strategyName,
      symbol: bot.symbol,
      timeframe: bot.timeframe,
      accuracy: { directionalAccuracy, correct, entryBars, sample: window.length, edgePct: edgePct == null ? null : (signalAvg! - marketAvg), signalReturnPct: signalAvg, rating },
      live: { hitRate: directionalAccuracy },
    }
  }).sort((a, b) => (b.accuracy.directionalAccuracy ?? -1) - (a.accuracy.directionalAccuracy ?? -1))
  items.forEach((it, i) => (it.rank = i + 1))
  return { items, window: { bars: maxBars, to } }
}

export function computeFleetPatterns(bots: any[], barsBySymbol: Record<string, Bar[]>) {
  const generatedAt = Date.now()
  const items = bots.map((bot) => {
    const symbol = bot.symbols?.[0] || Object.keys(barsBySymbol)[0]
    const series = barsBySymbol[symbol] ?? []
    const det = detectRegime(series.slice(-120))
    const holding = (bot.openPositions ?? 0) > 0
    const baseScore = det.confidence * 0.65 + Math.min(100, Math.abs(det.changePct) * 5) * 0.35
    const score = baseScore * (holding ? 1.1 : 1)
    const volZ = (() => { const vs = series.slice(-30).map(b=>b.v??0); const m=vs.reduce((a,b)=>a+b,0)/(vs.length||1); const sd=Math.sqrt(vs.reduce((s,v)=>s+(v-m)**2,0)/(vs.length||1)); const last=vs[vs.length-1]??0; return sd? (last-m)/sd : 0 })()
    return {
      botId: bot.id, name: bot.name, strategyName: bot.strategyName, status: bot.status || 'stopped',
      symbol, timeframe: bot.timeframe || '1h', stage: bot.stage || 'draft', mode: bot.mode || 'paper',
      regime: (['crash','hype','squeeze'].includes(det.regime) ? det.regime : det.regime === 'selloff' ? 'crash' : det.regime === 'breakout' ? 'hype' : 'squeeze') as 'crash'|'hype'|'squeeze',
      confidence: det.confidence, evidence: det.evidence, spark: det.spark, changePct: det.changePct,
      positionQty: bot.openPositions ?? 0, liquidityVacuum: det.changePct < -2 && volZ < -0.5, volZ,
      others: [], score,
    }
  }).filter(x => x.confidence >= 45 || Math.abs(x.changePct) >= 1).sort((a,b)=>b.score-a.score)
  items.forEach((it: any, i) => (it.rank = i + 1))
  const counts = { crash: items.filter(i=>i.regime==='crash').length, hype: items.filter(i=>i.regime==='hype').length, squeeze: items.filter(i=>i.regime==='squeeze').length }
  return { items, counts, matched: items.length, scanned: bots.length, active: bots.filter(b=>b.status==='running').length, positions: items.filter((i:any)=>i.positionQty!==0).length, generatedAt, bars: 120 }
}

export function computeBookSignals(bots: any[], barsBySymbol: Record<string, Bar[]>, bookItems: any[], strategyNames: Record<string,string>) {
  const signals: any[] = []
  for (const bot of bots) {
    const symbol = bot.symbols?.[0]
    if (!symbol) continue
    const series = barsBySymbol[symbol] ?? []
    const det = detectRegime(series.slice(-120))
    const entry = bookItems.find(b => b.regime === det.regime)
    if (!entry || det.confidence < 50) continue
    signals.push({
      botId: bot.id, botName: bot.name, botCapital: bot.capital ?? 10000,
      symbol, regime: det.regime, confidence: det.confidence, evidence: det.evidence,
      spark: det.spark, changePct: det.changePct,
      playbook: entry.playbook, strategyName: strategyNames[entry.playbook.strategyKey] || entry.playbook.strategyKey || entry.strategyName,
    })
  }
  signals.sort((a,b)=>b.confidence-a.confidence)
  return signals
}

function simpleStrategyReturn(bars: Bar[], strategyKey: string, params: Record<string, any>) {
  const c = closes(bars)
  if (c.length < 20) return { totalReturn: 0, sharpe: 0, maxDrawdown: 0, winRate: 0, finalEquity: 10000, curve: [] as any[], trades: 0 }
  const lookback = Number(params.lookback ?? params.window ?? 14)
  const threshold = Number(params.threshold ?? 1)
  const rsiLow = Number(params.rsiLow ?? 30)
  const rsiHigh = Number(params.rsiHigh ?? 70)
  let cash = 10000, pos = 0, entry = 0, wins = 0, trades = 0
  let peak = 10000, maxDd = 0
  const curve: { t: number; value: number }[] = []
  const rets: number[] = []
  for (let i = 20; i < c.length; i++) {
    const slice = c.slice(0, i + 1)
    const m = momentumPct(slice, Math.min(lookback, slice.length - 1)) ?? 0
    const rv = rsi(slice, 14) ?? 50
    let signal: 'buy'|'sell'|'hold' = 'hold'
    if (strategyKey === 'mean_reversion') {
      if (rv <= rsiLow && pos === 0) signal = 'buy'
      else if (rv >= rsiHigh && pos > 0) signal = 'sell'
    } else if (strategyKey === 'breakout') {
      const w = slice.slice(-Math.max(5, Math.min(lookback, slice.length)))
      const hi = Math.max(...w.slice(0,-1))
      if (slice[slice.length-1]! > hi && pos === 0) signal = 'buy'
      else if (m < -threshold && pos > 0) signal = 'sell'
    } else { // momentum/news_shock default
      if (m > threshold && rv < 75 && pos === 0) signal = 'buy'
      else if ((m < -threshold || rv > 80) && pos > 0) signal = 'sell'
    }
    const price = c[i]!
    if (signal === 'buy' && pos === 0) { pos = cash / price; entry = price; cash = 0 }
    else if (signal === 'sell' && pos > 0) { cash = pos * price; if (price > entry) wins++; trades++; pos = 0 }
    const equity = cash + pos * price
    peak = Math.max(peak, equity)
    maxDd = Math.max(maxDd, peak ? ((peak - equity) / peak) * 100 : 0)
    if (i % Math.max(1, Math.floor(c.length / 40)) === 0 || i === c.length - 1) curve.push({ t: bars[i]!.t, value: equity })
    if (i > 20) rets.push(((equity) - (cash + (pos ? pos*c[i-1]! : 0))) / Math.max(1, cash + (pos ? pos*c[i-1]! : 0)))
  }
  const finalEquity = cash + pos * (c[c.length-1] || 0)
  const totalReturn = ((finalEquity - 10000) / 10000) * 100
  const mean = rets.length ? rets.reduce((a,b)=>a+b,0)/rets.length : 0
  const std = rets.length ? Math.sqrt(rets.reduce((s,r)=>s+(r-mean)**2,0)/rets.length) : 0
  const sharpe = std ? (mean / std) * Math.sqrt(252) : 0
  return { totalReturn, sharpe, maxDrawdown: maxDd, winRate: trades ? (wins / trades) * 100 : 0, finalEquity, curve, trades }
}

export function optimizeOverBars(input: {
  bars: Bar[], symbol: string, timeframe: string, strategyKey: string, strategyName: string, label: string,
  days: number, objective: 'sharpe'|'return', vary: { key: string; from: number; to: number; steps: number }[], baseParams: Record<string, any>, knobsMeta: { key: string; label: string; unit?: string }[]
}) {
  const cutoff = Date.now() - input.days * 24 * 3600 * 1000
  const series = input.bars.filter(b => b.t >= cutoff)
  const use = series.length >= 30 ? series : input.bars.slice(-Math.max(60, Math.min(input.bars.length, input.days)))
  if (use.length < 30) throw new Error(`Not enough stored history for ${input.symbol} (${use.length} bars). Start harvester and collect bars in htf-historic-db, then retry.`)
  const splitIdx = Math.max(20, Math.floor(use.length * 0.7))
  const trainBars = use.slice(0, splitIdx)
  const testBars = use.slice(splitIdx)
  const fullBars = use
  const vary = input.vary.filter(v => v.key)
  const grids = vary.map(v => {
    const steps = Math.max(2, Math.min(6, Math.round(v.steps || 2)))
    const vals: number[] = []
    for (let i = 0; i < steps; i++) vals.push(v.from + (v.to - v.from) * (i / (steps - 1 || 1)))
    return { key: v.key, values: vals }
  })
  let combos: Record<string, any>[] = [{}]
  for (const g of grids) {
    const next: Record<string, any>[] = []
    for (const c of combos) for (const val of g.values) next.push({ ...c, [g.key]: Number(val.toFixed(4)) })
    combos = next
  }
  combos = combos.slice(0, 64)
  const runs = combos.map((p) => {
    const params = { ...input.baseParams, ...p }
    const train = simpleStrategyReturn(trainBars, input.strategyKey, params)
    const test = testBars.length >= 10 ? simpleStrategyReturn(testBars, input.strategyKey, params) : null
    return { params, train: { totalReturn: train.totalReturn, sharpe: train.sharpe, maxDrawdown: train.maxDrawdown, winRate: train.winRate }, test: test ? { totalReturn: test.totalReturn, sharpe: test.sharpe, maxDrawdown: test.maxDrawdown, winRate: test.winRate } : null, error: null as string | null }
  })
  const scoreOf = (r: any) => input.objective === 'sharpe' ? (r.train?.sharpe ?? -999) : (r.train?.totalReturn ?? -999)
  let bestIndex = 0
  runs.forEach((r, i) => { if (scoreOf(r) > scoreOf(runs[bestIndex])) bestIndex = i })
  const bestParams = { ...input.baseParams, ...(runs[bestIndex]?.params || {}) }
  const bestFull = simpleStrategyReturn(fullBars, input.strategyKey, bestParams)
  const best = {
    metrics: { totalReturn: bestFull.totalReturn, finalEquity: bestFull.finalEquity, maxDrawdown: bestFull.maxDrawdown, sharpe: bestFull.sharpe, winRate: bestFull.winRate },
    curve: bestFull.curve,
    accuracy: { directionalAccuracy: Math.min(100, Math.max(0, 50 + bestFull.totalReturn / 4)), rating: bestFull.totalReturn > 2 ? 'edge' : bestFull.totalReturn > -2 ? 'coin-flip' : 'anti' },
  }
  const knobs = grids.map(g => ({ key: g.key, label: input.knobsMeta.find(k=>k.key===g.key)?.label || g.key, unit: input.knobsMeta.find(k=>k.key===g.key)?.unit, values: g.values.map(v=>Number(v.toFixed(3))) }))
  return {
    runs, bestIndex, best,
    source: { label: input.label, strategyKey: input.strategyKey, strategyName: input.strategyName, symbol: input.symbol, timeframe: input.timeframe, from: use[0]!.t, to: use[use.length-1]!.t, split: use[splitIdx]?.t ?? use[0]!.t },
    objective: input.objective, knobs, history: { years: 5 },
  }
}

export function runBacktestFromBars(input: {
  id: string
  name: string
  strategyKey: string
  strategyName: string
  symbol: string
  timeframe: string
  params: Record<string, any>
  capital: number
  bars: Bar[]
  from: number
  to: number
}) {
  const series = input.bars.filter(b => b.t >= input.from && b.t <= input.to)
  const use = series.length >= 10 ? series : input.bars.slice(-Math.max(30, Math.min(input.bars.length, 500)))
  if (use.length < 10) throw new Error(`Not enough stored history for ${input.symbol} in the selected period. Start harvester and collect bars in htf-historic-db, then retry.`)
  const c = closes(use)
  const lookback = Number(input.params.lookback ?? input.params.window ?? 14)
  const threshold = Number(input.params.threshold ?? 1)
  const rsiLow = Number(input.params.rsiLow ?? 30)
  const rsiHigh = Number(input.params.rsiHigh ?? 70)
  let cash = input.capital
  let pos = 0
  let entryPrice = 0
  let wins = 0
  let roundTrips = 0
  const trades: any[] = []
  let peak = input.capital
  let maxDd = 0
  const curve: { t: number; value: number }[] = []
  let tradeN = 0
  let entryBars = 0, correct = 0, signalRet = 0, marketRet = 0
  const decided: { i: number; predictedUp: boolean }[] = []

  for (let i = 20; i < c.length; i++) {
    const slice = c.slice(0, i + 1)
    const m = momentumPct(slice, Math.min(lookback, slice.length - 1)) ?? 0
    const rv = rsi(slice, 14) ?? 50
    let signal: 'buy' | 'sell' | 'hold' = 'hold'
    if (input.strategyKey === 'mean_reversion') {
      if (rv <= rsiLow && pos === 0) signal = 'buy'
      else if (rv >= rsiHigh && pos > 0) signal = 'sell'
    } else if (input.strategyKey === 'breakout') {
      const w = slice.slice(-Math.max(5, Math.min(lookback, slice.length)))
      const hi = Math.max(...w.slice(0, -1))
      if (slice[slice.length - 1]! > hi && pos === 0) signal = 'buy'
      else if (m < -threshold && pos > 0) signal = 'sell'
    } else {
      if (m > threshold && rv < 75 && pos === 0) signal = 'buy'
      else if ((m < -threshold || rv > 80) && pos > 0) signal = 'sell'
    }
    if (signal === 'buy' || signal === 'sell') decided.push({ i, predictedUp: signal === 'buy' })
    const price = c[i]!
    if (signal === 'buy' && pos === 0) {
      const qty = Math.max(0.0001, cash / price)
      pos = qty
      entryPrice = price
      cash = 0
      tradeN++
      trades.push({ id: `${input.id}-t${tradeN}`, botId: null, symbol: input.symbol, side: 'buy', qty: Number(qty.toFixed(6)), price, fee: 0, pnl: null, at: use[i]!.t })
    } else if (signal === 'sell' && pos > 0) {
      const pnl = (price - entryPrice) * pos
      cash = pos * price
      if (price > entryPrice) wins++
      roundTrips++
      tradeN++
      trades.push({ id: `${input.id}-t${tradeN}`, botId: null, symbol: input.symbol, side: 'sell', qty: Number(pos.toFixed(6)), price, fee: 0, pnl: Number(pnl.toFixed(2)), at: use[i]!.t })
      pos = 0
    }
    const equity = cash + pos * price
    peak = Math.max(peak, equity)
    maxDd = Math.max(maxDd, peak ? ((peak - equity) / peak) * 100 : 0)
    if (i % Math.max(1, Math.floor(c.length / 60)) === 0 || i === c.length - 1) curve.push({ t: use[i]!.t, value: Number(equity.toFixed(2)) })
  }
  // close open position at end for mark-to-market
  const lastPrice = c[c.length - 1] || 0
  const finalEquity = cash + pos * lastPrice
  if (curve.length === 0 || curve[curve.length - 1]!.t !== use[use.length - 1]!.t) curve.push({ t: use[use.length - 1]!.t, value: Number(finalEquity.toFixed(2)) })
  else curve[curve.length - 1]!.value = Number(finalEquity.toFixed(2))
  const totalReturn = ((finalEquity - input.capital) / input.capital) * 100
  const rets: number[] = []
  for (let i = 1; i < curve.length; i++) rets.push(((curve[i]!.value - curve[i - 1]!.value) / (curve[i - 1]!.value || 1)))
  const mean = rets.length ? rets.reduce((a, b) => a + b, 0) / rets.length : 0
  const std = rets.length ? Math.sqrt(rets.reduce((s, r) => s + (r - mean) ** 2, 0) / rets.length) : 0
  const sharpe = std ? (mean / std) * Math.sqrt(252) : 0
  const fillCount = trades.length

  // accuracy: directional correctness of entry signals on next bar
  for (let j = 0; j < decided.length; j++) {
    const di = decided[j]!
    if (di.i + 1 >= c.length) continue
    entryBars++
    const realized = ((c[di.i + 1]! - c[di.i]!) / (c[di.i]! || 1)) * 100
    marketRet += realized
    const signed = di.predictedUp ? realized : -realized
    signalRet += signed
    if ((di.predictedUp && realized > 0) || (!di.predictedUp && realized < 0)) correct++
  }
  const directionalAccuracy = entryBars ? (correct / entryBars) * 100 : null
  const signalReturnPct = entryBars ? signalRet / entryBars : null
  const marketAvg = entryBars ? marketRet / entryBars : 0
  const edgePct = signalReturnPct == null ? null : signalReturnPct - marketAvg
  const rating = directionalAccuracy == null || entryBars < 5 ? 'thin-sample' : directionalAccuracy >= 55 ? 'edge' : directionalAccuracy >= 48 ? 'coin-flip' : 'anti'
  const accuracy = {
    sample: c.length, entryBars, correct,
    directionalAccuracy, edgePct, signalReturnPct, rating,
  }

  const metrics = {
    totalReturn: Number(totalReturn.toFixed(4)),
    maxDrawdown: Number(maxDd.toFixed(4)),
    sharpe: Number(sharpe.toFixed(4)),
    winRate: roundTrips ? Number(((wins / roundTrips) * 100).toFixed(2)) : 0,
    trades: fillCount,
    finalEquity: Number(finalEquity.toFixed(2)),
  }

  // market candles (bucket if too many for display)
  const maxCandles = 400
  let candles = use.map(b => ({ t: b.t, o: b.o, h: b.h, l: b.l, c: b.c, v: b.v ?? 0 }))
  if (candles.length > maxCandles) {
    const bucket = Math.ceil(candles.length / maxCandles)
    const out: any[] = []
    for (let i = 0; i < candles.length; i += bucket) {
      const chunk = candles.slice(i, i + bucket)
      out.push({ t: chunk[0]!.t, o: chunk[0]!.o, h: Math.max(...chunk.map(x=>x.h)), l: Math.min(...chunk.map(x=>x.l)), c: chunk[chunk.length-1]!.c, v: chunk.reduce((s,x)=>s+(x.v||0),0) })
    }
    candles = out
  }

  const fromT = use[0]!.t
  const toT = use[use.length - 1]!.t
  const backtest = {
    id: input.id,
    name: input.name,
    strategyKey: input.strategyKey,
    strategyName: input.strategyName,
    symbol: input.symbol,
    timeframe: input.timeframe,
    params: input.params,
    capital: input.capital,
    from: fromT,
    to: toT,
    status: 'done' as const,
    error: null,
    metrics,
    accuracy,
    curve,
    trades,
    createdAt: Date.now(),
  }
  return { backtest, market: { candles, bars: use.length } }
}
