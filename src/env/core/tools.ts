export interface Bar {
  t: number
  o: number
  h: number
  l: number
  c: number
  v?: number
}

export interface ToolContext {
  bars: Bar[]
  facts?: Record<string, unknown>
}

export interface AnomalyResult {
  signal: 'CRASH_TRIGGER' | 'BOOM_TRIGGER' | 'LIQUIDITY_VACUUM' | 'NORMAL_VARIATION'
  score: number
  details: string
}

export function sma(values: number[], n: number): number | null {
  if (n <= 0 || values.length < n) return null
  const slice = values.slice(values.length - n)
  return slice.reduce((a, b) => a + b, 0) / n
}

export function rsi(closes: number[], period = 14): number | null {
  if (closes.length < period + 1) return null
  let gains = 0
  let losses = 0
  for (let i = closes.length - period; i < closes.length; i++) {
    const diff = closes[i]! - closes[i - 1]!
    if (diff >= 0) gains += diff
    else losses -= diff
  }
  if (losses === 0) return 100
  const rs = gains / losses
  return 100 - 100 / (1 + rs)
}

export function momentumPct(closes: number[], n = 5): number | null {
  if (closes.length < n + 1) return null
  const prev = closes[closes.length - 1 - n]!
  const last = closes[closes.length - 1]!
  if (prev === 0) return null
  return ((last - prev) / prev) * 100
}

export function detectAnomaly(bars: Bar[]): AnomalyResult {
  if (bars.length < 10) return { signal: 'NORMAL_VARIATION', score: 0, details: 'insufficient data' }
  const closes = bars.map((b) => b.c)
  const vols = bars.map((b) => b.v ?? 0)
  const mom = momentumPct(closes, Math.min(5, closes.length - 1)) ?? 0
  const volNow = vols[vols.length - 1] ?? 0
  const volAvg = sma(vols, Math.min(10, vols.length)) ?? volNow
  const volSpike = volAvg > 0 ? volNow / volAvg : 1
  const priceShock = Math.abs(mom)
  if (priceShock > 5 && volSpike < 0.7) {
    return { signal: 'LIQUIDITY_VACUUM', score: priceShock, details: `price move ${mom.toFixed(2)}% on thin volume` }
  }
  if (mom <= -3 && volSpike >= 1.2) {
    return { signal: 'CRASH_TRIGGER', score: Math.abs(mom) * volSpike, details: `drop ${mom.toFixed(2)}% with volume spike ${volSpike.toFixed(2)}x` }
  }
  if (mom >= 3 && volSpike >= 1.2) {
    return { signal: 'BOOM_TRIGGER', score: mom * volSpike, details: `rise ${mom.toFixed(2)}% with volume spike ${volSpike.toFixed(2)}x` }
  }
  return { signal: 'NORMAL_VARIATION', score: priceShock, details: 'no dislocation' }
}

export function predictNextMove(bars: Bar[], sentiment: number, ownershipBias: number): { move: string; probability: number; rationale: string } {
  const closes = bars.map((b) => b.c)
  const mom = momentumPct(closes, Math.min(5, closes.length - 1)) ?? 0
  const r = rsi(closes, 14) ?? 50
  let score = 0
  score += Math.max(-1, Math.min(1, mom / 5)) * 0.4
  score += Math.max(-1, Math.min(1, sentiment)) * 0.3
  score += Math.max(-1, Math.min(1, ownershipBias)) * 0.2
  score += (r < 30 ? 0.1 : r > 70 ? -0.1 : 0)
  const pUp = Math.max(0.05, Math.min(0.95, 0.5 + score / 2))
  if (pUp >= 0.55) return { move: 'upward pressure / accumulation bias', probability: pUp, rationale: `mom ${mom.toFixed(2)}%, sentiment ${sentiment.toFixed(2)}, rsi ${r.toFixed(1)}` }
  if (pUp <= 0.45) return { move: 'downward pressure / distribution bias', probability: 1 - pUp, rationale: `mom ${mom.toFixed(2)}%, sentiment ${sentiment.toFixed(2)}, rsi ${r.toFixed(1)}` }
  return { move: 'range-bound / wait', probability: 0.5, rationale: `mixed signals mom ${mom.toFixed(2)}%, sentiment ${sentiment.toFixed(2)}` }
}

export interface ToolDef {
  key: string
  name: string
  run: (ctx: ToolContext) => unknown
}

export function defaultToolbox(): ToolDef[] {
  return [
    { key: 'rsi', name: 'RSI', run: (ctx) => ({ rsi: rsi(ctx.bars.map((b) => b.c), 14) }) },
    { key: 'momentum', name: 'Momentum', run: (ctx) => ({ momentumPct: momentumPct(ctx.bars.map((b) => b.c), 5) }) },
    { key: 'anomaly', name: 'Anomaly Detector', run: (ctx) => detectAnomaly(ctx.bars) },
    { key: 'predict', name: 'Move Predictor', run: (ctx) => predictNextMove(ctx.bars, Number(ctx.facts?.sentiment ?? 0), Number(ctx.facts?.ownershipBias ?? 0)) },
  ]
}
