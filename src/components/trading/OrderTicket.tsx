import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useMarket, type Quote } from "@/hooks/use-market";
import { formatPct, formatUsd, PnlChip, Sparkline } from "@/lib/format";
import { cn } from "@/lib/utils";
import { api } from "@/convex/_generated/api";
import { useMutation } from "convex/react";
import { ArrowDownRight, ArrowUpRight, Zap } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

/** Manual order ticket: pick a market, choose long or short, set size, fire. */
export function OrderTicket() {
  const { quotes } = useMarket();
  const openTrade = useMutation(api.trades.openTrade);
  const [symbol, setSymbol] = useState("BTC/USD");
  const [size, setSize] = useState("0.25");
  const [submitting, setSubmitting] = useState(false);

  const quote = quotes.find((q) => q.symbol === symbol) ?? quotes[0];
  if (!quote) return null;

  const sizeNum = Number(size);
  const validSize = Number.isFinite(sizeNum) && sizeNum > 0;

  const submit = async (side: "long" | "short") => {
    if (!validSize) return;
    setSubmitting(true);
    try {
      await openTrade({
        symbol: quote.symbol,
        side,
        entryPrice: quote.price,
        size: sizeNum,
        source: "manual",
      });
      toast.success(`${side === "long" ? "Long" : "Short"} ${quote.symbol} opened at ${formatUsd(quote.price)}`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Failed to open trade");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Card className="glass glass-sheen glass-grain relative gap-4 overflow-hidden py-4">
      <CardHeader className="px-4 pb-0">
        <CardTitle className="flex items-center gap-2 text-base">
          <Zap className="size-4 text-primary" />
          Manual ticket
        </CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-3.5 px-4">
        <div className="grid grid-cols-2 gap-2">
          {quotes.map((q) => (
            <button
              key={q.symbol}
              type="button"
              onClick={() => setSymbol(q.symbol)}
              className={cn(
                "rounded-xl px-3 py-2 text-left transition-all",
                "border",
                q.symbol === symbol
                  ? "border-primary/60 bg-white/55 shadow-sm ring-1 ring-primary/25"
                  : "border-border/70 bg-white/30 hover:bg-white/45",
              )}
            >
              <div className="text-xs font-semibold">{q.symbol}</div>
              <div className="text-[11px] tabular-nums text-muted-foreground">{formatUsd(q.price)}</div>
            </button>
          ))}
        </div>

        <div className="rounded-xl border border-border/70 bg-white/30 px-3.5 py-3">
          <div className="flex items-baseline justify-between">
            <span className="text-xs text-muted-foreground">Live price</span>
            <PnlChip value={quote.changePct} />
          </div>
          <div className="mt-0.5 text-2xl font-bold tabular-nums tracking-tight">
            {formatUsd(quote.price)}
          </div>
          <Sparkline data={quote.history} className="mt-1 h-9" />
        </div>

        <div className="grid gap-1.5">
          <Label htmlFor="trade-size">Size ({symbol.split("/")[0]})</Label>
          <Input
            id="trade-size"
            type="number"
            min="0"
            step="any"
            value={size}
            onChange={(e) => setSize(e.target.value)}
            className="glass-input tabular-nums"
          />
        </div>

        <div className="grid grid-cols-2 gap-2.5">
          <Button
            className="gap-1.5 bg-bull text-white hover:bg-bull/85"
            disabled={!validSize || submitting}
            onClick={() => submit("long")}
          >
            <ArrowUpRight className="size-4" />
            Long
          </Button>
          <Button
            className="gap-1.5 bg-bear text-white hover:bg-bear/85"
            disabled={!validSize || submitting}
            onClick={() => submit("short")}
          >
            <ArrowDownRight className="size-4" />
            Short
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}
