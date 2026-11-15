import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { useMarket } from "@/hooks/use-market";
import { formatSize, formatTime, formatUsd, PnlChip, pnlColor } from "@/lib/format";
import { cn } from "@/lib/utils";
import { useQuery, useMutation } from "convex/react";
import { api } from "@/convex/_generated/api";
import type { Id } from "@/convex/_generated/dataModel";
import { Bot, CircleDollarSign, Hand, Loader2, X } from "lucide-react";
import { toast } from "sonner";

/** Live table of the user's open positions with close buttons. */
export function OpenTradesTable() {
  const { quotes } = useMarket();
  const closeTrade = useMutation(api.trades.closeTrade);

  // Push current simulated prices into the server so P&L is computed live.
  const prices = quotes.map((q) => ({ symbol: q.symbol, price: q.price }));
  const trades = useQuery(api.trades.listOpenTrades, { prices });

  const handleClose = async (id: Id<"trades">, symbol: string, markPrice: number) => {
    try {
      await closeTrade({ id, exitPrice: markPrice });
      toast.success(`Closed ${symbol} at ${formatUsd(markPrice)}`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Failed to close trade");
    }
  };

  return (
    <Card className="glass glass-sheen glass-grain relative gap-0 overflow-hidden py-0">
      <div className="flex items-center justify-between px-4 py-3.5 sm:px-5">
        <div className="flex items-center gap-2">
          <CircleDollarSign className="size-4 text-primary" />
          <h2 className="text-base font-semibold">My open trades</h2>
          {trades && (
            <Badge variant="secondary" className="bg-white/45">
              {trades.length}
            </Badge>
          )}
</div>
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <span className="relative flex size-2">
            <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-bull opacity-60" />
            <span className="relative inline-flex size-2 rounded-full bg-bull" />
          </span>
          Live · updates every 1.5s
        </div>
      </div>
      <CardContent className="px-0 pb-0">
        {trades === undefined ? (
          <div className="flex items-center gap-2 px-4 py-8 text-sm text-muted-foreground sm:px-5">
            <Loader2 className="size-4 animate-spin" /> Loading open trades…
          </div>
        ) : trades.length === 0 ? (
          <div className="border-t border-border/60 px-4 py-10 text-center text-sm text-muted-foreground sm:px-5">
            No open trades yet. Use the ticket on the left to go long or short.
          </div>
        ) : (
          <div className="border-t border-border/60">
            <Table>
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead className="pl-4 sm:pl-5">Symbol</TableHead>
                  <TableHead>Source</TableHead>
                  <TableHead>Side</TableHead>
                  <TableHead className="text-right">Size</TableHead>
                  <TableHead className="text-right">Entry</TableHead>
                  <TableHead className="text-right">Mark</TableHead>
                  <TableHead className="text-right">Unrealized P&L</TableHead>
                  <TableHead>Opened</TableHead>
                  <TableHead className="pr-4 text-right sm:pr-5">Action</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {trades.map((t) => {
                  const isBot = t.source === "bot";
                  return (
                    <TableRow key={t._id} className="border-border/50 hover:bg-white/35">
                      <TableCell className="pl-4 font-medium sm:pl-5">{t.symbol}</TableCell>
                      <TableCell>
                        <span className="inline-flex items-center gap-1 text-xs text-muted-foreground">
                          {isBot ? <Bot className="size-3" /> : <Hand className="size-3" />}
                          {isBot ? "Bot" : "Manual"}
                        </span>
                      </TableCell>
                      <TableCell>
                        <span
                          className={cn(
                            "text-xs font-semibold",
                            t.side === "long" ? "text-bull" : "text-bear",
                          )}
                        >
                          {t.side === "long" ? "LONG" : "SHORT"}
                        </span>
                      </TableCell>
                      <TableCell className="text-right tabular-nums">{formatSize(t.size)}</TableCell>
                      <TableCell className="text-right tabular-nums">
                        {formatUsd(t.entryPrice)}
                      </TableCell>
                      <TableCell className="text-right tabular-nums">
                        {formatUsd(t.markPrice)}
                      </TableCell>
                      <TableCell className="text-right">
                        <div className="flex items-center justify-end gap-1.5">
                          <span className={cn("text-sm font-semibold tabular-nums", pnlColor(t.unrealizedPnl))}>
                            {t.unrealizedPnl >= 0 ? "+" : "−"}
                            {formatUsd(Math.abs(t.unrealizedPnl))}
                          </span>
                          <PnlChip value={t.unrealizedPct} />
                        </div>
                      </TableCell>
                      <TableCell className="text-xs text-muted-foreground tabular-nums">
                        {formatTime(t.openedAt)}
                      </TableCell>
                      <TableCell className="pr-4 text-right sm:pr-5">
                        <Button
                          variant="outline"
                          size="sm"
                          className="glass-input h-7 gap-1 px-2.5 text-xs"
                          onClick={() => handleClose(t._id, t.symbol, t.markPrice)}
                        >
                          <X className="size-3" />
                          Close
                        </Button>
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
