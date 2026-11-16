export type ImpactLevel = 'LOW' | 'MEDIUM' | 'HIGH' | 'CRITICAL'

export interface ScreenerEvent {
  id: string
  text: string
  source: string
  confidence: number
  impact: ImpactLevel
  at: number
  ticker?: string
}

export type ScreenerReason =
  | 'token_bucket'
  | 'low_confidence'
  | 'duplicate'
  | 'backpressure'

export interface ScreenerResult {
  accepted: ScreenerEvent[]
  rejected: { event: ScreenerEvent; reason: ScreenerReason }[]
  bucket: TokenBucketState
}

export interface TokenBucketState {
  tokens: number
  capacity: number
  refillPerSec: number
  lastRefillAt: number
}

export interface ScreenerConfig {
  bucketCapacity: number
  refillPerSec: number
  minConfidence: number
  dedupWindowMs: number
  dedupThreshold: number
  maxQueue: number
}

export interface ScreenerState {
  bucket: TokenBucketState
  seen: { key: string; text: string; at: number }[]
  queue: ScreenerEvent[]
}

export function createScreenerState(now: number, cfg: ScreenerConfig): ScreenerState {
  return {
    bucket: { tokens: cfg.bucketCapacity, capacity: cfg.bucketCapacity, refillPerSec: cfg.refillPerSec, lastRefillAt: now },
    seen: [],
    queue: [],
  }
}

function refill(bucket: TokenBucketState, now: number): TokenBucketState {
  if (now <= bucket.lastRefillAt) return { ...bucket, lastRefillAt: now }
  const elapsed = (now - bucket.lastRefillAt) / 1000
  const tokens = Math.min(bucket.capacity, bucket.tokens + elapsed * bucket.refillPerSec)
  return { ...bucket, tokens, lastRefillAt: now }
}

export function normalizeText(text: string): string[] {
  return text
    .toLowerCase()
    .replace(/[^a-z0-9\s]/g, ' ')
    .split(/\s+/)
    .filter((t) => t.length > 1)
}

export function jaccard(a: string[], b: string[]): number {
  if (a.length === 0 && b.length === 0) return 1
  const sa = new Set(a)
  const sb = new Set(b)
  let inter = 0
  for (const t of sa) if (sb.has(t)) inter++
  const union = sa.size + sb.size - inter
  return union === 0 ? 0 : inter / union
}

export function isDuplicate(
  event: ScreenerEvent,
  seen: ScreenerState['seen'],
  now: number,
  cfg: ScreenerConfig,
): boolean {
  const tokens = normalizeText(`${event.text} ${event.ticker ?? ''}`)
  for (const prev of seen) {
    if (now - prev.at > cfg.dedupWindowMs) continue
    const sim = jaccard(tokens, normalizeText(prev.text))
    if (sim >= cfg.dedupThreshold) return true
  }
  return false
}

export function processEvents(
  events: ScreenerEvent[],
  state: ScreenerState,
  now: number,
  cfg: ScreenerConfig,
): ScreenerResult {
  const accepted: ScreenerEvent[] = []
  const rejected: ScreenerResult['rejected'] = []
  // drop expired dedup records
  state.seen = state.seen.filter((s) => now - s.at <= cfg.dedupWindowMs)
  state.bucket = refill(state.bucket, now)

  // enqueue then apply backpressure (keep newest within cap)
  state.queue.push(...events)
  while (state.queue.length > cfg.maxQueue) {
    const dropped = state.queue.shift()!
    rejected.push({ event: dropped, reason: 'backpressure' })
  }

  const queue = state.queue.splice(0, state.queue.length)
  for (const event of queue) {
    if (event.confidence < cfg.minConfidence) {
      rejected.push({ event, reason: 'low_confidence' })
      continue
    }
    if (isDuplicate(event, state.seen, now, cfg)) {
      rejected.push({ event, reason: 'duplicate' })
      continue
    }
    state.bucket = refill(state.bucket, now)
    if (state.bucket.tokens < 1) {
      rejected.push({ event, reason: 'token_bucket' })
      continue
    }
    state.bucket.tokens -= 1
    state.seen.push({ key: event.id, text: `${event.text} ${event.ticker ?? ''}`, at: event.at || now })
    accepted.push(event)
  }

  return { accepted, rejected, bucket: { ...state.bucket } }
}
