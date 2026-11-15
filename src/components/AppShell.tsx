import { Activity } from "lucide-react";
import { useNavigate } from "react-router";

/** Backdrop rendered once, behind all routes. */
export function AuroraBackdrop() {
  return (
    <div className="aurora-bg" aria-hidden="true">
      <div className="aurora-blob aurora-drift h-[36rem] w-[36rem] -top-40 -left-32 bg-sky-300/30" />
      <div className="aurora-blob aurora-drift-alt h-[30rem] w-[30rem] top-1/3 -right-40 bg-teal-200/40" />
      <div className="aurora-blob aurora-drift h-[26rem] w-[26rem] bottom-0 left-1/4 bg-indigo-200/30" />
    </div>
  );
}

/** Top bar shown on the trading screen. */
export function TopBar() {
  const navigate = useNavigate();

  return (
    <header className="glass glass-sheen sticky top-0 z-40 rounded-b-2xl border-x-0 border-t-0 px-4 py-3 sm:px-6">
      <div className="mx-auto flex w-full max-w-7xl items-center justify-between gap-4">
        <button
          type="button"
          onClick={() => navigate("/dashboard")}
          className="flex items-center gap-2.5 rounded-lg px-1 py-0.5 transition-opacity hover:opacity-80"
        >
          <span className="flex size-8 items-center justify-center rounded-xl bg-primary/90 text-primary-foreground shadow-sm">
            <Activity className="size-4" />
          </span>
          <span className="text-[15px] font-semibold tracking-tight">
            Algo Glass Trader
          </span>
        </button>
        <div className="flex items-center gap-2">
          <span className="hidden text-xs text-muted-foreground sm:inline">
            Simulated markets · paper trading
          </span>
        </div>
      </div>
    </header>
  );
}
