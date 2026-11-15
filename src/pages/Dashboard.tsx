import { AuroraBackdrop, TopBar } from "@/components/AppShell";
import { BotPanel } from "@/components/trading/BotPanel";
import { KpiStrip } from "@/components/trading/KpiStrip";
import { MarketsCard } from "@/components/trading/MarketsCard";
import { OpenTradesTable } from "@/components/trading/OpenTradesTable";
import { OrderTicket } from "@/components/trading/OrderTicket";
import { Card, CardContent } from "@/components/ui/card";
import { api } from "@/convex/_generated/api";
import { useMarket } from "@/hooks/use-market";
import { formatSignedUsd, pnlColor } from "@/lib/format";
import { cn } from "@/lib/utils";
import { useMutation, useQuery } from "convex/react";
import { Scale } from "lucide-react";
import { useEffect, useRef } from "react";
import { toast } from "sonner";

/**
 * When a bot is running and has no open trade yet, open one from it after a
 * short delay. The timer keys off a stable id string (not quotes) so market
 * ticks don't reset it.
 */
function useBotSimulation() {
  const bots = useQuery(api.trades.listBots);
  const openTrade = useMutation(api.trades.openTrade);
  const { quotes } = useMarket();
  const quotesRef = useRef(quotes);
  quotesRef.current = quotes;
  const firedRef = useRef<Set<string>>(new Set());

  const eligibleKey = (bots ?? [])
    .filter((b) => b.status === "running" && !firedRef.current.has(b._id))
    .map((b) => b._id)
    .join(",");

  useEffect(() => {
    if (!eligibleKey || !bots) return;
    const timer = setTimeout(() => {
      for (const id of eligibleKey.split(",")) {
        if (firedRef.current.has(id)) continue;
        const bot = bots.find((b) => b._id === id);
        if (!bot) continue;
        firedRef.current.add(id);
        const quote = quotesRef.current.find((q) => q.symbol === bot.symbol);
        if (!quote) continue;
        const side = quote.signal > 0 ? "long" : "short";
        openTrade({
          symbol: bot.symbol,
          side,
          entryPrice: quote.price,
          size: 0.5,
          source: "bot",
          botId: bot._id,
        })
          .then(() => toast.success(`${bot.name} opened a ${side} in ${bot.symbol}`))
          .catch(() => undefined);
      }
    }, 4000);
    return () => clearTimeout(timer);
  }, [eligibleKey, bots, openTrade]);

  return null;
}

export default function Dashboard() {
  useBotSimulation();
  const { quotes } = useMarket();
  const curve = useQuery(api.trades.equityCurve, { limit: 30 });
  const bots = useQuery(api.trades.listBots);
  const trades = useQuery(api.trades.listOpenTrades, {
    prices: quotes.map((q) => ({ symbol: q.symbol, price: q.price })),
  });

  const unrealized = (trades ?? []).reduce((s, t) => s + t.unrealizedPnl, 0);
  const realized = curve?.totalRealized ?? 0;

  return (
    <div className="relative min-h-screen">
      <AuroraBackdrop />
      <TopBar />
      <main className="mx-auto w-full max-w-7xl px-4 pb-16 pt-6 sm:px-6">
        <div className="mb-6 flex flex-col gap-1">
          <h1 className="text-2xl font-bold tracking-tight">Live trading</h1>
          <p className="text-sm text-muted-foreground">
            Simulated markets, real workflow — your positions update every 1.5s.
          </p>
        </div>

        <KpiStrip />

        <div className="mt-6 grid grid-cols-1 gap-4 lg:grid-cols-3">
          <div className="flex flex-col gap-4">
            <OrderTicket />
            <BotPanel />
          </div>
          <div className="flex flex-col gap-4 lg:col-span-2">
            <OpenTradesTable />
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <MarketsCard />
              <Card className="glass glass-sheen relative gap-3 overflow-hidden py-4">
                <div className="flex items-center gap-2 px-4">
                  <Scale className="size-4 text-primary" />
                  <h2 className="text-base font-semibold">Session</h2>
                </div>
                <CardContent className="flex flex-col gap-2 px-4">
                  <div className="glass-input flex items-center justify-between rounded-xl px-3.5 py-2.5">
                    <span className="text-sm text-muted-foreground">Running bots</span>
                    <span className="text-sm font-semibold tabular-nums">
                      {(bots ?? []).filter((b) => b.status === "running").length}
                    </span>
                  </div>
                  <div className="glass-input flex items-center justify-between rounded-xl px-3.5 py-2.5">
                    <span className="text-sm text-muted-foreground">Open positions</span>
                    <span className="text-sm font-semibold tabular-nums">{trades?.length ?? 0}</span>
                  </div>
                  <div className="glass-input flex items-center justify-between rounded-xl px-3.5 py-2.5">
                    <span className="text-sm text-muted-foreground">Total P&L</span>
                    <span
                      className={cn(
                        "text-sm font-semibold tabular-nums",
                        pnlColor(realized + unrealized),
                      )}
                    >
                      {formatSignedUsd(realized + unrealized)}
                    </span>
                  </div>
                </CardContent>
              </Card>
            </div>
          </div>
        </div>
      </main>
    </div>
  );
}
