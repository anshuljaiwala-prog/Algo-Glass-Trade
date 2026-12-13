// @ts-nocheck
import { Activity, ArrowDownRight, ArrowUpRight, Briefcase, CandlestickChart, Flame, Globe2, Minus } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router'

import { CandleChart, Sparkline } from '../components/charts'
import { Badge, Card, EmptyState, PageHeader, Skeleton } from '../components/ui'
import { useMarket, useMarketSeries } from '../lib/api'
import { cx } from '../lib/cx'
import { moneyExact, plural, relativeTime } from '../lib/format'

function pctText(value) {
  if (value === null || value === undefined) return '—'
  return `${value >= 0 ? '+' : ''}${Number(value).toFixed(2)}%`
}

function priceText(value) {
  return value === null || value === undefined ? '—' : moneyExact(value)
}

function ChangeCell({ value }: { value: number | null }) {
  if (value === null || value === undefined) return <span className="text-faint">—</span>
  const Icon = value > 0 ? ArrowUpRight : value < 0 ? ArrowDownRight : Minus
  return (
    <span className={cx('inline-flex items-center gap-1 font-medium tabular-nums', value > 0 ? 'text-success' : value < 0 ? 'text-danger' : 'text-muted')}>
      <Icon className="size-3.5" />
      {pctText(value)}
    </span>
  )
}

function SymbolCell({ row }: { row: any }) {
  return (
    <div className="min-w-0">
      <p className="truncate font-semibold">{row.symbol}</p>
      <p className="truncate text-[12px] text-faint">{row.name}{row.sector ? ` · ${row.sector}` : ''}</p>
    </div>
  )
}

function SparkLikeActivity({ row }: { row: any }) {
  return (
    <div className="text-right">
      <p className="tabular-nums font-medium">{row.activity}</p>
      <p className="text-[11.5px] text-faint">{row.bars} bars · {row.pins} pins</p>
    </div>
  )
}

/** Cell shading for the heatmap: stronger move, stronger colour. The scale
 * caps at 3%, so one violent symbol does not wash out the others. */
function heatStyle(changePct: number | null) {
  const pct = Number(changePct ?? 0)
  const strength = Math.max(0.1, Math.min(1, Math.abs(pct) / 3))
  const tone = pct >= 0 ? '--color-success' : '--color-danger'
  return { background: `color-mix(in srgb, var(${tone}) ${Math.round(12 + strength * 58)}%, var(--color-surface-2))` }
}

export function Market() {
  const { data, isLoading, isError } = useMarket()
  const summary = data?.summary ?? { symbols: 0, withBars: 0, heldSymbols: 0, openTrades: 0, totalBars: 0, totalPins: 0 }
  const watchlist = data?.watchlist ?? []
  const trending = data?.trending ?? []
  const markets = data?.markets ?? []

  const chartRows = markets.filter((row) => row.bars > 0)
  const [picked, setPicked] = useState('')
  const chartSymbol = chartRows.some((row) => row.symbol === picked) ? picked : chartRows[0]?.symbol
  const { data: series } = useMarketSeries(chartSymbol)
  const chartRow = markets.find((row) => row.symbol === chartSymbol)

  const kpis = [
    { label: 'Known symbols', value: String(summary.symbols), hint: `${summary.withBars} with stored bars` },
    { label: 'Held by bots', value: String(summary.heldSymbols), hint: `${plural(summary.openTrades, 'open paper trade')} now` },
    { label: 'Stored bars', value: String(summary.totalBars), hint: `timeframe ${data?.timeframe ?? '—'}` },
    { label: 'News pins', value: String(summary.totalPins), hint: 'stored in HTF' },
  ]

  return (
    <div className="mx-auto max-w-[1200px] p-5 sm:p-8">
      <PageHeader
        title="Market"
        subtitle="Broker-style home from real HTF data only: stored bars, stored news, and open paper bot trades. No outside world list, no invented prices."
      />

      <div className="mt-6 grid grid-cols-2 gap-3 lg:grid-cols-4">
        {isLoading ? (
          Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-[104px] rounded-card" />)
        ) : (
          kpis.map((kpi) => (
            <Card key={kpi.label} className="flex h-[104px] flex-col justify-between p-4">
              <p className="text-[13px] text-muted">{kpi.label}</p>
              <div>
                <p className="text-[20px] font-semibold tracking-[-0.02em] tabular-nums">{kpi.value}</p>
                <p className="mt-0.5 text-[12px] text-faint">{kpi.hint}</p>
              </div>
            </Card>
          ))
        )}
      </div>

      {isError && (
        <p className="mt-3 rounded-tile border border-line bg-surface-2/60 px-3 py-2 text-[12.5px] text-muted">
          Market data could not be loaded. Check that the backend is running.
        </p>
      )}

      <div className="mt-3 grid gap-3 lg:grid-cols-3">
        <Card className="overflow-hidden lg:col-span-2">
          <SectionHeader
            icon={<Briefcase className="size-4" />}
            title="Watchlist — held by the bots"
            hint="Open paper positions only. Empty means no bot holds a stock now."
            action={<Link to="/portfolio" className="text-[12.5px] text-muted hover:text-fg">Portfolio</Link>}
          />
          {isLoading ? (
            <Skeleton className="m-5 h-[180px]" />
          ) : watchlist.length === 0 ? (
            <EmptyState icon={<Briefcase />} title="No stocks held now" description="When a bot opens a paper position, the stock appears here." />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full table-fixed text-left text-[13.5px]">
                <thead>
                  <tr className="h-10 border-y border-line bg-bg/60 text-[12.5px] text-muted">
                    <th scope="col" className="w-[26%] px-5 font-medium">Symbol</th>
                    <th scope="col" className="w-[16%] px-2 text-right font-medium">Last price</th>
                    <th scope="col" className="w-[16%] px-2 text-right font-medium">Last change</th>
                    <th scope="col" className="w-[16%] px-2 text-right font-medium">Avg entry</th>
                    <th scope="col" className="w-[14%] px-2 text-right font-medium">Qty held</th>
                    <th scope="col" className="w-[12%] px-5 text-right font-medium">Open trades</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line">
                  {watchlist.map((row) => (
                    <tr key={row.symbol} className="h-12 hover:bg-surface-2/50">
                      <td className="px-5"><SymbolCell row={row} /></td>
                      <td className="px-2 text-right tabular-nums">{priceText(row.price)}</td>
                      <td className="px-2 text-right"><ChangeCell value={row.changePct} /></td>
                      <td className="px-2 text-right tabular-nums text-muted">{priceText(row.avgEntry)}</td>
                      <td className="px-2 text-right tabular-nums font-medium">{row.heldQty}</td>
                      <td className="px-5 text-right"><Badge tone="accent">{row.heldTrades}</Badge></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>

        <Card className="overflow-hidden">
          <SectionHeader icon={<Flame className="size-4" />} title="Most active in HTF" hint="Most bars + pins stored." />
          {isLoading ? (
            <Skeleton className="m-5 h-[180px]" />
          ) : trending.length === 0 ? (
            <EmptyState icon={<Activity />} title="No stored activity yet" description="Start the harvester, then active symbols appear here." />
          ) : (
            <ul className="divide-y divide-line">
              {trending.map((row, index) => (
                <li key={row.symbol} className="flex items-center gap-3 px-5 py-3">
                  <span className="grid size-7 shrink-0 place-items-center rounded-[9px] bg-surface-2 text-[12px] font-semibold tabular-nums text-muted">{index + 1}</span>
                  <span className="min-w-0 flex-1"><SymbolCell row={row} /></span>
                  <SparkLikeActivity row={row} />
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      <Card className="mt-3 overflow-hidden">
        <SectionHeader
          icon={<Briefcase className="size-4" />}
          title="Heatmap — stocks we hold"
          hint="One tile per open paper position. Green is up, red is down, on the last stored change."
        />
        {isLoading ? (
          <Skeleton className="m-5 h-[140px]" />
        ) : watchlist.length === 0 ? (
          <EmptyState icon={<Briefcase />} title="Nothing held yet" description="The heatmap fills when a bot opens a paper position." />
        ) : (
          <>
            <div className="grid grid-cols-2 gap-2 p-5 sm:grid-cols-3 lg:grid-cols-5">
              {watchlist.map((row) => (
                <div key={row.symbol} className="rounded-tile p-3" style={heatStyle(row.changePct)}>
                  <div className="flex items-baseline justify-between gap-2">
                    <span className="truncate text-[13px] font-semibold">{row.symbol}</span>
                    <span className="tabular-nums text-[12px] font-medium">{pctText(row.changePct)}</span>
                  </div>
                  <p className="mt-3 tabular-nums text-[17px] font-semibold tracking-[-0.02em]">{priceText(row.price)}</p>
                  <p className="mt-0.5 text-[11.5px] text-muted">{row.heldQty} held · entry {priceText(row.avgEntry)}</p>
                </div>
              ))}
            </div>
            <p className="border-t border-line px-5 py-3 text-[12px] text-faint">
              Shade strength follows the size of the move (capped at 3%). A dash means HTF has no stored change for that stock.
            </p>
          </>
        )}
      </Card>

      <Card className="mt-3 overflow-hidden">
        <SectionHeader
          icon={<CandlestickChart className="size-4" />}
          title="Live chart"
          hint="Candles from stored bars, refreshed every 5 seconds. Pick any stock that has bars."
          action={chartRow ? <span className="text-[12.5px] text-muted">{priceText(chartRow.price)} · {pctText(chartRow.changePct)}</span> : null}
        />
        {isLoading ? (
          <Skeleton className="m-5 h-[260px]" />
        ) : chartRows.length === 0 ? (
          <EmptyState icon={<CandlestickChart />} title="No bars stored yet" description="Start the harvester; the chart fills as bars arrive." />
        ) : (
          <>
            <div className="flex flex-wrap gap-1.5 px-5 pt-3">
              {chartRows.map((row) => (
                <button
                  key={row.symbol}
                  type="button"
                  aria-pressed={row.symbol === chartSymbol}
                  onClick={() => setPicked(row.symbol)}
                  className={cx(
                    'rounded-control px-2.5 py-1 text-[12px] font-medium transition-colors',
                    row.symbol === chartSymbol ? 'bg-fg text-bg' : 'bg-surface-2 text-muted hover:text-fg',
                  )}
                >
                  {row.symbol}
                </button>
              ))}
            </div>
            <div className="px-5 pb-5 pt-3">
              {series && series.length > 0 ? (
                <CandleChart candles={series} height={260} />
              ) : (
                <Skeleton className="h-[260px]" />
              )}
              <p className="mt-2 text-[11.5px] text-faint">
                {chartSymbol} · {series?.length ?? 0} stored candles · timeframe {data?.timeframe ?? '—'}
              </p>
            </div>
          </>
        )}
      </Card>

      <Card className="mt-3 overflow-hidden">
        <SectionHeader
          icon={<Globe2 className="size-4" />}
          title="Known symbols"
          hint="Only symbols in HTF storage or bot config. A dash means HTF has no stored price for that symbol."
          action={<Link to="/connections" className="text-[12.5px] text-muted hover:text-fg">Connections</Link>}
        />
        {isLoading ? (
          <Skeleton className="m-5 h-[220px]" />
        ) : markets.length === 0 ? (
          <EmptyState icon={<Globe2 />} title="No symbols known yet" description="Add symbols in Connections or start the harvester." />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full table-fixed text-left text-[13.5px]">
              <thead>
                <tr className="h-10 border-y border-line bg-bg/60 text-[12.5px] text-muted">
                  <th scope="col" className="w-[20%] px-5 font-medium">Symbol</th>
                  <th scope="col" className="w-[13%] px-2 text-right font-medium">Last price</th>
                  <th scope="col" className="w-[13%] px-2 text-right font-medium">Last change</th>
                  <th scope="col" className="w-[14%] px-2 text-right font-medium">Trend</th>
                  <th scope="col" className="w-[13%] px-2 text-right font-medium">Stored bars</th>
                  <th scope="col" className="w-[12%] px-2 text-right font-medium">Latest bar</th>
                  <th scope="col" className="w-[15%] px-5 text-right font-medium">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {markets.map((row) => (
                  <tr key={row.symbol} className="h-12 hover:bg-surface-2/50">
                    <td className="px-5"><SymbolCell row={row} /></td>
                    <td className="px-2 text-right tabular-nums">{priceText(row.price)}</td>
                    <td className="px-2 text-right"><ChangeCell value={row.changePct} /></td>
                    <td className="px-2 text-right">
                      <span className="inline-flex justify-end">
                        {row.spark && row.spark.length > 1 ? (
                          <Sparkline data={row.spark} width={88} height={26} positive={Number(row.changePct) >= 0} />
                        ) : (
                          <span className="text-faint">—</span>
                        )}
                      </span>
                    </td>
                    <td className="px-2 text-right tabular-nums">{row.bars}</td>
                    <td className="px-2 text-right tabular-nums text-muted">{row.barsLatestAt ? relativeTime(Math.trunc(Number(row.barsLatestAt))) : '—'}</td>
                    <td className="px-5 text-right">
                      {row.heldTrades > 0 ? <Badge tone="accent">Held</Badge> : row.bars > 0 ? <Badge tone="success">Stored</Badge> : <Badge tone="neutral">No bars</Badge>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <p className="border-t border-line px-5 py-3 text-[12px] text-faint">
          Avg entry is the mean paper entry price from open Banker trades. A dash means HTF has no stored price.
        </p>
      </Card>
    </div>
  )
}

function SectionHeader({ icon, title, hint, action }: { icon: React.ReactNode; title: string; hint?: string; action?: React.ReactNode }) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-2 px-5 pt-5">
      <div>
        <h2 className="flex items-center gap-2 text-[14px] font-semibold">{icon}{title}</h2>
        {hint && <p className="mt-0.5 text-[12px] text-faint">{hint}</p>}
      </div>
      {action}
    </div>
  )
}
