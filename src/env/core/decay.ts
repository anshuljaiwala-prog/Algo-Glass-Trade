export type ImpactLevel = 'LOW' | 'MEDIUM' | 'HIGH' | 'CRITICAL'

export interface Pin {
  id: string
  ticker: string
  title: string
  summary: string
  source: string
  timestamp: number
  impactLevel: ImpactLevel
  sentiment: number // -1..1
  confidence?: number
}

export interface DecayedPin extends Pin {
  ageMs: number
  weight: number
  effectiveSentiment: number
}

export interface DecayConfig {
  routineHalfLifeMs: number
  criticalHalfLifeMs: number
  minWeight: number
}

export const DEFAULT_DECAY_CONFIG: DecayConfig = {
  routineHalfLifeMs: 30 * 60 * 1000, // 30m routine fast
  criticalHalfLifeMs: 36 * 60 * 60 * 1000, // 36h within 24-48h
  minWeight: 0.01,
}

export function halfLifeFor(level: ImpactLevel, cfg: DecayConfig = DEFAULT_DECAY_CONFIG): number {
  return level === 'CRITICAL' ? cfg.criticalHalfLifeMs : cfg.routineHalfLifeMs
}

export function decayWeight(ageMs: number, halfLifeMs: number): number {
  if (ageMs <= 0) return 1
  if (halfLifeMs <= 0) return 0
  return Math.pow(0.5, ageMs / halfLifeMs)
}

export function decayPins(pins: Pin[], now: number, cfg: DecayConfig = DEFAULT_DECAY_CONFIG): DecayedPin[] {
  return pins.map((pin) => {
    const ageMs = Math.max(0, now - pin.timestamp)
    const hl = halfLifeFor(pin.impactLevel, cfg)
    const weight = decayWeight(ageMs, hl)
    const effectiveSentiment = pin.sentiment * weight
    return { ...pin, ageMs, weight, effectiveSentiment }
  })
}

export function aggregateSentiment(decayed: DecayedPin[], cfg: DecayConfig = DEFAULT_DECAY_CONFIG): number {
  const active = decayed.filter((p) => p.weight >= cfg.minWeight)
  if (active.length === 0) return 0
  const totalW = active.reduce((s, p) => s + p.weight, 0)
  if (totalW === 0) return 0
  return active.reduce((s, p) => s + p.sentiment * p.weight, 0) / totalW
}
