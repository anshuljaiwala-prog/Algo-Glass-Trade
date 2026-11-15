/**
 * Lightweight client-side market simulation.
 *
 * Prices are deterministic O(1) functions of (symbol, seed, tick), so every
 * browser shows the same tape without walking history: a sum of slow sine
 * waves plus lightly-smoothed hashed jitter, mapped through exp() so prices
 * stay positive. The seed comes from Convex so the market is shared.
 */

export type SimSymbol = "BTC/USD" | "ETH/USD" | "SOL/USD" | "AVAX/USD";

export const SIM_SYMBOLS: SimSymbol[] = ["BTC/USD", "ETH/USD", "SOL/USD", "AVAX/USD"];

/** Base price and volatility per symbol (vol = exp coefficient scale). */
const UNIVERSE: Record<SimSymbol, { base: number; vol: number }> = {
  "BTC/USD": { base: 67420, vol: 0.0016 },
  "ETH/USD": { base: 3518, vol: 0.0021 },
  "SOL/USD": { base: 172.4, vol: 0.0032 },
  "AVAX/USD": { base: 38.9, vol: 0.0028 },
};

export function symbolUniverse(symbol: string) {
  return UNIVERSE[symbol as SimSymbol] ?? { base: 100, vol: 0.002 };
}

/** Deterministic hash of a string into a 32-bit uint. */
function hashString(str: string): number {
  let h = 2166136261;
  for (let i = 0; i < str.length; i++) {
    h ^= str.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

/** Mulberry32 PRNG — small, fast, and deterministic. */
function mulberry32(seed: number) {
  let a = seed >>> 0;
  return () => {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

export const TICK_INTERVAL_MS = 1500;
const HISTORY_LENGTH = 40;

/**
 * Smoothed hashed jitter for a tick: average of three consecutive per-tick
 * noise values keeps the path continuous while staying O(1).
 */
function jitter(h: number, tick: number): number {
  const r0 = mulberry32(h ^ tick)();
  const r1 = mulberry32(h ^ (tick - 1))();
  const r2 = mulberry32(h ^ (tick - 2))();
  return ((r0 + r1 + r2) / 3) * 2 - 1; // roughly [-1, 1], mean ~0
}

/** Price of `symbol` at absolute tick index `tick`. O(1), deterministic. */
function priceAt(symbol: SimSymbol, seed: number, tick: number): number {
  const { base, vol } = UNIVERSE[symbol];
  const h = hashString(symbol) ^ seed;
  // Slow trend + two faster waves give the path its wandering shape.
  const trend = Math.sin(tick / 97 + (h % 100) / 16) * 0.55;
  const wave1 = Math.sin(tick / 31 + (h % 53) / 8) * 0.3;
  const wave2 = Math.sin(tick / 13 + (h % 29) / 5) * 0.15;
  const noise = jitter(h, tick) * 0.9;
  const composite = (trend + wave1 + wave2) * 3.2 + noise;
  return base * Math.exp(vol * composite * 4);
}

/** Latest simulated quote for a symbol at a given wall-clock moment. */
export function currentPrice(symbol: SimSymbol, seed: number): number {
  const tick = Math.floor(Date.now() / TICK_INTERVAL_MS);
  return priceAt(symbol, seed, tick);
}

/** Recent price history (oldest → newest) for sparklines. */
export function priceHistory(
  symbol: SimSymbol,
  seed: number,
  length = HISTORY_LENGTH,
): number[] {
  const nowTick = Math.floor(Date.now() / TICK_INTERVAL_MS);
  const out: number[] = [];
  for (let i = length - 1; i >= 0; i--) {
    out.push(priceAt(symbol, seed, nowTick - i));
  }
  return out;
}

/** 24h-style change percentage derived from the walk (deterministic). */
export function changePct(symbol: SimSymbol, seed: number): number {
  const nowTick = Math.floor(Date.now() / TICK_INTERVAL_MS);
  const prev = priceAt(symbol, seed, nowTick - 96);
  const now = priceAt(symbol, seed, nowTick);
  return ((now - prev) / prev) * 100;
}

/** Simple momentum signal used to decide bot trade direction. */
export function momentumSignal(symbol: SimSymbol, seed: number): number {
  const nowTick = Math.floor(Date.now() / TICK_INTERVAL_MS);
  const prev = priceAt(symbol, seed, nowTick - 12);
  const now = priceAt(symbol, seed, nowTick);
  return ((now - prev) / prev) * 100;
}
