import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { api } from "@/convex/_generated/api";
import type { Id } from "@/convex/_generated/dataModel";
import { useMarket } from "@/hooks/use-market";
import { cn } from "@/lib/utils";
import { useMutation, useQuery } from "convex/react";
import { Bot, Loader2, Pause, Play, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

const STRATEGY_LABELS: Record<string, string> = {
  momentum: "Momentum",
  "mean-reversion": "Mean Reversion",
  breakout: "Breakout",
};

/** Panel listing algo bots with launch, run/pause, and delete controls. */
export function BotPanel() {
  const bots = useQuery(api.trades.listBots);
  const createBot = useMutation(api.trades.createBot);
  const setBotStatus = useMutation(api.trades.setBotStatus);
  const removeBot = useMutation(api.trades.removeBot);
  const { quotes } = useMarket();

  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [strategy, setStrategy] = useState("momentum");
  const [symbol, setSymbol] = useState("BTC/USD");
  const [busyId, setBusyId] = useState<string | null>(null);

  const handleCreate = async () => {
    if (!name.trim()) return;
    setBusyId("new");
    try {
      await createBot({
        name: name.trim(),
        strategy: strategy as "momentum" | "mean-reversion" | "breakout",
        symbol,
      });
      toast.success(`Bot "${name.trim()}" launched`);
      setName("");
      setStrategy("momentum");
      setOpen(false);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not launch bot");
    } finally {
      setBusyId(null);
    }
  };

  const handleToggle = async (id: Id<"bots">, next: "running" | "paused") => {
    setBusyId(id);
    try {
      await setBotStatus({ id, status: next });
    } finally {
      setBusyId(null);
    }
  };

  const handleRemove = async (id: Id<"bots">, botName: string) => {
    setBusyId(id);
    try {
      await removeBot({ id });
      toast.success(`Removed "${botName}" — its open trades were closed`);
    } finally {
      setBusyId(null);
    }
  };

  return (
    <Card className="glass glass-sheen glass-grain relative gap-4 overflow-hidden py-4">
      <CardHeader className="flex-row items-center justify-between px-4 pb-0">
        <CardTitle className="flex items-center gap-2 text-base">
          <Bot className="size-4 text-primary" />
          Bots
        </CardTitle>
        <Dialog open={open} onOpenChange={setOpen}>
          <DialogTrigger asChild>
            <Button size="sm" className="gap-1.5">
              <Plus className="size-3.5" />
              Launch bot
            </Button>
          </DialogTrigger>
          <DialogContent className="glass-strong glass-sheen sm:max-w-sm">
            <DialogHeader>
              <DialogTitle>Launch a new bot</DialogTitle>
              <DialogDescription>
                It watches one market and opens trades automatically while running.
              </DialogDescription>
            </DialogHeader>
            <div className="grid gap-4 py-1">
              <div className="grid gap-2">
                <Label htmlFor="bot-name">Bot name</Label>
                <Input
                  id="bot-name"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="e.g. BTC Momentum Scout"
                  className="glass-input"
                />
              </div>
              <div className="grid gap-2">
                <Label>Strategy</Label>
                <Select value={strategy} onValueChange={setStrategy}>
                  <SelectTrigger className="w-full glass-input">
                    <SelectValue placeholder="Choose a strategy" />
                  </SelectTrigger>
                  <SelectContent>
                    {Object.entries(STRATEGY_LABELS).map(([value, label]) => (
                      <SelectItem key={value} value={value}>
                        {label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              <div className="grid gap-2">
                <Label>Market</Label>
                <Select value={symbol} onValueChange={setSymbol}>
                  <SelectTrigger className="w-full glass-input">
                    <SelectValue placeholder="Choose a market" />
                  </SelectTrigger>
                  <SelectContent>
                    {quotes.map((q) => (
                      <SelectItem key={q.symbol} value={q.symbol}>
                        {q.symbol}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            </div>
            <DialogFooter>
              <Button variant="ghost" onClick={() => setOpen(false)}>
                Cancel
              </Button>
              <Button onClick={handleCreate} disabled={!name.trim() || busyId === "new"}>
                {busyId === "new" && <Loader2 className="size-4 animate-spin" />}
                Launch bot
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      </CardHeader>
      <CardContent className="flex flex-col gap-2.5 px-4">
        {bots === undefined ? (
          <div className="flex items-center gap-2 py-6 text-sm text-muted-foreground">
            <Loader2 className="size-4 animate-spin" /> Loading bots…
          </div>
        ) : bots.length === 0 ? (
          <div className="rounded-xl border border-dashed border-border/80 bg-white/25 px-4 py-8 text-center text-sm text-muted-foreground">
            No bots yet. Launch one to trade a market automatically.
          </div>
        ) : (
          <div className="flex flex-col gap-2.5">
            {bots.map((bot) => (
              <div
                key={bot._id}
                className="glass-input flex items-center justify-between gap-3 rounded-xl px-3.5 py-3"
              >
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <span className="truncate text-sm font-medium">{bot.name}</span>
                    <Badge
                      variant="secondary"
                      className={cn(
                        "px-1.5 text-[10px] uppercase tracking-wide",
                        bot.status === "running" ? "bg-bull/15 text-bull" : "text-muted-foreground",
                      )}
                    >
                      {bot.status}
                    </Badge>
                  </div>
                  <p className="mt-0.5 text-xs text-muted-foreground">
                    {STRATEGY_LABELS[bot.strategy] ?? bot.strategy} · {bot.symbol} ·{" "}
                    {bot.openTradeCount} open
                  </p>
                </div>
                <div className="flex shrink-0 items-center gap-1.5">
                  {bot.status === "running" ? (
                    <Button
                      variant="outline"
                      size="icon-sm"
                      className="glass-input"
                      onClick={() => handleToggle(bot._id, "paused")}
                      disabled={busyId === bot._id}
                    >
                      <Pause className="size-3.5" />
                    </Button>
                  ) : (
                    <Button
                      variant="outline"
                      size="icon-sm"
                      className="glass-input"
                      onClick={() => handleToggle(bot._id, "running")}
                      disabled={busyId === bot._id}
                    >
                      <Play className="size-3.5" />
                    </Button>
                  )}
                  <Button
                    variant="outline"
                    size="icon-sm"
                    className="glass-input hover:border-bear/40 hover:text-bear"
                    onClick={() => handleRemove(bot._id, bot.name)}
                    disabled={busyId === bot._id}
                  >
                    <Trash2 className="size-3.5" />
                  </Button>
                </div>
              </div>
            ))}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
