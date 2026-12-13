// @ts-nocheck
import { Github, Play, Plus, Wrench, Cable, Trash2 } from 'lucide-react'
import { useMemo, useState } from 'react'
import { useSearchParams } from 'react-router'

import { Badge, Button, Card, ConfirmDialog, Dialog, EmptyState, Field, Input, PageHeader, Select, Skeleton, Textarea, useToast } from '../components/ui'
import { ParamFields, paramDefaults } from '../components/form-fields'
import { assignPlan, createPlan, deletePlan, deleteTool, invokeTool, uploadTool, useApiMutation, useBook, useStrategies, useToolbox } from '../lib/api'
import { fileSize, relativeTime, shortDate } from '../lib/format'
import { PATTERN_REGIMES, TIMEFRAMES } from '../../shared_htf/types'
import type { ParamValue, PatternRegime, Playbook, Strategy } from '../../shared_htf/types'

/** The tool box: trading execution plans — the concrete bot configuration a
 * recognised pattern calls for. Builtin plans carry the textbook response to
 * each regime; the operator can draft their own from any catalog strategy
 * and assign whichever plan answers each regime on the Strategy book tab. */

const regimeTone: Record<PatternRegime, 'danger' | 'warning' | 'info' | 'success' | 'neutral'> = {
  crash: 'danger',
  selloff: 'warning',
  hype: 'success',
  breakout: 'success',
  squeeze: 'info',
  uptrend: 'success',
  downtrend: 'warning',
  range: 'info',
}

export function ToolboxPanel() {
  const { data, isLoading } = useToolbox()
  const { data: strategiesData } = useStrategies()
  const { data: book } = useBook()
  const toast = useToast()
  const [drafting, setDrafting] = useState(false)

  const remove = useApiMutation((id: string) => deletePlan(id), [], {
    onSuccess: () => toast('Plan deleted — if the book assigned it, that regime falls back to the builtin default.'),
  })
  const assign = useApiMutation((input: { regime: string; playbookId: string }) => assignPlan(input.regime, input.playbookId), ['book'], {
    onSuccess: () => toast('Book updated — that plan now fires when the scanner calls that regime.'),
  })

  const items = useMemo(() => data?.items ?? [], [data])
  const strategyNames = useMemo(() => new Map((strategiesData?.strategies ?? []).map((s) => [s.key, s.name])), [strategiesData])
  const assignedIds = useMemo(() => new Set(book?.items.map((entry) => entry.playbook.id) ?? []), [book])

  if (isLoading) {
    return (
      <div className="grid gap-3">
        {Array.from({ length: 3 }).map((_, i) => (
          <Skeleton key={i} className="h-24 rounded-card" />
        ))}
      </div>
    )
  }

  return (
    <>
      <div className="mt-4 flex flex-wrap items-center justify-between gap-2">
        <p className="text-[13px] text-muted">
          {items.length} plans · {data?.bookCoverage ?? 0} of {PATTERN_REGIMES.length} regimes covered in the book
        </p>
        <Button onClick={() => setDrafting(true)}>
          <Plus />
          New plan
        </Button>
      </div>

      <div className="mt-3 grid gap-3 lg:grid-cols-2">
        {items.map((plan) => (
          <PlaybookCard
            key={plan.id}
            plan={plan}
            strategyName={strategyNames.get(plan.strategyKey) ?? plan.strategyKey}
            inBook={assignedIds.has(plan.id)}
            onAssign={() => assign.mutate({ regime: plan.regime, playbookId: plan.id })}
            onDelete={plan.source === 'custom' ? () => remove.mutate(plan.id) : undefined}
            deleting={remove.isPending && remove.variables === plan.id}
          />
        ))}
      </div>

      {items.length === 0 && (
        <EmptyState icon={<Wrench />} title="No plans yet" description="Draft an execution plan: strategy, timeframe, risk and the regime that calls for it." action={<Button variant="primary" onClick={() => setDrafting(true)}><Plus />New plan</Button>} />
      )}

      <DraftPlanDialog open={drafting} onClose={() => setDrafting(false)} strategies={strategiesData?.strategies ?? []} />
    </>
  )
}

/** The Toolbox page: three URL-synced tabs — built-in tools, uploaded
 * modules, and the connectors feeding the store. */
export function ToolboxPage() {
  const { data, isLoading } = useToolbox()
  const toast = useToast()
  const [params, setParams] = useSearchParams()
  const [url, setUrl] = useState('')
  const [ran, setRan] = useState<{ key: string; result: any } | null>(null)
  const [deletingKey, setDeletingKey] = useState<string | null>(null)

  const tabParam = params.get('tab')
  const tab = tabParam === 'uploaded' || tabParam === 'connectors' ? tabParam : 'builtin'
  const setTab = (next: string) => setParams(next === 'builtin' ? {} : { tab: next }, { preventScrollReset: true })

  const upload = useApiMutation((link: string) => uploadTool(link), ['extensions', 'toolbox'], {
    onSuccess: (result: any) => {
      toast(`Tool registered from GitHub — ${result.filename}`)
      setUrl('')
      setTab('uploaded')
    },
  })
  const run = useApiMutation((key: string) => invokeTool(key, {}), [], {
    onSuccess: (result: any, key: string) => setRan({ key, result }),
  })
  const removeTool = useApiMutation((key: string) => deleteTool(key), ['extensions', 'toolbox'], {
    onSuccess: (_result: any, key: string) => {
      toast(`Uploaded tool removed — ${key}`)
      setDeletingKey(null)
      if (ran?.key === key) setRan(null)
    },
  })

  const tools: any[] = data?.tools ?? []
  const builtin: any[] = tools.filter((tool: any) => tool.source === 'builtin')
  const uploaded: any[] = data?.uploaded ?? []
  const connectors: any[] = data?.connectors ?? []
  const ready = /^https:\/\/((raw|gist)\.githubusercontent\.com|(www\.)?github\.com)\//.test(url.trim())
  const deletingRow = deletingKey ? uploaded.find((row: any) => row.key === deletingKey) : null

  const runResult = ran && (
    <div className="mt-3 rounded-card border border-line p-3">
      <div className="flex items-center justify-between gap-2">
        <span className="text-[12.5px] font-medium">
          {ran.key} · {ran.result?.symbol ?? 'unknown symbol'} · {ran.result?.bars ?? 0} bars
        </span>
        <Button size="sm" variant="ghost" onClick={() => setRan(null)}>
          Clear
        </Button>
      </div>
      <pre className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap text-[11.5px] leading-relaxed text-muted">
        {JSON.stringify(ran.result?.result ?? ran.result, null, 2)}
      </pre>
    </div>
  )

  return (
    <div className="mx-auto max-w-[1200px] p-5 sm:p-8">
      <PageHeader
        title="Toolbox"
        subtitle="Built-in indicators, tools uploaded on the spot, and the connectors feeding stored data. Run a tool against the harvester's bars — paper execution stays unchanged."
      />

      <div className="mt-4 flex items-center gap-1.5" role="tablist" aria-label="Toolbox sections">
        <TabButton active={tab === 'builtin'} onClick={() => setTab('builtin')}>
          <Wrench className="mr-1 inline size-3.5" />
          Built-in
        </TabButton>
        <TabButton active={tab === 'uploaded'} onClick={() => setTab('uploaded')}>
          Uploaded
          <span className="ml-1 text-[11px] opacity-70">{uploaded.length}</span>
        </TabButton>
        <TabButton active={tab === 'connectors'} onClick={() => setTab('connectors')}>
          <Cable className="mr-1 inline size-3.5" />
          Connectors
          <span className="ml-1 text-[11px] opacity-70">{connectors.length}</span>
        </TabButton>
      </div>

      {tab === 'builtin' && (
        <section className="mt-6">
          <div className="flex items-baseline justify-between">
            <h2 className="text-[14px] font-semibold">Built-in tools</h2>
            <span className="text-[12px] text-faint">{builtin.length} shipped</span>
          </div>
          {isLoading ? (
            <Skeleton className="mt-3 h-24 rounded-card" />
          ) : (
            <div className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
              {builtin.map((tool: any) => (
                <div key={tool.key} className="flex flex-col rounded-card border border-line px-4 py-3">
                  <div className="flex items-start justify-between gap-2">
                    <p className="text-[13px] font-medium">{tool.name ?? tool.key}</p>
                    <Badge tone="neutral">{tool.kind ?? 'indicator'}</Badge>
                  </div>
                  <p className="mt-0.5 text-[12px] text-faint">{tool.description ?? ''}</p>
                  <div className="mt-3 flex items-center gap-1.5 border-t border-line pt-3">
                    <Button size="sm" loading={run.isPending && run.variables === tool.key} onClick={() => run.mutate(tool.key)}>
                      <Play className="size-3.5" />
                      Run
                    </Button>
                  </div>
                </div>
              ))}
            </div>
          )}
          {run.error && <p className="mt-2 text-[12.5px] text-danger">{run.error.message}</p>}
          {runResult}
        </section>
      )}

      {tab === 'uploaded' && (
        <>
          <Card className="mt-6 p-5">
            <div className="flex items-center gap-2 text-[14px] font-semibold">
              <Github className="size-4" />
              Upload a tool from GitHub
            </div>
            <p className="mt-1 text-[12.5px] text-muted">
              Paste a link to a single file. The backend fetches the raw file from GitHub and registers it in the toolbox.
            </p>
            <form
              className="mt-3 flex flex-col gap-2 sm:flex-row sm:items-end"
              onSubmit={(e) => {
                e.preventDefault()
                if (ready) upload.mutate(url.trim())
              }}
            >
              <Field
                label="GitHub file URL"
                className="flex-1"
                hint="github.com/<owner>/<repo>/blob/<ref>/<path> or a raw.githubusercontent.com link"
              >
                <Input
                  value={url}
                  onChange={(e) => setUrl(e.target.value)}
                  placeholder="https://github.com/owner/repo/blob/main/tools/rsi.py"
                  spellCheck={false}
                />
              </Field>
              <Button variant="primary" type="submit" loading={upload.isPending} disabled={!ready}>
                <Github className="size-4" />
                Upload tool
              </Button>
            </form>
            {upload.error && <p className="mt-2 text-[12.5px] text-danger">{upload.error.message}</p>}
          </Card>

          <section className="mt-8">
            <div className="flex items-baseline justify-between">
              <h2 className="text-[14px] font-semibold">Registered tools</h2>
              <span className="text-[12px] text-faint">{uploaded.length} registered</span>
            </div>
            {isLoading ? (
              <Skeleton className="mt-3 h-24 rounded-card" />
            ) : uploaded.length === 0 ? (
              <EmptyState
                icon={<Wrench />}
                title="No uploaded tools yet"
                description="Point the form above at a tool module on GitHub to register your first one."
              />
            ) : (
              <>
                <ul className="mt-3 divide-y divide-line rounded-card border border-line">
                  {uploaded.map((row: any) => (
                    <li key={row.key} className="flex items-center gap-2 px-4 py-2.5 text-[13px]">
                      <Wrench className="size-3.5 shrink-0 text-faint" />
                      <span className="min-w-0 flex-1">
                        <span className="block truncate font-medium">{row.name}</span>
                        <span className={row.invocable ? 'block truncate text-[11.5px] text-faint' : 'block text-[11.5px] text-danger'}>
                          {row.invocable ? row.description : row.error}
                        </span>
                      </span>
                      {row.invocable ? (
                        <Button size="sm" loading={run.isPending && run.variables === row.key} onClick={() => run.mutate(row.key)}>
                          <Play className="size-3.5" />
                          Run
                        </Button>
                      ) : (
                        <Badge tone="danger">not invocable</Badge>
                      )}
                      <Button variant="ghost" size="icon-sm" aria-label={`Delete ${row.name}`} onClick={() => setDeletingKey(row.key)}>
                        <Trash2 />
                      </Button>
                    </li>
                  ))}
                </ul>
                {run.error && <p className="mt-2 text-[12.5px] text-danger">{run.error.message}</p>}
                {runResult}
              </>
            )}
          </section>
        </>
      )}

      {tab === 'connectors' && (
        <section className="mt-6">
          <div className="flex items-baseline justify-between">
            <h2 className="text-[14px] font-semibold">Connectors</h2>
            <span className="text-[12px] text-faint">fed by the harvester into the database</span>
          </div>
          {isLoading ? (
            <Skeleton className="mt-3 h-24 rounded-card" />
          ) : connectors.length === 0 ? (
            <EmptyState
              icon={<Cable />}
              title="No connectors"
              description="No connector specs are registered. Connectors uploaded in Settings appear here once their spec validates."
            />
          ) : (
            <div className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
              {connectors.map((row: any) => (
                <div key={row.name} className="flex flex-col rounded-card border border-line px-4 py-3">
                  <div className="flex items-start justify-between gap-2">
                    <p className="text-[13px] font-medium">{row.name}</p>
                    <Badge tone="info">{row.type || 'connector'}</Badge>
                  </div>
                  <p className="mt-0.5 text-[12px] text-faint">{row.transport || ''}</p>
                  <div className="mt-3 space-y-1.5 border-t border-line pt-3 text-[12.5px] text-muted">
                    {row.evidence?.bars !== undefined && (
                      <p>
                        <span className="font-medium text-fg">{row.evidence.bars}</span> stored bars · {row.evidence.symbols} symbols
                        {row.evidence.barsLatestAt ? ` · latest ${relativeTime(row.evidence.barsLatestAt)}` : ''}
                      </p>
                    )}
                    {row.evidence?.pins !== undefined && (
                      <p>
                        <span className="font-medium text-fg">{row.evidence.pins}</span> news pins
                        {row.evidence.pinsLatestAt ? ` · latest ${relativeTime(row.evidence.pinsLatestAt)}` : ''}
                      </p>
                    )}
                    {row.evidence?.companies !== undefined && (
                      <p>
                        <span className="font-medium text-fg">{row.evidence.companies}</span> companies
                        {row.evidence.companiesLatestAt ? ` · latest ${relativeTime(row.evidence.companiesLatestAt)}` : ''}
                      </p>
                    )}
                    {(row.uploaded ?? []).map((up: any) => (
                      <p key={up.id} className="text-[12px] text-faint">
                        uploaded spec · {up.file} — route it from Settings → Connectors
                      </p>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>
      )}

      <ConfirmDialog
        open={deletingRow !== null}
        onClose={() => setDeletingKey(null)}
        onConfirm={() => deletingKey && removeTool.mutate(deletingKey)}
        loading={removeTool.isPending}
        title="Remove this uploaded tool?"
        description={`This deletes the uploaded module (${deletingRow?.name ?? deletingKey ?? ''}) and its database record. Built-in tools are shipped with the product and cannot be deleted this way.`}
      />
    </div>
  )
}

function TabButton({ active, children, onClick }: { active: boolean; children: React.ReactNode; onClick: () => void }) {
  return (
    <button
      type="button"
      role="tab"
      aria-selected={active}
      onClick={onClick}
      className={
        active
          ? 'flex h-8 items-center gap-1 rounded-[9px] bg-fg px-3 text-[12.5px] font-medium text-bg'
          : 'flex h-8 items-center gap-1 rounded-[9px] border border-line bg-surface px-3 text-[12.5px] font-medium text-muted transition-colors hover:text-fg'
      }
    >
      {children}
    </button>
  )
}

function PlaybookCard({
  plan,
  strategyName,
  inBook,
  onAssign,
  onDelete,
  deleting,
}: {
  plan: Playbook
  strategyName: string
  inBook: boolean
  onAssign: () => void
  onDelete?: () => void
  deleting: boolean
}) {
  const strategy = strategyName
  const timeframe = plan.timeframe ? `${plan.timeframe} bars` : 'follows the bot'
  return (
    <Card className="p-4">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="truncate text-[14px] font-semibold">{plan.name}</h3>
            <Badge tone={regimeTone[plan.regime]}>{PATTERN_REGIMES.find((r) => r.key === plan.regime)?.label ?? plan.regime}</Badge>
            <Badge tone={plan.source === 'builtin' ? 'neutral' : 'info'} title={plan.source === 'builtin' ? 'Shipped with the product' : 'Your own draft'}>
              {plan.source}
            </Badge>
          </div>
          <p className="mt-1 text-[12.5px] text-muted">
            {strategy} · {plan.riskPct}% per fill · {timeframe}
          </p>
        </div>
        <div className="flex shrink-0 items-center gap-1.5">
          {onDelete && (
            <button
              type="button"
              onClick={onDelete}
              disabled={deleting}
              title="Delete this custom plan"
              className="grid size-8 place-items-center rounded-[9px] text-faint transition-colors hover:text-danger disabled:opacity-50"
            >
              <Trash2 className="size-4" />
            </button>
          )}
          <Button variant={inBook ? 'secondary' : 'primary'} onClick={onAssign} disabled={inBook}>
            {inBook ? 'In the book' : 'Put in book'}
          </Button>
        </div>
      </div>
      <p className="mt-2 text-[13px] text-muted">{plan.note}</p>
    </Card>
  )
}

function DraftPlanDialog({
  open,
  onClose,
  strategies,
}: {
  open: boolean
  onClose: () => void
  strategies: Strategy[]
}) {
  const toast = useToast()
  const [name, setName] = useState('')
  const [regime, setRegime] = useState<PatternRegime>('crash')
  const [strategyKey, setStrategyKey] = useState('')
  const [riskPct, setRiskPct] = useState('25')
  const [timeframe, setTimeframe] = useState('')
  const [note, setNote] = useState('')
  const [params, setParams] = useState<Record<string, ParamValue>>({})

  const strategy = strategies.find((s) => s.key === strategyKey)
  const selectedTimeframes = strategy?.timeframes ?? []
  const effectiveTimeframe = selectedTimeframes.includes(timeframe as never) ? timeframe : selectedTimeframes.length > 0 ? selectedTimeframes[Math.floor(selectedTimeframes.length / 2)] : ''

  const create = useApiMutation(addPlan, ['toolbox', 'book'], {
    onSuccess: (result) => {
      toast(`Plan "${result.playbook.name}" saved to the tool box.`)
      onClose()
    },
  })

  function resetState() {
    setName('')
    setRegime('crash')
    setStrategyKey('')
    setRiskPct('25')
    setTimeframe('')
    setNote('')
    setParams({})
  }
  const ready = Boolean(name.trim() && strategyKey && strategy && note.trim() && Number(riskPct) >= 1)

  return (
    <Dialog
      open={open}
      onClose={() => {
        resetState()
        onClose()
      }}
      width={640}
      title="Draft an execution plan"
      description="The bot configuration to run when the scanner recognises a regime: a strategy with its parameters, a sizing rule, and why that answer fits that regime."
      footer={
        <>
          <Button onClick={() => { resetState(); onClose() }}>Cancel</Button>
          <Button
            variant="primary"
            loading={create.isPending}
            disabled={!ready}
            onClick={() =>
              create.mutate({
                name: name.trim(),
                regime,
                strategyKey,
                params: params,
                timeframe: effectiveTimeframe || null,
                riskPct: Number(riskPct) || 25,
                note: note.trim(),
              })
            }
          >
            Save plan
          </Button>
        </>
      }
    >
      <div className="grid gap-4">
        <div className="grid grid-cols-2 gap-3">
          <Field label="Plan name">
            <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Catch the Bounce v2" />
          </Field>
          <Field label="Fires on regime" hint="The pattern read that calls for this plan">
            <Select value={regime} onChange={(e) => setRegime(e.target.value as PatternRegime)}>
              {PATTERN_REGIMES.map((r) => (
                <option key={r.key} value={r.key}>
                  {r.label} — {r.hint}
                </option>
              ))}
            </Select>
          </Field>
        </div>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Strategy" hint="Any strategy from the catalog">
            <Select
              value={strategyKey}
              onChange={(e) => {
                setStrategyKey(e.target.value)
                const next = strategies.find((s) => s.key === e.target.value)
                setParams(next ? paramDefaults(next) : {})
                setTimeframe(next ? (next.timeframes.length > 0 ? next.timeframes[Math.floor(next.timeframes.length / 2)] : '') : '')
              }}
            >
              <option value="">Pick a strategy…</option>
              {strategies.map((s) => (
                <option key={s.key} value={s.key}>
                  {s.name}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Timeframe" hint="The bars the plan reads">
            <Select value={effectiveTimeframe} onChange={(e) => setTimeframe(e.target.value)} disabled={selectedTimeframes.length === 0}>
              {selectedTimeframes.map((tf) => TIMEFRAMES.filter((t) => t.key === tf).map((t) => (
                <option key={tf} value={tf}>
                  {t.label}
                </option>
              )))}
            </Select>
          </Field>
        </div>
        <Field label="Risk per fill (%)" hint="Position sizing as a percent of equity, 1–100">
          <Input type="number" min={1} max={100} step={0.5} value={riskPct} onChange={(e) => setRiskPct(e.target.value)} />
        </Field>
        {strategy && <ParamFields params={params} defs={strategy.params} onChange={setParams} />}
        <Field label="Why this answers the regime" hint="One operator-readable line, stored with the plan">
          <Textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Rationale the book shows when executing." />
        </Field>
        {create.error && <p className="text-[13px] text-danger">{create.error.message}</p>}
      </div>
    </Dialog>
  )
}

/** The dialog builds the POST body field by field; the cast lives here so
 * the component itself stays honest about its own fields. */
function addPlan(draft: {
  name: string
  regime: string
  strategyKey: string
  params?: Record<string, ParamValue>
  timeframe: string | null
  riskPct: number
  note: string
}) {
  return createPlan(draft as never)
}
