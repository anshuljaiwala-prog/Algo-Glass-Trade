import { describe, it, expect } from 'vitest'
import { rsi, momentumPct, detectAnomaly, predictNextMove, defaultToolbox, type Bar } from '../core/tools'

const bars = (closes: number[], vols?: number[]): Bar[] =>
  closes.map((c, i) => ({ t: i * 60000, o: c, h: c + 0.5, l: c - 0.5, c, v: vols?.[i] ?? 100 }))

describe('tools', () => {
  it('computes rsi and momentum', () => {
    const closes = [10, 11, 12, 13, 14, 15, 16]
    expect(momentumPct(closes, 3)).toBeCloseTo(((16 - 13) / 13) * 100, 5)
    const r = rsi([44,44.34,44.09,43.61,44.33,44.83,45.10,45.42,45.84,46.08,45.89,46.03,45.61,46.28,46.28], 14)
    expect(r).not.toBeNull()
    expect(r!).toBeGreaterThan(0)
    expect(r!).toBeLessThan(100)
  })

  it('detects crash/boom/liquidity/normal anomalies', () => {
    const flat = detectAnomaly(bars([100,100,100,100,100,100,100,100,100,100,100], Array(11).fill(100)))
    expect(flat.signal).toBe('NORMAL_VARIATION')
    const crash = detectAnomaly(bars([100,100,100,100,100,99,97,95,92,90,88], [100,100,100,100,100,120,140,160,180,200,220]))
    expect(crash.signal).toBe('CRASH_TRIGGER')
    const boom = detectAnomaly(bars([100,100,100,100,100,101,103,105,108,110,112], [100,100,100,100,100,120,140,160,180,200,220]))
    expect(boom.signal).toBe('BOOM_TRIGGER')
    const vacuum = detectAnomaly(bars([100,100,100,100,100,99,97,95,92,90,88], [100,100,100,100,100,60,50,40,30,20,20]))
    expect(vacuum.signal).toBe('LIQUIDITY_VACUUM')
  })

  it('predicts next move with probability and rationale', () => {
    const up = predictNextMove(bars([100,101,102,103,104,105,106]), 0.5, 0.3)
    expect(up.probability).toBeGreaterThan(0.5)
    expect(up.move.length).toBeGreaterThan(0)
  })

  it('exposes default toolbox contracts', () => {
    const tb = defaultToolbox()
    expect(tb.map((t) => t.key)).toEqual(expect.arrayContaining(['rsi', 'momentum', 'anomaly', 'predict']))
    const out = tb.find((t) => t.key === 'rsi')!.run({ bars: bars([1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16]) }) as any
    expect(typeof out.rsi === 'number' || out.rsi === null).toBe(true)
  })
})
