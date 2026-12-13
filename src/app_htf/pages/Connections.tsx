// @ts-nocheck
import { FlaskConical, Info, KeyRound, Pencil, Plug, Plus, RefreshCw, Save, Server, Trash2, Upload } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link } from 'react-router'

import { BulkConnectionsDialog, ConnectionForm } from '../components/forms'
import { Badge, Button, Card, ConfirmDialog, DataTable, type DataColumn, EmptyState, Field, Input, PageHeader, Skeleton, useToast } from '../components/ui'
import {
  addDemoConnections,
  deleteConnection,
  refreshInstrumentMaster,
  runLearningNow,
  saveHarvesterConfig,
  startHarvester,
  stopHarvester,
  testConnection,
  useApiMutation,
  useBots,
  useConnections,
  useEnvironment,
  useHarvesterConfig,
  useInstrumentMaster,
} from '../lib/api'
import { shortDate } from '../lib/format'
import { activityOf, type Connection } from '../../shared_htf/types'

function TextField({ label, value, onChange, placeholder, type = 'text', hint }: any) {
  return (
    <label className="grid gap-1">
      <span className="text-[12.5px] font-medium text-muted">{label}</span>
      <input type={type} value={value ?? ''} placeholder={placeholder} onChange={(e) => onChange(e.target.value)} className="h-9 rounded-md border border-line bg-surface px-3 text-sm outline-none focus:border-accent" />
      {hint ? <span className="text-[11.5px] text-faint">{hint}</span> : null}
    </label>
  )
}
function Toggle({ label, checked, onChange }: any) {
  return <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={!!checked} onChange={(e) => onChange(e.target.checked)} />{label}</label>
}

export function Connections() {
  const { data, isLoading } = useConnections()
  const { data: botList } = useBots()
  const environment = useEnvironment()
  const harvesterErrors: string[] = environment.data?.connected?.errors ?? []
  const toast = useToast()
  const [composing, setComposing] = useState(false)
  const [editing, setEditing] = useState<Connection | null>(null)
  const [bulkOpen, setBulkOpen] = useState(false)
  const [removing, setRemoving] = useState<Connection | null>(null)
  const cfgQ = useHarvesterConfig()
  const [cfg, setCfg] = useState<any>(null)

  useEffect(() => { if (cfgQ.data) setCfg(JSON.parse(JSON.stringify(cfgQ.data))) }, [cfgQ.data])

  const saveCfg = useApiMutation(async () => {
    if (!cfg) return
    // UI uploads/sets keys+endpoints; proxy stores/uses them. App keeps config for reconnection.
    await saveHarvesterConfig(cfg)
  }, ['harvester-config', 'connections', 'environment'], { onSuccess: () => toast('Harvester config saved and pushed to local proxy') })
  const start = useApiMutation(startHarvester, ['environment'], { onSuccess: () => toast('Harvester started (proxy connections/polling initiated)') })
  const stop = useApiMutation(stopHarvester, ['environment'], { onSuccess: () => toast('Harvester stopped') })
  const learn = useApiMutation(runLearningNow, ['environment'], { onSuccess: (w: any) => toast(`Learning updated (samples: ${w?.samples ?? 0})`) })

  const remove = useApiMutation((connectionId: string) => deleteConnection(connectionId), ['connections', 'bots'], {
    onSuccess: (result) => {
      setRemoving(null)
      toast(result.grounded > 0 ? `Connection deleted — ${result.grounded} live bot${result.grounded === 1 ? '' : 's'} grounded to paper` : 'Connection deleted')
    },
  })
  const addDemo = useApiMutation(() => addDemoConnections(), ['connections'], {
    onSuccess: (result) => toast(result.added > 0 ? `Added ${result.added} demo connection${result.added === 1 ? '' : 's'}` : 'Demo connections already present'),
  })
  const test = useApiMutation((connectionId: string) => testConnection(connectionId), ['connections'], {
    onSuccess: (result) => toast(result.message),
    onError: (error) => toast(error.message),
  })
  const { data: master } = useInstrumentMaster()
  const refreshMaster = useApiMutation(() => refreshInstrumentMaster(), ['instruments', 'bse'], {
    onSuccess: (status) => toast(`BSE instrument master loaded — ${status.contracts.toLocaleString()} derivative contracts`),
    onError: (error) => toast(error.message),
  })

  const items = data?.items ?? []
  const botsUsing = new Map<string, number>()
  for (const bot of botList?.items ?? []) {
    for (const venueId of bot.venueIds.length ? bot.venueIds : bot.connectionId ? [bot.connectionId] : []) {
      botsUsing.set(venueId, (botsUsing.get(venueId) ?? 0) + 1)
    }
  }
  const liveCount = items.filter((c) => c.mode === 'live').length

  const columns: DataColumn<Connection>[] = [
    { key: 'connection', header: 'Connection', width: 'w-[34%]', cell: (connection) => (
      <span className="flex min-w-0 items-center gap-2.5">
        <span className="grid size-8 shrink-0 place-items-center rounded-[10px] bg-surface-2 text-muted [&_svg]:size-3.5"><Plug /></span>
        <span className="min-w-0">
          <span className="block truncate text-[13.5px] font-medium">{connection.name}</span>
          <span className="block truncate text-[12px] text-faint">added {shortDate(connection.createdAt)} · {connection.exchange} · {connection.environment}</span>
        </span>
      </span>
    )},
    { key: 'mode', header: 'Default mode', width: 'w-[14%]', cell: (connection) => <Badge tone={connection.mode === 'live' ? 'success' : 'info'}>{connection.mode}</Badge> },
    { key: 'key', header: 'API key', width: 'w-[16%]', numeric: true, cell: (connection) => <span className="tabular-nums text-muted">{connection.keyMasked}</span> },
    { key: 'bots', header: 'Used by bots', width: 'w-[12%]', align: 'right', numeric: true, cell: (connection) => {
      const count = botsUsing.get(connection.id) ?? 0
      return count === 0 ? <span className="text-faint">—</span> : <Link to="/bots" className="text-accent hover:underline">{count}</Link>
    }},
    { key: 'actions', header: '', width: 'w-[16%]', align: 'right', cell: (connection) => (
      <span className="flex items-center justify-end gap-1">
        <Button variant="ghost" size="icon-sm" aria-label={`Test ${connection.name}`} title="Test the saved credentials against the venue/proxy" loading={test.isPending && test.variables === connection.id} onClick={() => test.mutate(connection.id)}><FlaskConical className="size-3.5" /></Button>
        <Button variant="ghost" size="icon-sm" aria-label={`Edit ${connection.name}`} title="Edit" onClick={() => setEditing(connection)}><Pencil className="size-3.5" /></Button>
        <Button variant="ghost" size="icon-sm" aria-label={`Delete ${connection.name}`} title="Delete connection" onClick={() => setRemoving(connection)}><Trash2 className="size-3.5" /></Button>
      </span>
    )},
  ]

  return (
    <div className="mx-auto max-w-[1100px] p-5 sm:p-8">
      <PageHeader
        title="Connections & Harvester"
        subtitle="Configure the local/dev proxy, provider endpoints and API keys for real harvesting (Alpaca WS+history, Finnhub news, SEC EDGAR). Keys are uploaded/set for the proxy and used server-side."
        actions={
          <>
            <Button loading={addDemo.isPending} onClick={() => addDemo.mutate(undefined)}><Plus />Demo accounts</Button>
            <Button onClick={() => setBulkOpen(true)}><Upload />Upload APIs (JSON)</Button>
            <Button variant="primary" onClick={() => setComposing(true)}><Plus />Add connection</Button>
          </>
        }
      />

      {harvesterErrors.length > 0 && (
        <div className="mt-4 rounded-card border border-danger/40 bg-danger-soft px-4 py-3">
          <p className="text-[13px] font-medium text-danger">Harvester connection errors</p>
          <ul className="mt-1 list-disc pl-5 text-[12.5px] text-danger">
            {harvesterErrors.slice(-4).map((error, index) => (
              <li key={`${error}-${index}`}>{error}</li>
            ))}
          </ul>
          <p className="mt-1 text-[12px] text-danger">
            Fix the provider keys or endpoints below, then Save &amp; push config and Start harvester.
          </p>
        </div>
      )}

      <div className="mt-5 grid gap-3 sm:grid-cols-4">
        {[{ label: 'Connections', value: String(items.length) }, { label: 'Live default', value: String(liveCount) }, { label: 'With bots attached', value: String(items.filter((c) => (botsUsing.get(c.id) ?? 0) > 0).length) }, { label: 'Watchlist', value: String(cfg?.symbols?.length ?? 3) }].map((tile) => (
          <div key={tile.label} className="rounded-card border border-line p-3">
            <p className="text-[12px] text-muted">{tile.label}</p>
            <p className="mt-0.5 text-[18px] font-semibold tabular-nums">{tile.value}</p>
          </div>
        ))}
      </div>

      <Card className="mt-4 p-4">
        <div className="mb-3 flex items-center gap-2 font-medium"><Server className="size-4" />Harvester proxy configuration (real data, no mocks)</div>
        <p className="mb-4 text-[13px] text-muted">Browser talks only to your local/dev proxy. Set endpoints and upload/set provider keys here; the app pushes them to <code className="rounded bg-bg px-1">POST /proxy/config</code> so keys stay in the proxy. Configure Alpaca (US equities IEX WS + history), Finnhub (manual news refresh), and SEC EDGAR/company info. See <code className="rounded bg-bg px-1">docs/LOCAL_PROXY.md</code> for the contract.</p>
        {!cfg ? <Skeleton className="h-32" /> : (
          <div className="grid gap-4">
            <div className="grid gap-3 md:grid-cols-3">
              <TextField label="Proxy base URL" value={cfg.proxyBaseUrl} onChange={(v: string) => setCfg({ ...cfg, proxyBaseUrl: v })} placeholder="http://localhost:8787" hint="Local/dev proxy origin" />
              <TextField label="Watchlist symbols (comma-separated)" value={(cfg.symbols || []).join(', ')} onChange={(v: string) => setCfg({ ...cfg, symbols: v.split(',').map(s=>s.trim().toUpperCase()).filter(Boolean) })} placeholder="AAPL, MSFT, NVDA" />
              {(cfg.alpaca?.feed || 'iex') === 'iex' && (cfg.symbols?.length ?? 0) > 30 && (
                <p className="-mt-1 text-[12px] text-warning">
                  Alpaca Basic allows 30 symbols per stream on the iex feed. Only the first 30 get live bars. Every US exchange needs the sip feed (Algo Trader Plus).
                </p>
              )}
              <TextField label="Timeframe" value={cfg.timeframe} onChange={(v: string) => setCfg({ ...cfg, timeframe: v })} placeholder="1m" />
            </div>

            <div className="rounded-card border border-line p-3">
              <div className="mb-2 flex items-center gap-2 font-medium"><KeyRound className="size-4" />Alpaca (US equities, IEX) — WS + history</div>
              <div className="mb-2"><Toggle label="Enabled" checked={cfg.alpaca?.enabled} onChange={(v:boolean)=>setCfg({...cfg, alpaca:{...cfg.alpaca, enabled:v}})} /></div>
              <div className="grid gap-3 md:grid-cols-3">
                <TextField label="WebSocket path" value={cfg.alpaca?.wsPath} onChange={(v:string)=>setCfg({...cfg, alpaca:{...cfg.alpaca, wsPath:v}})} placeholder="/proxy/alpaca/stream" />
                <TextField label="Bars/history path" value={cfg.alpaca?.barsPath} onChange={(v:string)=>setCfg({...cfg, alpaca:{...cfg.alpaca, barsPath:v}})} placeholder="/proxy/alpaca/bars" />
                <TextField label="Feed" value={cfg.alpaca?.feed} onChange={(v:string)=>setCfg({...cfg, alpaca:{...cfg.alpaca, feed:v}})} placeholder="iex" />
                <TextField label="API Key ID (sent to proxy)" value={cfg.alpaca?.keyId} onChange={(v:string)=>setCfg({...cfg, alpaca:{...cfg.alpaca, keyId:v}})} placeholder="APCA-API-KEY-ID" />
                <TextField label="API Secret Key (sent to proxy)" value={cfg.alpaca?.secretKey} onChange={(v:string)=>setCfg({...cfg, alpaca:{...cfg.alpaca, secretKey:v}})} placeholder="APCA-API-SECRET-KEY" type="password" hint="Uploaded to local proxy on Save; proxy holds keys." />
              </div>
            </div>

            <div className="rounded-card border border-line p-3">
              <div className="mb-2 flex items-center gap-2 font-medium"><KeyRound className="size-4" />Finnhub (manual news refresh)</div>
              <div className="mb-2"><Toggle label="Enabled" checked={cfg.finnhub?.enabled} onChange={(v:boolean)=>setCfg({...cfg, finnhub:{...cfg.finnhub, enabled:v}})} /></div>
              <div className="grid gap-3 md:grid-cols-3">
                <TextField label="News path" value={cfg.finnhub?.newsPath} onChange={(v:string)=>setCfg({...cfg, finnhub:{...cfg.finnhub, newsPath:v}})} placeholder="/proxy/finnhub/news" />
                <TextField label="API token (sent to proxy)" value={cfg.finnhub?.token} onChange={(v:string)=>setCfg({...cfg, finnhub:{...cfg.finnhub, token:v}})} placeholder="Finnhub token" type="password" />
                <TextField label="Poll interval (ms)" value={String(cfg.finnhub?.pollMs ?? 60000)} onChange={(v:string)=>setCfg({...cfg, finnhub:{...cfg.finnhub, pollMs: Number(v)||60000}})} placeholder="60000" />
              </div>
            </div>

            <div className="rounded-card border border-line p-3">
              <div className="mb-2 flex items-center gap-2 font-medium"><KeyRound className="size-4" />SEC EDGAR / company info (via proxy)</div>
              <div className="mb-2"><Toggle label="Enabled" checked={cfg.sec?.enabled} onChange={(v:boolean)=>setCfg({...cfg, sec:{...cfg.sec, enabled:v}})} /></div>
              <div className="grid gap-3 md:grid-cols-2">
                <TextField label="SEC/company base path" value={cfg.sec?.basePath} onChange={(v:string)=>setCfg({...cfg, sec:{...cfg.sec, basePath:v}})} placeholder="/proxy/sec" />
                <TextField label="User-Agent (for compliant EDGAR access)" value={cfg.sec?.userAgent} onChange={(v:string)=>setCfg({...cfg, sec:{...cfg.sec, userAgent:v}})} placeholder="HTF-Env contact@example.com" hint="Proxy should send a declared User-Agent to SEC." />
              </div>
            </div>

            <div className="rounded-card border border-line p-3">
              <div className="mb-2 font-medium">Screener (token bucket, confidence, dedup, backpressure)</div>
              <div className="grid gap-3 md:grid-cols-3">
                <TextField label="Min confidence" value={String(cfg.screener?.minConfidence ?? 0.5)} onChange={(v:string)=>setCfg({...cfg, screener:{...cfg.screener, minConfidence: Number(v)}})} />
                <TextField label="Dedup window (ms)" value={String(cfg.screener?.dedupWindowMs ?? 3600000)} onChange={(v:string)=>setCfg({...cfg, screener:{...cfg.screener, dedupWindowMs: Number(v)}})} />
                <TextField label="Dedup similarity threshold (Jaccard)" value={String(cfg.screener?.dedupThreshold ?? 0.8)} onChange={(v:string)=>setCfg({...cfg, screener:{...cfg.screener, dedupThreshold: Number(v)}})} />
              </div>
            </div>

            <div className="flex flex-wrap gap-2">
              <Button variant="primary" loading={saveCfg.isPending} onClick={() => saveCfg.mutate(undefined)}><Save className="mr-2 size-4" />Save & push config to proxy</Button>
              <Button loading={start.isPending} onClick={() => start.mutate(undefined)}><Plug className="mr-2 size-4" />Start harvester</Button>
              <Button onClick={() => stop.mutate(undefined)}>Stop harvester</Button>
              <Button onClick={() => learn.mutate(undefined)}><RefreshCw className="mr-2 size-4" />Run backward learning now</Button>
            </div>
            <p className="text-[12px] text-faint">Data is stored in three IndexedDB databases: htf-app-db (config/state/weights/pins), htf-historic-db (bars), htf-company-db (ownership/affiliations). No real-money or live exchange execution.</p>
          </div>
        )}
      </Card>

      <Card className="mt-4 flex items-start gap-3 p-4">
        <span className="grid size-8 shrink-0 place-items-center rounded-[10px] bg-info-soft text-info [&_svg]:size-4"><Info /></span>
        <p className="text-[13px] leading-relaxed text-muted">
          Exchange/trading connections below are separate from data harvesting. Deleting a trading connection detaches every bot that used it and grounds live bots left with no venue back to paper mode. Harvester keys are configured above and kept in the local proxy.
        </p>
      </Card>

      <div className="mt-4">
        {isLoading ? (
          <div className="grid gap-2">{Array.from({ length: 2 }).map((_, i) => <Skeleton key={i} className="h-12 rounded-tile" />)}</div>
        ) : items.length === 0 ? (
          <EmptyState icon={<Plug />} title="No trading connections" description="Data harvesting works via the proxy config above. Add exchange accounts here only if routing orders." action={<><Button variant="primary" onClick={() => setComposing(true)}><Plus />Add connection</Button></>} />
        ) : (
          <DataTable columns={columns} rows={items} rowKey={(row) => row.id} />
        )}
      </div>

      <ConnectionForm open={composing} onClose={() => setComposing(false)} />
      <ConnectionForm open={editing !== null} onClose={() => setEditing(null)} connection={editing} />
      <BulkConnectionsDialog open={bulkOpen} onClose={() => setBulkOpen(false)} />
      <ConfirmDialog open={removing !== null} onClose={() => setRemoving(null)} onConfirm={() => remove.mutate(removing!.id)} loading={remove.isPending} title="Delete this connection?" description={(botsUsing.get(removing?.id ?? '') ?? 0) > 0 ? `${botsUsing.get(removing?.id ?? '')} bot(s) still reference it — they are detached (and grounded to paper if live).` : 'Nothing references it; it can be deleted safely.'} />
    </div>
  )
}
