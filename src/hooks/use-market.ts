import { api } from "@/convex/_generated/api";
import { useEffect, useMemo, useState } from "react";
import { useQuery } from "convex/react";
import {
  TICK_INTERVAL_MS,
  changePct,
  currentPrice,
  momentumSignal,
  priceHistory,
  type SimSymbol,
} from "@/lib/market-sim";

/**
 * Live simulated quotes + history, synchronized to a wall-clock tick.
 * The seed comes from Convex so the walk is shared across tabs/browsers
 * while staying deterministic in code.
 */
export function useMarket() {
  const seed = useQuery(api.trades.getSeed) ?? 42;
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), TICK_INTERVAL_MS);
    return () => clearInterval(id);
  }, []);

  const symbols = useMemo(() => ["BTC/USD", "ETH/USD", "SOL/USD", "AVAX/USD"] as SimSymbol[], []);

  const quotes = useMemo(() => {
    return symbols.map((s) => ({
      symbol: s,
      price: currentPrice(s, seed),
      changePct: changePct(s, seed),
      history: priceHistory(s, seed),
      signal: momentumSignal(s, seed),
    }));
    // `now` is the tick clock; every derived value depends on it.
  }, [symbols, seed, now]);

  return { quotes, tick: now };
}

export type Quote = ReturnType<typeof useMarket>["quotes"][number];
