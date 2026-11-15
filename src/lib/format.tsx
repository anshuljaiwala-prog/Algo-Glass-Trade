import { cn } from "@/lib/utils";
import { TrendingDown, TrendingUp } from "lucide-react";

export function formatUsd(value: number, digits?: number): string {
  const abs = Math.abs(value);
  const d =
    digits ??
    (abs >= 1000 ? 2 : abs >= 1 ? 3 : 5);
  return value.toLocaleString("en-US", {
    style: "currency",
    currency: "USD",
    minimumFractionDigits: d,
    maximumFractionDigits: d,
  });
}

export function formatSignedUsd(value: number): string {
  const sign = value > 0 ? "+" : value < 0 ? "−" : "";
  return sign + formatUsd(Math.abs(value));
}

export function formatPct(value: number, signed = false): string {
  const sign = signed && value > 0 ? "+" : "";
  return `${sign}${value.toFixed(2)}%`;
}

export function formatSize(value: number): string {
  return value.toLocaleString("en-US", {
    minimumFractionDigits: 0,
    maximumFractionDigits: 4,
  });
}

export function formatTime(ms: number): string {
  return new Date(ms).toLocaleTimeString("en-US", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

/** Bull/bear text color class. */
export function pnlColor(value: number): string {
  return value > 0 ? "text-bull" : value < 0 ? "text-bear" : "text-muted-foreground";
}

/** Minimal inline sparkline (pure SVG, no chart lib needed). */
export function Sparkline({
  data,
  className,
  strokeWidth = 1.5,
}: {
  data: number[];
  className?: string;
  strokeWidth?: number;
}) {
  if (data.length < 2) return null;
  const min = Math.min(...data);
  const max = Math.max(...data);
  const range = max - min || 1;
  const w = 100;
  const h = 28;
  const step = w / (data.length - 1);
  const points = data.map((v, i) => `${(i * step).toFixed(2)},${(h - ((v - min) / range) * h).toFixed(2)}`);
  const up = data[data.length - 1] >= data[0];
  const stroke = up ? "var(--bull)" : "var(--bear)";

  return (
    <svg
      viewBox={`0 0 ${w} ${h}`}
      preserveAspectRatio="none"
      className={cn("h-7 w-full", className)}
      aria-hidden="true"
    >
      <polyline
        points={points.join(" ")}
        fill="none"
        stroke={stroke}
        strokeWidth={strokeWidth}
        strokeLinejoin="round"
        strokeLinecap="round"
        vectorEffect="non-scaling-stroke"
      />
    </svg>
  );
}

/** Small signed-value chip with arrow, used for P&L and change badges. */
export function PnlChip({
  value,
  text,
  className,
}: {
  value: number;
  text?: string;
  className?: string;
}) {
  const up = value > 0;
  const down = value < 0;
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-semibold tabular-nums",
        up && "bg-bull/12 text-bull",
        down && "bg-bear/12 text-bear",
        !up && !down && "bg-muted text-muted-foreground",
        className,
      )}
    >
      {up && <TrendingUp className="size-3" />}
      {down && <TrendingDown className="size-3" />}
      {text ?? `${up ? "+" : down ? "−" : ""}${Math.abs(value).toFixed(2)}%`}
    </span>
  );
}
