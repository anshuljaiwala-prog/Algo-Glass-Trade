import type { Bar } from './tools'
import { detectAnomaly, predictNextMove, rsi, momentumPct } from './tools'
import type { DecayedPin } from './decay'
import { aggregateSentiment } from './decay'

export interface MarketFact {
  symbol: string
  bars: Bar[]
  ownershipBias?: number
}

export interface ForwardProposal {
  agent: 'ownership' | 'anomaly' | 'news' | 'move'
  bias: number
  conviction: number
  rationale: string
  facts: string[]
  factIds: string[]
}

export interface ForwardVerdict {
  winner: ForwardProposal['agent'] | null
  bias: number
  conviction: number
  rationale: string
  threshold: number
}

export interface ForwardResult {
  proposals: ForwardProposal[]
  verdict: ForwardVerdict
  prediction: { move: string; probability: number; rationale: string }
}

export interface LearnedWeights {
  ownership: number
  anomaly: number
  news: number
  move: number
  samples: number
  brierSum: number
}

export const DEFAULT_WEIGHTS: LearnedWeights = {
  ownership: 1,
  anomaly: 1,
  news: 1,
  move: 1,
  samples: 0,
  brierSum: 0,
}

export function forwardChain(
  market: MarketFact,
  pins: DecayedPin[],
  weights: LearnedWeights = DEFAULT_WEIGHTS,
  threshold = 0.4,
): ForwardResult {
  const closes = market.bars.map((b) => b.c)
  const mom = momentumPct(closes, Math.min(5, Math.max(1, closes.length - 1))) ?? 0
  const r = rsi(closes, 14) ?? 50
  const anomaly = detectAnomaly(market.bars)
  const sentiment = aggregateSentiment(pins)
  const ownershipBias = market.ownershipBias ?? 0

  const proposals: ForwardProposal[] = []

  const ownBias = Math.max(-1, Math.min(1, ownershipBias))
  proposals.push({
    agent: 'ownership',
    bias: ownBias,
    conviction: Math.min(1, Math.abs(ownBias) * (0.5 + 0.5 * weights.ownership / Math.max(1, weights.move))),
    rationale: `ownership bias ${ownBias.toFixed(2)}`,
    facts: [`ownershipBias=${ownBias.toFixed(2)}`],
    factIds: ['ownership:bias'],
  })

  const anBias = anomaly.signal === 'CRASH_TRIGGER' ? -0.8 : anomaly.signal === 'BOOM_TRIGGER' ? 0.8 : anomaly.signal === 'LIQUIDITY_VACUUM' ? -0.2 : 0
  proposals.push({
    agent: 'anomaly',
    bias: anBias,
    conviction: Math.min(1, (anBias === 0 ? 0.1 : 0.4 + Math.min(0.6, anomaly.score / 10)) * (weights.anomaly / Math.max(1, (weights.ownership + weights.news + weights.move) / 3))),
    rationale: anomaly.details,
    facts: [`signal=${anomaly.signal}`, `score=${anomaly.score.toFixed(2)}`],
    factIds: ['anomaly:signal'],
  })

  const newsBias = Math.max(-1, Math.min(1, sentiment))
  proposals.push({
    agent: 'news',
    bias: newsBias,
    conviction: Math.min(1, Math.abs(newsBias) * (0.4 + Math.min(0.6, pins.length / 10)) * (weights.news / Math.max(1, (weights.ownership + weights.anomaly + weights.move) / 3))),
    rationale: `aggregated sentiment ${sentiment.toFixed(2)} from ${pins.length} pins`,
    facts: [`sentiment=${sentiment.toFixed(2)}`, `pins=${pins.length}`],
    factIds: ['news:sentiment'],
  })

  const prediction = predictNextMove(market.bars, sentiment, ownershipBias)
  const moveBias = prediction.move.includes('upward') ? 0.6 : prediction.move.includes('downward') ? -0.6 : 0
  proposals.push({
    agent: 'move',
    bias: moveBias,
    conviction: Math.min(1, Math.abs(prediction.probability - 0.5) * 2 * (weights.move / Math.max(1, (weights.ownership + weights.anomaly + weights.news) / 3))),
    rationale: prediction.rationale,
    facts: [`prob=${prediction.probability.toFixed(2)}`, `rsi=${r.toFixed(1)}`, `mom=${mom.toFixed(2)}`],
    factIds: ['move:prediction'],
  })

  const eligible = proposals.filter((p) => p.conviction >= threshold && p.bias !== 0)
  eligible.sort((a, b) => b.conviction - a.conviction || Math.abs(b.bias) - Math.abs(a.bias))
  const winner = eligible[0] ?? null
  const verdict: ForwardVerdict = winner
    ? { winner: winner.agent, bias: winner.bias, conviction: winner.conviction, rationale: `${winner.agent} leads: ${winner.rationale}`, threshold }
    : { winner: null, bias: 0, conviction: 0, rationale: 'no proposal cleared threshold', threshold }

  return { proposals, verdict, prediction }
}

export interface Outcome {
  predictedUpProb: number
  realizedReturnPct: number
  contributing: ForwardProposal['agent'][]
}

export function backwardUpdate(weights: LearnedWeights, outcome: Outcome): LearnedWeights {
  const up = outcome.realizedReturnPct > 0 ? 1 : 0
  const err = (outcome.predictedUpProb - up) ** 2
  const next = { ...weights, samples: weights.samples + 1, brierSum: weights.brierSum + err }
  const correctUp = outcome.realizedReturnPct >= 0
  for (const agent of outcome.contributing) {
    // nudge weight toward agents that aligned with realized move
    const aligned =
      (agent === 'news' || agent === 'ownership' || agent === 'move' || agent === 'anomaly') &&
      ((correctUp && outcome.predictedUpProb >= 0.5) || (!correctUp && outcome.predictedUpProb < 0.5))
    const delta = aligned ? 0.05 : -0.03
    next[agent] = Math.max(0.2, Math.min(3, next[agent] + delta))
  }
  return next
}

export function brierScore(weights: LearnedWeights): number | null {
  return weights.samples > 0 ? weights.brierSum / weights.samples : null
}
