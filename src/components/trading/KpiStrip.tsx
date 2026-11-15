import { Card, CardContent } from "@/components/ui/card";
import { useMarket } from "@/hooks/use-market";
import { api } from "@/convex/_generated/api";
import { formatSignedUsd, formatUsd, pnlColor, Sparkline } from "@/lib/format";
import { cn } from "@/lib/utils";
import { useQuery } from "convex/react";
import { BarChart3, Wallet } from "lucide-react";
import { useMemo } from "react";

/** Top strip: account value, total unrealized P&L, realized P&L, equity curve. */
export function KpiStrip() {
  const { quotes } = useMarket();
  const curve = useQuery(api.trades.equityCurve, { limit: 30 });
  const trades = useQuery(api.trades.listOpenTrades, {
    prices: quotes.map((q) => ({ symbol: q.symbol, price: q.price })),
  });

  const { totalUnrealized, totalSize } = useMemo(() => {
    if (!trades) return { totalUnrealized: 0, totalSize: 0 };
    return {
      totalUnrealized: trades.reduce((s, t) => s + t.unrealizedPnl, 0),
      totalSize: trades.reduce((s, t) => s + t.entryPrice * t.size, 0),
    };
  }, [trades]);

  const realized = curve?.totalRealized ?? 0;
  const equity = 25000 + realized + totalUnrealized;
  const curvePoints = (curve?.points ?? []).map((p) => p.realizedPnl);
  // Pad so the sparkline still renders with few closed trades.
  const curveData = [0, ...curvePoints, 0].length > 2 ? [0, ...curvePoints, 0] : [0, 1, 0];

  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <Card className="glass glass-sheen relative gap-2 overflow-hidden py-4">
        <CardContent className="flex flex-col gap-2 px-4">
          <div className="flex items-center gap-2 text-xs text-muted-foreground">
            <Wallet className="size-3.5" /> Account equity
          </div>
          <div className="text-2xl font-bold tabular-nums tracking-tight">
            {formatUsd(equity)}
          </div>
          <div className="text-[11px] text-muted-foreground">
            Paper account · live simulation
          </div>
        </CardContent>
      </Card>

      <Card className="glass glass-sheen relative gap-2 overflow-hidden py-4">
        <CardContent className="flex flex-col gap-2 px-4">
          <div className="flex items-center gap-2 text-xs text-muted-foreground">
            <BarChart3 className="size-3.5" /> Unrealized P&L
          </div>
          <div className={cn("text-2xl font-bold tabular-nums tracking-tight", pnlColor(totalUnrealized))}>
            {formatSignedUsd(totalUnrealized)}
          </div>
          <div className="text-[11px] text-muted-foreground">
            Across {trades?.length ?? 0} open position{trades?.length === 1 ? "" : "s"}
          </div>
        </CardContent>
      </Card>

      <Card className="glass glass-sheen relative gap-2 overflow-hidden py-4">
        <CardContent className="flex flex-col gap-2 px-4">
          <div className="flex items-center gap-2 text-xs text-muted-foreground">
            <BarChart3 className="size-3.5" /> Realized P&L
          </div>
          <div className={cn("text-2xl font-bold tabular-nums tracking-tight", pnlColor(realized))}>
            {formatSignedUsd(realized)}
          </div>
          <div className="text-[11px] text-muted-foreground">
            Last {curve?.points.length ?? 0} closed trade{(curve?.points.length ?? 0) === 1 ? "" : "s"}
          </div>
        </CardContent>
      </Card>

      <Card className="glass glass-sheen relative gap-2 overflow-hidden py-4">
        <CardContent className="flex flex-col justify-between gap-2 px-4">
          <div className="flex items-center gap-2 text-xs text-muted-foreground">
            <BarChart3 className="size-3.5" /> Realized P&L curve
          </div>
          <Sparkline data={curveData} className="h-10" strokeWidth={2} />
        </CardContent>
      </Card>
    </div>
  );
}
