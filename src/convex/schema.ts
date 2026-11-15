import { authTables } from "@convex-dev/auth/server";
import { defineSchema, defineTable } from "convex/server";
import { Infer, v } from "convex/values";

// default user roles. can add / remove based on the project as needed
export const ROLES = {
  ADMIN: "admin",
  USER: "user",
  MEMBER: "member",
} as const;

export const roleValidator = v.union(
  v.literal(ROLES.ADMIN),
  v.literal(ROLES.USER),
  v.literal(ROLES.MEMBER),
);
export type Role = Infer<typeof roleValidator>;

// trading domain enums
export const STRATEGIES = {
  MOMENTUM: "momentum",
  MEAN_REVERSION: "mean-reversion",
  BREAKOUT: "breakout",
} as const;
export const strategyValidator = v.union(
  v.literal(STRATEGIES.MOMENTUM),
  v.literal(STRATEGIES.MEAN_REVERSION),
  v.literal(STRATEGIES.BREAKOUT),
);
export type Strategy = Infer<typeof strategyValidator>;

export const BOT_STATUSES = { RUNNING: "running", PAUSED: "paused" } as const;
export const botStatusValidator = v.union(
  v.literal(BOT_STATUSES.RUNNING),
  v.literal(BOT_STATUSES.PAUSED),
);
export type BotStatus = Infer<typeof botStatusValidator>;

const schema = defineSchema(
  {
    // default auth tables using convex auth.
    ...authTables, // do not remove or modify

    // the users table is the default users table that is brought in by the authTables
    users: defineTable({
      name: v.optional(v.string()), // name of the user. do not remove
      image: v.optional(v.string()), // image of the user. do not remove
      email: v.optional(v.string()), // email of the user. do not remove
      emailVerificationTime: v.optional(v.number()), // email verification time. do not remove
      isAnonymous: v.optional(v.boolean()), // is the user anonymous. do not remove

      role: v.optional(roleValidator), // role of the user. do not remove
    }).index("email", ["email"]), // index for the email. do not remove or modify

    // bots: user-created algo trading bots (version 1 = single-user workspace)
    bots: defineTable({
      name: v.string(),
      strategy: strategyValidator, // strategy preset the bot follows
      symbol: v.string(), // market the bot trades, e.g. "BTC/USD"
      status: botStatusValidator, // running | paused
      params: v.optional(v.object({ entryThreshold: v.number() })),
    })
      .index("by_status", ["status"])
      .index("by_name", ["name"]),

    // trades: every position opened on the live trading screen
    trades: defineTable({
      symbol: v.string(),
      side: v.union(v.literal("long"), v.literal("short")),
      source: v.union(v.literal("manual"), v.literal("bot")),
      botId: v.optional(v.id("bots")), // set when source === "bot"
      entryPrice: v.number(),
      size: v.number(), // units of the base asset
      status: v.union(v.literal("open"), v.literal("closed")),
      exitPrice: v.optional(v.number()), // set when closed
      openedAt: v.number(),
      closedAt: v.optional(v.number()),
    })
      .index("by_status", ["status"])
      .index("by_symbol", ["symbol"])
      .index("by_source", ["source"]),

    // marketState: single row holding the shared simulation seed
    marketState: defineTable({
      seed: v.number(),
    }),
  },
  {
    schemaValidation: false,
  },
);

export default schema;
