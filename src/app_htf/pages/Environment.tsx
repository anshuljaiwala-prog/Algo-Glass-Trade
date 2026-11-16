// @ts-nocheck
import { Activity, AlertTriangle, Building2, Gauge, Globe, History, PauseCircle, PlayCircle, RefreshCw, ShieldAlert } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'

import { Badge, Button, Card, PageHeader, Skeleton, useToast } from '../components/ui'
import { runLearningNow, setEnvironmentControls, startHarvester, stopHarvester, useApiMutation, useEnvironment, useEnvironmentTrace } from '../lib/api'
import { cx } from '../lib/cx'

/** The live environment, as the workspace's Durable Object holds it: the world
 * positions the bots read, the pins it keeps, the company knowledge behind the
 * focused ticker, and what the specialist analysts concluded from it. */
export function Environment() {
  const [focus, setFocus] = useState<string | undefined>(undefined)
  const { data, isLoading, error } = useEnvironment(focus)
  const trace = useEnvironmentTrace(focus)
  const toast = useToast()
  const controls = useApiMutation(setEnvironmentControls, ['environment'])
  const start = useApiMutation(startHarvester, ['environment', 'connections'])
  const stop = useApiMutation(stopHarvester, ['environment', 'connections'])
  const learn = useApiMutation(runLearningNow, ['environment'])

  // New pins are announced once: the toast remembers ids it has already shown,
  // so a poll that re-sends the same held pin never repeats itself.
  const announced = useRef<Set<string>>(new Set())

  useEffect(() => {
    const pins = data?.pins ?? data?.read?.pins ?? []
    for (const pin of pins) {
      if (announced.current.has(pin.id)) continue
      announced.current.add(pin.id)
      if (pin.impactLevel === 'CRITICAL' || pin.impactLevel === 'HIGH') {
        toast(pin.title, pin.impactLevel === 'CRITICAL' ? 'danger' : 'neutral')
      }
    }
  }, [data?.pins, data?.read?.pins, toast])

  const markets = data?.markets ?? data?.read?.markets ?? []
  const read = data?.read
  const screener = data?.screenerStats

  return (
    <div className="mx-auto max-w-[1200px] space-y-6 p-6">
      <PageHeader
        title="Environment"
        description="Live market world read by bots: harvester state, screened pins with decay, company knowledge, and forward/backward agent reasoning."
        actions={
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" onClick={() => start.mutate(undefined)}><PlayCircle className="mr-2 size-4" />Start harvester</Button>
            <Button variant="secondary" onClick={() => stop.mutate(undefined)}><PauseCircle className="mr-2 size-4" />Stop</Button>
            <Button variant="secondary" onClick={() => controls.mutate({ paused: !(data?.controls?.paused) })}>
              {data?.controls?.paused ? 'Resume reads' : 'Pause reads'}
            </Button>
            <Button variant="secondary" onClick={() => learn.mutate(undefined)}><RefreshCw className="mr-2 size-4" />Run learning now</Button>
          </div>
        }
      />

      {isLoading && <Skeleton className="h-40" />}
      {error && <Card className="p-4 text-danger">Failed to load environment: {(error as any)?.message ?? String(error)}</Card>}

      <Card className="p-4">
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <Badge>Regime: {read?.regime ?? '—'}</Badge>
          <Badge>Stream: {data?.connected?.stream ? 'connected' : 'idle/polling'}</Badge>
          <Badge>Last news poll: {data?.connected?.lastPollAt ? new Date(data.connected.lastPollAt).toLocaleTimeString() : '—'}</Badge>
          <Badge>Calibration samples: {data?.learning?.weights?.samples ?? 0}</Badge>
          <Badge>Brier: {data?.learning?.brier == null ? '—' : data.learning.brier.toFixed(4)}</Badge>
          {Array.isArray(data?.connected?.errors) && data.connected.errors.length > 0 && <Badge variant="danger">{data.connected.errors.length} ingest error(s)</Badge>}
        </div>
        <p className="mt-2 text-xs text-muted">Real data only via local/dev proxy. Configure endpoints/keys in Connections. Screener accepted: {screener?.accepted ?? 0}, rejected: {Object.values(screener?.rejected ?? {}).reduce((a:number,b:number)=>a+b,0)}</p>
      </Card>

      <div className="grid gap-4 md:grid-cols-2">
        <Card className="p-4">
          <div className="mb-3 flex items-center gap-2 font-medium"><Globe className="size-4" />World positions / markets</div>
          <div className="space-y-2">
            {markets.length === 0 && <p className="text-sm text-muted">No market data yet. Start harvester after configuring proxy/keys in Connections.</p>}
            {markets.map((m: any) => (
              <button key={m.symbol ?? m.market} type="button" onClick={() => setFocus(m.symbol ?? m.market)} className={cx('flex w-full items-center justify-between rounded border px-3 py-2 text-left text-sm', focus === (m.symbol ?? m.market) ? 'border-accent bg-accent/10' : 'border-line')}>
                <span className="font-medium">{m.symbol ?? m.market}</span>
                <span>{m.price ? `$${Number(m.price).toFixed(2)}` : '—'} <span className={Number(m.changePct) >= 0 ? 'text-success' : 'text-danger'}>{Number(m.changePct ?? 0).toFixed(2)}%</span></span>
                <Badge>{m.anomaly ?? m.anomaly?.signal ?? '—'}</Badge>
              </button>
            ))}
          </div>
        </Card>

        <Card className="p-4">
          <div className="mb-3 flex items-center gap-2 font-medium"><AlertTriangle className="size-4" />Pins / toasts (decayed)</div>
          <div className="max-h-[360px] space-y-2 overflow-auto">
            {(data?.pins ?? read?.pins ?? []).length === 0 && <p className="text-sm text-muted">No screened pins yet. Harvester news poll + screener will populate this.</p>}
            {(data?.pins ?? read?.pins ?? []).map((p: any) => (
              <div key={p.id} className="rounded border border-line p-2 text-sm">
                <div className="flex items-center justify-between gap-2"><span className="font-medium">{p.ticker}</span><Badge>{p.impactLevel}</Badge></div>
                <div>{p.title}</div>
                <div className="text-xs text-muted">{p.source} · decay weight {(p.weight ?? 1).toFixed(2)} · sentiment {Number(p.sentiment ?? 0).toFixed(2)} · {new Date(p.timestamp).toLocaleString()}</div>
              </div>
            ))}
          </div>
        </Card>

        <Card className="p-4">
          <div className="mb-3 flex items-center gap-2 font-medium"><Building2 className="size-4" />Company / affiliations</div>
          {!read?.company ? <p className="text-sm text-muted">Select a market or start harvester.</p> : (
            <div className="space-y-2 text-sm">
              <div><span className="text-muted">Ticker:</span> {read.company.ticker}</div>
              <div><span className="text-muted">Institutional bias:</span> {Number(read.company.institutionalPct ?? 0).toFixed(2)}</div>
              <div><span className="text-muted">Sentiment score:</span> {Number(read.company.sentimentScore ?? 0).toFixed(3)}</div>
              <div><span className="text-muted">Affiliations:</span> {(read.company.affiliations ?? []).slice(0,8).join(', ') || '—'}</div>
              <div><span className="text-muted">Ownership:</span> {(read.company.ownership ?? []).slice(0,5).map((o:any)=>`${o.holder ?? o.name ?? 'holder'} ${o.percentage ?? o.pct ?? ''}%`).join('; ') || '—'}</div>
              <div className="text-xs text-muted">factsAvailable: {String(read.company.factsAvailable)}</div>
            </div>
          )}
        </Card>

        <Card className="p-4">
          <div className="mb-3 flex items-center gap-2 font-medium"><Activity className="size-4" />Agents / forward chaining</div>
          <div className="space-y-2 text-sm">
            <div><span className="text-muted">Verdict bias:</span> {Number(read?.verdict?.bias ?? 0).toFixed(3)} · conf {Number(read?.verdict?.confidence ?? 0).toFixed(3)}</div>
            <div><span className="text-muted">Next move:</span> {read?.nextMove?.move} ({Number(read?.nextMove?.probability ?? 0).toFixed(2)}) — {read?.nextMove?.rationale}</div>
            <div className="max-h-56 space-y-1 overflow-auto">
              {(read?.proposals ?? read?.inferences ?? []).map((p: any, i: number) => (
                <div key={i} className="rounded border border-line p-2">
                  <div className="font-medium">{p.agent ?? p.triggeredByRule} · conviction {Number(p.conviction ?? p.salience ?? 0).toFixed(2)}</div>
                  <div className="text-xs text-muted">{p.rationale ?? p.inferredFact}</div>
                </div>
              ))}
            </div>
          </div>
        </Card>
      </div>
    </div>
  )
}
