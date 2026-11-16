import { describe, it, expect } from 'vitest'
import { forwardChain, backwardUpdate, brierScore, DEFAULT_WEIGHTS, type MarketFact } from '../core/inference'
import type { DecayedPin } from '../core/decay'
import type { Bar } from '../core/tools'

const bars = (closes: number[]): Bar[] => closes.map((c, i) => ({ t: i, o: c, h: c + 1, l: c - 1, c, v: 100 }))

const pin = (sentiment: number, weight = 1): DecayedPin => ({
  id: String(Math.random()),
  ticker: 'AAPL',
  title: 'x',
  summary: 'x',
  source: 's',
  timestamp: 0,
  impactLevel: 'HIGH',
  sentiment,
  ageMs: 0,
  weight,
  effectiveSentiment: sentiment * weight,
  confidence: 1,
})

describe('inference', () => {
  it('forward chaining produces proposals and verdict from facts', () => {
    const market: MarketFact = { symbol: 'AAPL', bars: bars([100,101,102,103,104,105,106]), ownershipBias: 0.4 }
    const res = forwardChain(market, [pin(0.6)], DEFAULT_WEIGHTS, 0.1)
    expect(res.proposals.map((p) => p.agent)).toEqual(expect.arrayContaining(['ownership', 'anomaly', 'news', 'move']))
    expect(res.proposals.every((p) => typeof p.conviction === 'number')).toBe(true)
    expect(res.verdict).toBeTruthy()
    expect(res.prediction.probability).toBeGreaterThan(0)
    expect(res.prediction.probability).toBeLessThan(1)
  })

  it('backward chaining updates calibration/weights from outcomes', () => {
    const updated = backwardUpdate(DEFAULT_WEIGHTS, { predictedUpProb: 0.8, realizedReturnPct: 2, contributing: ['move', 'news'] })
    expect(updated.samples).toBe(1)
    expect(brierScore(updated)).not.toBeNull()
    expect(updated.move).toBeGreaterThanOrEqual(0.2)
    const wrong = backwardUpdate(DEFAULT_WEIGHTS, { predictedUpProb: 0.9, realizedReturnPct: -3, contributing: ['move'] })
    expect(brierScore(wrong)).toBeGreaterThan(0)
  })
})
