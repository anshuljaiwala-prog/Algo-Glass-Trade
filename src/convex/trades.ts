import { v } from "convex/values";
import { mutation, query } from "./_generated/server";
import { botStatusValidator, strategyValidator } from "./schema";

/**
 * Version-1 trading domain. Single-user workspace: no per-user partitioning,
 * no exchange connectivity, no order engine. Trades are recorded directly.
 */

// ---------------------------------------------------------------------
// Market seed: one shared value so every client walks the same market.
// ---------------------------------------------------------------------

export const getSeed = query({
  args: {},
  handler: async (ctx) => {
    const row = await ctx.db.query("marketState").first();
    return row?.seed ?? 42;
  },
});

// ---------------------------------------------------------------------
// Bots
// ---------------------------------------------------------------------

export const listBots = query({
  args: {},
  handler: async (ctx) => {
    const bots = await ctx.db.query("bots").withIndex("by_name").collect();
    const openTrades = await ctx.db
      .query("trades")
      .withIndex("by_status", (q) => q.eq("status", "open"))
      .collect();

    return bots.map((bot) => {
      const botOpen = openTrades.filter((t) => t.botId === bot._id);
      return { ...bot, openTradeCount: botOpen.length };
    });
  },
});

export const createBot = mutation({
  args: {
    name: v.string(),
    strategy: strategyValidator,
    symbol: v.string(),
  },
  handler: async (ctx, args) => {
    const botId = await ctx.db.insert("bots", {
      name: args.name.trim(),
      strategy: args.strategy,
      symbol: args.symbol,
      status: "paused",
    });
    return botId;
  },
});

export const setBotStatus = mutation({
  args: { id: v.id("bots"), status: botStatusValidator },
  handler: async (ctx, args) => {
    await ctx.db.patch(args.id, { status: args.status });
  },
});

export const removeBot = mutation({
  args: { id: v.id("bots") },
  handler: async (ctx, args) => {
    // Close out any open trades this bot owns before deleting it.
    const open = await ctx.db
      .query("trades")
      .withIndex("by_source", (q) => q.eq("source", "bot"))
      .collect();
    const now = Date.now();
    for (const t of open) {
      if (t.botId === args.id) {
        await ctx.db.patch(t._id, {
          status: "closed",
          exitPrice: t.entryPrice,
          closedAt: now,
        });
      }
    }
    await ctx.db.delete(args.id);
  },
});

// ---------------------------------------------------------------------
// Trades
// ---------------------------------------------------------------------

/**
 * Open trades with live unrealized P&L. `prices` is sent by the client each
 * tick so the query stays deterministic (no Date.now / Math.random here).
 */
export const listOpenTrades = query({
  args: { prices: v.array(v.object({ symbol: v.string(), price: v.number() })) },
  handler: async (ctx, args) => {
    const priceMap = new Map(args.prices.map((p) => [p.symbol, p.price]));
    const trades = await ctx.db
      .query("trades")
      .withIndex("by_status", (q) => q.eq("status", "open"))
      .order("desc")
      .collect();

    return trades.map((t) => {
      const mark = priceMap.get(t.symbol) ?? t.entryPrice;
      const direction = t.side === "long" ? 1 : -1;
      const unrealizedPnl = (mark - t.entryPrice) * t.size * direction;
      const unrealizedPct = t.entryPrice > 0 ? (unrealizedPnl / (t.entryPrice * t.size)) * 100 : 0;
      return { ...t, markPrice: mark, unrealizedPnl, unrealizedPct };
    });
  },
});

export const openTrade = mutation({
  args: {
    symbol: v.string(),
    side: v.union(v.literal("long"), v.literal("short")),
    entryPrice: v.number(),
    size: v.number(),
    source: v.union(v.literal("manual"), v.literal("bot")),
    botId: v.optional(v.id("bots")),
  },
  handler: async (ctx, args) => {
    const tradeId = await ctx.db.insert("trades", {
      ...args,
      status: "open",
      openedAt: Date.now(),
    });
    return tradeId;
  },
});

export const closeTrade = mutation({
  args: { id: v.id("trades"), exitPrice: v.number() },
  handler: async (ctx, args) => {
    const trade = await ctx.db.get(args.id);
    if (!trade || trade.status !== "open") return;
    await ctx.db.patch(args.id, {
      status: "closed",
      exitPrice: args.exitPrice,
      closedAt: Date.now(),
    });
  },
});

// ---------------------------------------------------------------------
// Equity curve: realized P&L over recent closed trades.
// ---------------------------------------------------------------------

export const equityCurve = query({
  args: { limit: v.optional(v.number()) },
  handler: async (ctx, args) => {
    const limit = args.limit ?? 20;
    const closed = await ctx.db
      .query("trades")
      .withIndex("by_status", (q) => q.eq("status", "closed"))
      .order("desc")
      .take(limit);

    const points = closed
      .reverse()
      .map((t) => {
        const realized =
          t.exitPrice !== undefined
            ? (t.exitPrice - t.entryPrice) * t.size * (t.side === "long" ? 1 : -1)
            : 0;
        return { tradeId: t._id, symbol: t.symbol, closedAt: t.closedAt ?? 0, realizedPnl: realized };
      });

    const totalRealized = points.reduce((s, p) => s + p.realizedPnl, 0);
    return { points, totalRealized };
  },
});
