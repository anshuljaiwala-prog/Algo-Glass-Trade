import { Card, CardContent } from "@/components/ui/card";
import { useMarket, type Quote } from "@/hooks/use-market";
import { formatPct, formatUsd, PnlChip, Sparkline } from "@/lib/format";
import { cn } from "@/lib/utils";
import { Activity } from "lucide-react";

/** Watchlist of all simulated markets with live prices and sparklines. */
export function MarketsCard() {
  const { quotes } = useMarket();

  return (
    <Card className="glass glass-sheen glass-grain relative gap-3 overflow-hidden py-4">
      <div className="flex items-center gap-2 px-4">
        <Activity className="size-4 text-primary" />
        <h2 className="text-base font-semibold">Markets</h2>
      </div>
      <CardContent className="flex flex-col gap-2 px-4">
        {quotes.map((q: Quote) => (
          <div
            key={q.symbol}
            className="glass-input flex items-center gap-3 rounded-xl px-3.5 py-2.5"
          >
            <div className="min-w-0 flex-1">
              <div className="text-sm font-semibold">{q.symbol}</div>
              <div className="text-xs tabular-nums text-muted-foreground">
                {formatUsd(q.price)}
              </div>
            </div>
            <div className="w-24 shrink-0">
              <Sparkline data={q.history} />
            </div>
            <PnlChip value={q.changePct} text={formatPct(q.changePct, true)} className="w-20 justify-center" />
          </div>
        ))}
      </CardContent>
    </Card>
  );
}
