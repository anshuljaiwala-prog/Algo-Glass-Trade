import { describe, it, expect } from 'vitest'
import { createScreenerState, processEvents, type ScreenerConfig, type ScreenerEvent } from '../core/screener'

const baseCfg: ScreenerConfig = {
  bucketCapacity: 2,
  refillPerSec: 1,
  minConfidence: 0.5,
  dedupWindowMs: 60_000,
  dedupThreshold: 0.8,
  maxQueue: 3,
}

const ev = (over: Partial<ScreenerEvent> & { id: string }): ScreenerEvent => ({
  id: over.id,
  text: over.text ?? 'Company reports earnings beat',
  source: over.source ?? 'wire',
  confidence: over.confidence ?? 0.9,
  impact: over.impact ?? 'MEDIUM',
  at: over.at ?? 1000,
  ticker: over.ticker ?? 'AAPL',
})

describe('screener', () => {
  it('rejects low confidence with reason', () => {
    const state = createScreenerState(1000, baseCfg)
    const res = processEvents([ev({ id: '1', confidence: 0.2 })], state, 1000, baseCfg)
    expect(res.accepted).toHaveLength(0)
    expect(res.rejected[0]?.reason).toBe('low_confidence')
  })

  it('enforces token bucket and refills over time', () => {
    const cfg = { ...baseCfg, bucketCapacity: 1, refillPerSec: 1 }
    const state = createScreenerState(1000, cfg)
    const res1 = processEvents([ev({ id: '1', at: 1000 }), ev({ id: '2', at: 1000, text: 'Different headline' })], state, 1000, cfg)
    expect(res1.accepted.map((e) => e.id)).toEqual(['1'])
    expect(res1.rejected.find((r) => r.event.id === '2')?.reason).toBe('token_bucket')
    const res2 = processEvents([ev({ id: '3', at: 2500, text: 'Another fresh headline' })], state, 2500, cfg)
    expect(res2.accepted.map((e) => e.id)).toEqual(['3'])
  })

  it('deduplicates semantically similar news within rolling window', () => {
    const state = createScreenerState(1000, baseCfg)
    const res = processEvents([
      ev({ id: '1', text: 'Apple earnings beat expectations', at: 1000 }),
      ev({ id: '2', text: 'Apple earnings beat expectations today', at: 2000 }),
    ], state, 2000, baseCfg)
    expect(res.accepted.map((e) => e.id)).toEqual(['1'])
    expect(res.rejected[0]?.reason).toBe('duplicate')
  })

  it('does not dedupe outside rolling window', () => {
    const cfg = { ...baseCfg, dedupWindowMs: 1000, bucketCapacity: 5 }
    const state = createScreenerState(0, cfg)
    processEvents([ev({ id: '1', text: 'Same story', at: 0 })], state, 0, cfg)
    const res = processEvents([ev({ id: '2', text: 'Same story', at: 5000 })], state, 5000, cfg)
    expect(res.accepted.map((e) => e.id)).toEqual(['2'])
  })

  it('applies backpressure when queue exceeds max', () => {
    const cfg = { ...baseCfg, bucketCapacity: 10, maxQueue: 2 }
    const state = createScreenerState(1000, cfg)
    const res = processEvents([
      ev({ id: '1', text: 'a' }),
      ev({ id: '2', text: 'b' }),
      ev({ id: '3', text: 'c' }),
    ], state, 1000, cfg)
    expect(res.rejected.some((r) => r.event.id === '1' && r.reason === 'backpressure')).toBe(true)
    expect(res.accepted.length + res.rejected.filter((r) => r.reason !== 'backpressure').length).toBe(2)
  })
})
