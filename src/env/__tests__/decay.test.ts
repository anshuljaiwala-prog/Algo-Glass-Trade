import { describe, it, expect } from 'vitest'
import { decayPins, aggregateSentiment, halfLifeFor, DEFAULT_DECAY_CONFIG, type Pin } from '../core/decay'

const pin = (over: Partial<Pin>): Pin => ({
  id: over.id ?? 'p1',
  ticker: over.ticker ?? 'AAPL',
  title: over.title ?? 't',
  summary: over.summary ?? 's',
  source: over.source ?? 'src',
  timestamp: over.timestamp ?? 0,
  impactLevel: over.impactLevel ?? 'MEDIUM',
  sentiment: over.sentiment ?? 1,
})

describe('pin decay', () => {
  it('uses longer half-life for CRITICAL than routine', () => {
    expect(halfLifeFor('CRITICAL')).toBeGreaterThan(halfLifeFor('LOW'))
    expect(halfLifeFor('CRITICAL')).toBeGreaterThanOrEqual(24 * 60 * 60 * 1000)
    expect(halfLifeFor('CRITICAL')).toBeLessThanOrEqual(48 * 60 * 60 * 1000)
  })

  it('decays weight over time (routine faster than critical)', () => {
    const now = 36 * 60 * 60 * 1000 // 36h
    const routine = decayPins([pin({ impactLevel: 'LOW', timestamp: 0 })], now)[0]!
    const critical = decayPins([pin({ impactLevel: 'CRITICAL', timestamp: 0 })], now)[0]!
    expect(routine.weight).toBeLessThan(critical.weight)
    expect(routine.weight).toBeLessThan(0.5)
    expect(critical.weight).toBeCloseTo(0.5, 1)
  })

  it('recalibrates sentiment by decayed weights', () => {
    const now = 60 * 60 * 1000
    const pins = [
      pin({ id: '1', sentiment: 1, impactLevel: 'HIGH', timestamp: now }), // fresh positive
      pin({ id: '2', sentiment: -1, impactLevel: 'LOW', timestamp: 0 }), // old negative, mostly decayed
    ]
    const decayed = decayPins(pins, now)
    const agg = aggregateSentiment(decayed, { ...DEFAULT_DECAY_CONFIG, minWeight: 0.001 })
    expect(agg).toBeGreaterThan(0)
  })

  it('returns zero sentiment when all decayed below threshold', () => {
    const now = 10 * 24 * 60 * 60 * 1000
    const decayed = decayPins([pin({ impactLevel: 'LOW', timestamp: 0 })], now)
    expect(aggregateSentiment(decayed, { ...DEFAULT_DECAY_CONFIG, minWeight: 0.5 })).toBe(0)
  })
})
