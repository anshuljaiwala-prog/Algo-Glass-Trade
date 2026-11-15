import { motion } from "framer-motion";
import {
  Activity,
  ArrowRight,
  Bot,
  Check,
  Eye,
  Gauge,
  Hand,
  ShieldCheck,
  Zap,
} from "lucide-react";
import { useNavigate } from "react-router";

const FEATURES = [
  {
    icon: Bot,
    title: "Launch bots in seconds",
    body: "Spin up an algo bot on any market, pick a strategy preset, and hit run. It trades while you watch.",
  },
  {
    icon: Eye,
    title: "Live trading screen",
    body: "One screen for the whole session: open positions, mark prices, and unrealized P&L updating in real time.",
  },
  {
    icon: Hand,
    title: "Manual override",
    body: "Fire long or short orders yourself from a glass order ticket whenever you want to take control.",
  },
  {
    icon: Gauge,
    title: "P&L at a glance",
    body: "Account equity, realized and unrealized P&L, and a session curve — always on, always live.",
  },
];

const STEPS = [
  { title: "Launch a bot", body: "Choose a market and a strategy preset." },
  { title: "Watch it trade", body: "Positions appear on your live trading screen." },
  { title: "Take over anytime", body: "Close or open trades manually from the ticket." },
];

const STATS = [
  { value: "1.5s", label: "Market tick rate" },
  { value: "4", label: "Live markets" },
  { value: "3", label: "Strategy presets" },
  { value: "24/7", label: "Bot uptime" },
];

export default function Landing() {
  const navigate = useNavigate();

  return (
    <div className="relative min-h-screen overflow-x-hidden">
      <div className="aurora-bg" aria-hidden="true">
        <div className="aurora-blob aurora-drift h-[36rem] w-[36rem] -top-40 -left-32 bg-sky-300/30" />
        <div className="aurora-blob aurora-drift-alt h-[30rem] w-[30rem] top-1/3 -right-40 bg-teal-200/40" />
        <div className="aurora-blob aurora-drift h-[26rem] w-[26rem] bottom-0 left-1/4 bg-indigo-200/30" />
      </div>

      {/* Nav */}
      <motion.header
        initial={{ opacity: 0, y: -12 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.5 }}
        className="relative z-40 px-4 pt-5 sm:px-6"
      >
        <div className="glass glass-sheen mx-auto flex w-full max-w-6xl items-center justify-between rounded-2xl px-4 py-3 sm:px-6">
          <div className="flex items-center gap-2.5">
            <span className="flex size-8 items-center justify-center rounded-xl bg-primary/90 text-primary-foreground shadow-sm">
              <Activity className="size-4" />
            </span>
            <span className="text-[15px] font-semibold tracking-tight">Algo Glass Trader</span>
          </div>
          <nav className="hidden items-center gap-6 text-sm text-muted-foreground md:flex">
            <a href="#features" className="transition-colors hover:text-foreground">Features</a>
            <a href="#how" className="transition-colors hover:text-foreground">How it works</a>
            <a href="#stats" className="transition-colors hover:text-foreground">Numbers</a>
          </nav>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => navigate("/dashboard")}
              className="inline-flex items-center gap-1.5 rounded-lg bg-primary px-3.5 py-1.5 text-sm font-medium text-primary-foreground shadow-sm transition-colors hover:bg-primary/90"
            >
              Open app
              <ArrowRight className="size-3.5" />
            </button>
          </div>
        </div>
      </motion.header>

      <main className="relative z-10">
        {/* Hero */}
        <section className="px-4 pt-14 pb-16 sm:px-6 sm:pt-20">
          <div className="mx-auto max-w-6xl">
            <motion.div
              initial={{ opacity: 0, y: 18 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.55, delay: 0.08 }}
              className="mx-auto max-w-3xl text-center"
            >
              <span className="glass inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-medium text-muted-foreground">
                <Zap className="size-3.5 text-primary" />
                Live algo trading, beautifully clear
              </span>
              <h1 className="mt-5 text-4xl font-bold tracking-tight text-balance sm:text-5xl lg:text-6xl">
                Launch bots. Take trades.
                <span className="block bg-gradient-to-r from-primary to-bull bg-clip-text text-transparent">
                  One glass cockpit.
                </span>
              </h1>
              <p className="mx-auto mt-5 max-w-xl text-base leading-relaxed text-muted-foreground sm:text-lg">
                The platform for launching algo trading bots — and for making the trades
                yourself. Your open positions, live prices, and P&L on a single screen.
              </p>
              <div className="mt-7 flex flex-col items-center justify-center gap-3 sm:flex-row">
                <button
                  type="button"
                  onClick={() => navigate("/dashboard")}
                  className="inline-flex h-11 w-full items-center justify-center gap-2 rounded-xl bg-primary px-6 text-sm font-semibold text-primary-foreground shadow-lg shadow-primary/25 transition-all hover:bg-primary/90 hover:shadow-primary/35 sm:w-auto"
                >
                  Start trading live
                  <ArrowRight className="size-4" />
                </button>
                <button
                  type="button"
                  onClick={() =>
                    document
                      .getElementById("how")
                      ?.scrollIntoView({ behavior: "smooth" })
                  }
                  className="glass inline-flex h-11 w-full items-center justify-center gap-2 rounded-xl px-6 text-sm font-semibold transition-colors hover:bg-white/50 sm:w-auto"
                >
                  See how it works
                </button>
              </div>
            </motion.div>

            {/* Hero mock: mini live trading panel */}
            <motion.div
              initial={{ opacity: 0, y: 28 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.65, delay: 0.22 }}
              className="relative mx-auto mt-14 max-w-4xl"
            >
              <div className="glass-strong glass-sheen glass-grain relative overflow-hidden rounded-3xl p-4 sm:p-6">
                <div className="flex items-center justify-between px-1 pb-4">
                  <div className="flex items-center gap-2">
                    <span className="relative flex size-2">
                      <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-bull opacity-60" />
                      <span className="relative inline-flex size-2 rounded-full bg-bull" />
                    </span>
                    <span className="text-sm font-semibold">Live trading</span>
                    <span className="text-xs text-muted-foreground">· updates every 1.5s</span>
                  </div>
                  <span className="glass-input rounded-full px-2.5 py-1 text-[11px] font-medium text-muted-foreground">
                    Paper account
                  </span>
                </div>
                <div className="grid gap-3 sm:grid-cols-3">
                  {[
                    { s: "BTC/USD", p: "$67,431.20", c: "+1.42%", up: true },
                    { s: "ETH/USD", p: "$3,521.88", c: "+0.87%", up: true },
                    { s: "SOL/USD", p: "$171.02", c: "−0.34%", up: false },
                  ].map((m) => (
                    <div key={m.s} className="glass-input rounded-2xl px-4 py-3.5">
                      <div className="text-xs font-semibold text-muted-foreground">{m.s}</div>
                      <div className="mt-1 text-xl font-bold tabular-nums tracking-tight">{m.p}</div>
                      <div className={`mt-0.5 text-xs font-semibold tabular-nums ${m.up ? "text-bull" : "text-bear"}`}>
                        {m.c}
                      </div>
                    </div>
                  ))}
                </div>
                <div className="mt-3 grid gap-3 sm:grid-cols-2">
                  <div className="glass-input rounded-2xl px-4 py-3.5">
                    <div className="flex items-center justify-between text-xs text-muted-foreground">
                      <span className="flex items-center gap-1.5">
                        <Bot className="size-3.5 text-primary" /> BTC Momentum Scout
                      </span>
                      <span className="rounded-full bg-bull/15 px-2 py-0.5 text-[10px] font-semibold uppercase text-bull">
                        running
                      </span>
                    </div>
                    <div className="mt-2 text-sm">
                      Long BTC/USD · <span className="font-semibold text-bull">+$128.40</span>
                    </div>
                  </div>
                  <div className="glass-input rounded-2xl px-4 py-3.5">
                    <div className="flex items-center justify-between text-xs text-muted-foreground">
                      <span className="flex items-center gap-1.5">
                        <Hand className="size-3.5 text-primary" /> Manual short
                      </span>
                      <span className="rounded-full bg-muted px-2 py-0.5 text-[10px] font-semibold uppercase text-muted-foreground">
                        open
                      </span>
                    </div>
                    <div className="mt-2 text-sm">
                      Short ETH/USD · <span className="font-semibold text-bear">−$18.72</span>
                    </div>
                  </div>
                </div>
              </div>
            </motion.div>
          </div>
        </section>

        {/* Features */}
        <section id="features" className="px-4 py-14 sm:px-6">
          <div className="mx-auto max-w-6xl">
            <div className="mx-auto max-w-xl text-center">
              <h2 className="text-2xl font-bold tracking-tight sm:text-3xl">
                Everything in one trading screen
              </h2>
              <p className="mt-2.5 text-sm text-muted-foreground sm:text-base">
                Built around what matters on a live session: your open trades, your bots, your P&L.
              </p>
            </div>
            <div className="mt-9 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              {FEATURES.map((f, i) => (
                <motion.div
                  key={f.title}
                  initial={{ opacity: 0, y: 16 }}
                  whileInView={{ opacity: 1, y: 0 }}
                  viewport={{ once: true, margin: "-60px" }}
                  transition={{ duration: 0.45, delay: i * 0.07 }}
                  className="glass glass-sheen relative overflow-hidden rounded-2xl p-5"
                >
                  <div className="flex size-9 items-center justify-center rounded-xl bg-primary/10 text-primary">
                    <f.icon className="size-4" />
                  </div>
                  <h3 className="mt-3.5 text-[15px] font-semibold">{f.title}</h3>
                  <p className="mt-1.5 text-[13px] leading-relaxed text-muted-foreground">{f.body}</p>
                </motion.div>
              ))}
            </div>
          </div>
        </section>

        {/* How it works */}
        <section id="how" className="px-4 py-14 sm:px-6">
          <div className="mx-auto max-w-6xl">
            <div className="glass-strong glass-sheen glass-grain relative overflow-hidden rounded-3xl p-6 sm:p-10">
              <div className="grid gap-8 lg:grid-cols-[1fr_1.2fr] lg:items-center">
                <div>
                  <h2 className="text-2xl font-bold tracking-tight sm:text-3xl">
                    From zero to live in three moves
                  </h2>
                  <p className="mt-2.5 text-sm leading-relaxed text-muted-foreground sm:text-base">
                    No exchange keys, no complex setup. Sign in, launch a bot, and your trading
                    screen fills with live positions you can close at any time.
                  </p>
                  <button
                    type="button"
                    onClick={() => navigate("/dashboard")}
                    className="mt-6 inline-flex h-10 items-center gap-2 rounded-xl bg-primary px-5 text-sm font-semibold text-primary-foreground shadow-md shadow-primary/25 transition-colors hover:bg-primary/90"
                  >
                    Try the live screen
                    <ArrowRight className="size-4" />
                  </button>
                </div>
                <ol className="flex flex-col gap-3">
                  {STEPS.map((s, i) => (
                    <li key={s.title} className="glass-input flex items-start gap-3.5 rounded-2xl px-4 py-4">
                      <span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-primary/12 text-xs font-bold text-primary">
                        {i + 1}
                      </span>
                      <div>
                        <div className="text-sm font-semibold">{s.title}</div>
                        <div className="mt-0.5 text-[13px] text-muted-foreground">{s.body}</div>
                      </div>
                    </li>
                  ))}
                </ol>
              </div>
            </div>
          </div>
        </section>

        {/* Stats */}
        <section id="stats" className="px-4 py-10 sm:px-6">
          <div className="mx-auto grid max-w-4xl grid-cols-2 gap-4 sm:grid-cols-4">
            {STATS.map((s) => (
              <div key={s.label} className="glass rounded-2xl px-4 py-5 text-center">
                <div className="text-2xl font-bold tracking-tight">{s.value}</div>
                <div className="mt-1 text-xs text-muted-foreground">{s.label}</div>
              </div>
            ))}
          </div>
        </section>

        {/* CTA */}
        <section className="px-4 py-16 sm:px-6">
          <motion.div
            initial={{ opacity: 0, y: 20 }}
            whileInView={{ opacity: 1, y: 0 }}
            viewport={{ once: true, margin: "-60px" }}
            transition={{ duration: 0.5 }}
            className="glass-strong glass-sheen relative mx-auto max-w-3xl overflow-hidden rounded-3xl p-8 text-center sm:p-12"
          >
            <ShieldCheck className="mx-auto size-8 text-primary" />
            <h2 className="mt-4 text-2xl font-bold tracking-tight sm:text-3xl">
              Your cockpit is one click away
            </h2>
            <p className="mx-auto mt-3 max-w-md text-sm text-muted-foreground sm:text-base">
              Launch your first bot, watch it fill positions live, and close trades when
              you decide it's time.
            </p>
            <div className="mt-7 flex flex-col items-center justify-center gap-3 sm:flex-row">
              <button
                type="button"
                onClick={() => navigate("/dashboard")}
                className="inline-flex h-11 w-full items-center justify-center gap-2 rounded-xl bg-primary px-6 text-sm font-semibold text-primary-foreground shadow-lg shadow-primary/25 transition-colors hover:bg-primary/90 sm:w-auto"
              >
                Open the live screen
                <ArrowRight className="size-4" />
              </button>
            </div>
            <div className="mt-5 flex items-center justify-center gap-4 text-xs text-muted-foreground">
              <span className="inline-flex items-center gap-1"><Check className="size-3.5 text-bull" /> No exchange keys needed</span>
              <span className="inline-flex items-center gap-1"><Check className="size-3.5 text-bull" /> Live simulation</span>
            </div>
          </motion.div>
        </section>

        {/* Footer */}
        <footer className="px-4 pb-10 sm:px-6">
          <div className="glass mx-auto flex w-full max-w-6xl flex-col items-center justify-between gap-3 rounded-2xl px-6 py-5 text-xs text-muted-foreground sm:flex-row">
            <div className="flex items-center gap-2">
              <Activity className="size-3.5 text-primary" />
              <span className="font-medium text-foreground">Algo Glass Trader</span>
            </div>
            <span>Simulated markets · paper trading only · not financial advice</span>
          </div>
        </footer>
      </main>
    </div>
  );
}
