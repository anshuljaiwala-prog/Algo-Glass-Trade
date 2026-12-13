// @ts-nocheck
// UI-facing data/mutation contract. The UI/UX shell and these exports are
// unchanged; the implementation now talks to the Python expert-system backend
// (authoritative core) and mirrors its state into the three IndexedDB DBs.
import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import type {
  Backtest, Bot, BotEdge, BotEvent, Connection, CustomStrategySummary,
  Dashboard, EquityPoint, Me, Portfolio, Position, SearchResults, Strategy, SymbolMeta,
  Timeframe, Trade, Playbook, BookEntry,
} from '../../shared_htf/types'
import { apiFetch, ApiError, useLiveVersion, mirrorSnapshot, mirrorCompanies, loadBarsFor } from './backendClient'

export { ApiError }

export async function api<T>(path: string, init?: RequestInit & { json?: unknown }): Promise<T> {
  const normalized = path.startsWith('/api') ? path : `/api${path.startsWith('/') ? '' : '/'}${path}`
  return apiFetch<T>(normalized.replace(/^\/api/, ''), init)
}

const defaultMe: Me = {
  user: { sub: 'local', email: 'local@htf', name: 'Local Operator' },
  workspace: { id: 'ws-local', name: 'HTF Workspace' },
  capabilities: { auth: 'development', database: true, files: false } as any,
} as Me

const emptySnapshot: any = {
  generatedAt: 0, controls: { paused: false, pauseBuys: false },
  config: { symbols: [], timeframe: '1m' }, markets: [], pins: [],
  read: { regime: '—', markets: [], pins: [], inferences: [], proposals: [], nextMove: {}, company: {}, screened: {} },
  screenerStats: { accepted: 0, rejected: {} }, learning: { weights: { samples: 0, brierSum: 0 }, brier: null },
  connected: { stream: false, lastPollAt: null, errors: [] }, agentPipeline: null,
}

async function fetchSnapshot(focus?: string) {
  const snap = await apiFetch<any>(`/snapshot${focus ? `?focus=${encodeURIComponent(focus)}` : ''}`)
  await mirrorSnapshot(snap)
  return snap
}

export function useRuntimeSnapshot(focus?: string) {
  const live = useLiveVersion()
  const q = useQuery({
    queryKey: ['runtime-snapshot', focus, live],
    queryFn: () => fetchSnapshot(focus),
    refetchInterval: 3000,
    staleTime: 1500,
  })
  return (q.data ?? emptySnapshot) as any
}

export const useMe = () => useQuery({ queryKey: ['me'], queryFn: async () => (await apiFetch<Me>('/me')) ?? defaultMe, retry: false, staleTime: 60_000 })

export const useEnvironment = (focus?: string) => {
  const live = useLiveVersion()
  return useQuery({
    queryKey: ['environment', focus, live],
    queryFn: () => fetchSnapshot(focus),
    refetchInterval: 3000,
    staleTime: 1500,
  })
}

export const useEnvironmentTrace = (focus?: string) => {
  const live = useLiveVersion()
  return useQuery({
    queryKey: ['environment-trace', focus, live],
    queryFn: async () => {
      const snap = await fetchSnapshot(focus)
      const symbol = focus || snap?.config?.symbols?.[0]
      const critic = snap?.agentPipeline?.symbols?.[symbol]?.critic || snap?.agentPipeline?.globalCritic
      return {
        traces: [],
        calibration: {
          resolved: critic?.samples ?? snap?.learning?.weights?.samples ?? 0,
          brier: snap?.learning?.brier ?? null,
          baseline: 0.25, bins: [], latest: critic?.history ?? [],
        },
      }
    },
    refetchInterval: 5000,
  })
}

export const useHarvesterConfig = () => useQuery({
  queryKey: ['harvester-config'],
  queryFn: () => apiFetch<any>('/harvester/config'),
})

export const saveHarvesterConfig = async (cfg: any) => {
  await apiFetch('/harvester/config', { method: 'PUT', json: cfg || {} })
  return { ok: true }
}
export const startHarvester = async () => { await apiFetch('/harvester/start', { method: 'POST' }); return { ok: true } }
export const stopHarvester = async () => { await apiFetch('/harvester/stop', { method: 'POST' }); return { ok: true } }
export const runLearningNow = async () => apiFetch('/learning/run', { method: 'POST' })

export const useStrategies = () => useQuery({
  queryKey: ['strategies'],
  queryFn: async () => {
    const data = await apiFetch<any>('/strategies')
    return {
      strategies: (data?.strategies ?? []) as Strategy[],
      symbols: (data?.symbols ?? []) as SymbolMeta[],
      timeframes: (data?.timeframes ?? []) as { key: Timeframe; label: string }[],
    }
  },
  staleTime: 60_000,
})

export const useBots = () => useQuery({
  queryKey: ['bots'],
  queryFn: async () => ({ items: (await apiFetch<any>('/bots'))?.items ?? [] as Bot[] }),
})

export const useBot = (id?: string) => useQuery({
  queryKey: ['bot', id],
  queryFn: async () => {
    if (!id) return { bot: null, positions: [] as Position[], trades: [] as Trade[], events: [] as BotEvent[], equity: [] as EquityPoint[] }
    return await apiFetch<any>(`/bots/${encodeURIComponent(id)}`)
  },
  enabled: Boolean(id),
})

export const useDashboard = (_days = 30) => {
  const live = useLiveVersion()
  return useQuery({
    queryKey: ['dashboard', _days, live],
    queryFn: async () => (await apiFetch<Dashboard>('/dashboard')) as Dashboard,
    refetchInterval: 5000,
  })
}

export const useConnections = () => useQuery({
  queryKey: ['connections'],
  queryFn: async () => {
    const data = await apiFetch<any>('/connections')
    return { items: (data?.items ?? []) as Connection[], exchanges: (data?.exchanges ?? []) as string[] }
  },
})

// --- dynamic agent factory (CRITIC spawns specialists) ----------------------
export const useFactory = () => {
  const live = useLiveVersion()
  return useQuery({
    queryKey: ['agents-factory', live],
    queryFn: async () => await apiFetch<any>('/agents/factory'),
  })
}
export const spawnAgent = async (input: any) =>
  await apiFetch<any>('/agents/spawn', { method: 'POST', json: input || {} })

// --- extensions: custom tool + connector uploads ----------------------------
export const useExtensions = () => {
  const live = useLiveVersion()
  return useQuery({
    queryKey: ['extensions', live],
    queryFn: async () => await apiFetch<any>('/extensions'),
  })
}

async function uploadFile(path: string, file: File) {
  const body = new FormData()
  body.append('file', file)
  return await apiFetch<any>(path, { method: 'POST', body })
}
export const uploadTool = (url: string) =>
  apiFetch<any>('/upload/tool/github', { method: 'POST', json: { url } })
export const uploadConnector = (file: File) => uploadFile('/upload/connector', file)
export const invokeTool = (key: string, input?: any) =>
  apiFetch<any>(`/tools/${encodeURIComponent(key)}/invoke`, { method: 'POST', json: input || {} })
export const deleteTool = async (key: string) => {
  await apiFetch<any>(`/tools/${encodeURIComponent(key)}`, { method: 'DELETE' })
  return { ok: true }
}

export const useToolbox = () => {
  const live = useLiveVersion()
  return useQuery({
    queryKey: ['toolbox', live],
    queryFn: async () => {
      const data = await apiFetch<any>('/toolbox')
      return {
        items: data?.items ?? [], bookCoverage: data?.bookCoverage ?? 0,
        tools: data?.tools ?? [], uploaded: data?.uploaded ?? [], strategies: data?.strategies ?? [],
        connectors: data?.connectors ?? [],
      }
    },
  })
}

export const useBook = () => {
  const live = useLiveVersion()
  return useQuery({
    queryKey: ['book', live],
    queryFn: async () => ({ items: (await apiFetch<any>('/book'))?.items ?? [] as BookEntry[] }),
  })
}

export const useBookSignals = () => {
  const live = useLiveVersion()
  return useQuery({
    queryKey: ['book-signals', live],
    queryFn: async () => ({ items: (await apiFetch<any>('/book/signals'))?.items ?? [] }),
    refetchInterval: 8000,
  })
}

export const createPlan = async (draft: any) => {
  const res = await apiFetch<any>('/plans', { method: 'POST', json: draft || {} })
  return { playbook: res?.playbook }
}
export const deletePlan = async (id: string) => {
  await apiFetch(`/plans/${encodeURIComponent(id)}`, { method: 'DELETE' })
  return { ok: true }
}
export const assignPlan = async (regime: string, playbookId: string) => {
  await apiFetch('/book/assign', { method: 'POST', json: { regime, playbookId } })
  return { ok: true }
}
export const clearBookEntry = async (regime: string) => {
  await apiFetch('/book/clear', { method: 'POST', json: { regime } })
  return { ok: true }
}
export const executePlan = async (input: any) => {
  const res = await apiFetch<any>('/book/execute', { method: 'POST', json: input || {} })
  return { executed: res?.executed }
}

export const useBotEdge = () => {
  const live = useLiveVersion()
  return useQuery({
    queryKey: ['bot-edge', live],
    queryFn: async () => (await apiFetch<any>('/bot-edge'))?.items ?? [] as BotEdge[],
    refetchInterval: 10000,
  })
}

export const useFleetPatterns = () => {
  const live = useLiveVersion()
  return useQuery({
    queryKey: ['fleet-patterns', live],
    queryFn: async () => (await apiFetch<any>('/fleet-patterns'))?.items ?? [],
    refetchInterval: 10000,
  })
}

export const patchBot = async (id: string, patch: any) => {
  const res = await apiFetch<any>(`/bots/${encodeURIComponent(id)}`, { method: 'PATCH', json: patch || {} })
  return { bot: res?.bot }
}

export const optimizeTraining = async (input: any) => {
  const payload = { ...(input || {}) }
  if (!payload.label && payload.botId) payload.label = payload.botId
  return await apiFetch<any>('/training/optimize', { method: 'POST', json: payload })
}

export const useBacktests = () => {
  const live = useLiveVersion()
  return useQuery({
    queryKey: ['backtests', live],
    queryFn: async () => {
      const data = await apiFetch<any>('/backtests')
      return { items: (data?.items ?? []) as Backtest[], sim: data?.sim ?? { total: 1_000_000, used: 0, available: 1_000_000, limit: 1_000_000 } }
    },
  })
}

export const useBacktest = (id?: string) => useQuery({
  queryKey: ['backtest', id],
  queryFn: async () => {
    if (!id) return null
    return await apiFetch<any>(`/backtests/${encodeURIComponent(id)}`)
  },
  enabled: Boolean(id),
})
export const useBacktestDetail = (id?: string) => useBacktest(id)

export const useBacktestMarket = (id?: string) => useQuery({
  queryKey: ['backtest-market', id],
  queryFn: async () => {
    if (!id) return { candles: [], bars: 0 }
    return await apiFetch<any>(`/backtests/${encodeURIComponent(id)}/market`)
  },
  enabled: Boolean(id),
})

export const usePaperBook = () => {
  const live = useLiveVersion()
  return useQuery({ queryKey: ['paper-book', live], queryFn: async () => await apiFetch<any>('/paper-book'), refetchInterval: 5000 })
}

export const useMarket = () => {
  const live = useLiveVersion()
  return useQuery({
    queryKey: ['market', live],
    queryFn: async () => await apiFetch<any>('/market'),
    refetchInterval: 5000,
  })
}

export const useMarketSeries = (symbol?: string) => useQuery({
  queryKey: ['market-series', symbol],
  queryFn: async () => (await apiFetch<any>(`/bars?symbol=${encodeURIComponent(symbol || '')}`))?.items ?? [],
  enabled: Boolean(symbol),
  refetchInterval: 5000,
})

export const usePortfolio = () => {
  const live = useLiveVersion()
  return useQuery({ queryKey: ['portfolio', live], queryFn: async () => (await apiFetch<Portfolio>('/portfolio')) as Portfolio, refetchInterval: 5000 })
}

export const useSearch = (q: string) => useQuery({
  queryKey: ['search', q],
  queryFn: async () => (await apiFetch<SearchResults>(`/search?q=${encodeURIComponent(q)}`)) as SearchResults,
  enabled: q.trim().length > 0,
})

export const useApiMutation = (fn: any, keys?: any, opts?: any) => {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: fn,
    onSuccess: async (...a: any[]) => {
      if (Array.isArray(keys)) for (const k of keys) await qc.invalidateQueries({ queryKey: [k] })
      await qc.invalidateQueries()
      opts?.onSuccess?.(...a)
    },
    onError: opts?.onError,
  })
}

export const useCustomStrategies = () => {
  const live = useLiveVersion()
  return useQuery({
    queryKey: ['custom-strategies', live],
    queryFn: async () => ({ items: ((await apiFetch<any>('/custom-strategies'))?.items ?? []) as CustomStrategySummary[] }),
  })
}

export const useCustomStrategy = (id?: string) => useQuery({
  queryKey: ['custom-strategy', id],
  queryFn: async () => {
    if (!id) return null
    return await apiFetch<any>(`/custom-strategies/${encodeURIComponent(id)}`)
  },
  enabled: Boolean(id),
})

export const uploadCustomStrategy = async (rules: any) => {
  const res = await apiFetch<any>('/custom-strategies', { method: 'POST', json: rules || {} })
  return { strategy: res?.strategy, detail: res?.detail, durable: true }
}

export const deleteCustomStrategy = async (id: string) => {
  const res = await apiFetch<any>(`/custom-strategies/${encodeURIComponent(id)}`, { method: 'DELETE' })
  return { ok: true as const, removed: res?.removed ?? 0 }
}

export const useBotAccuracy = (id?: string) => useQuery({
  queryKey: ['bot-accuracy', id],
  queryFn: async () => (id ? await apiFetch<any>(`/bots/${encodeURIComponent(id)}/accuracy`) : null),
  enabled: Boolean(id),
})
export const useBotPatterns = (_id?: string) => useQuery({ queryKey: ['bot-patterns', _id], queryFn: async () => null as any, enabled: false })
export const useInstruments = () => useQuery({ queryKey: ['instruments'], queryFn: async () => (await apiFetch<any>('/instruments')) })
export const useCandles = (symbol?: string) => useQuery({
  queryKey: ['candles', symbol],
  queryFn: async () => (await apiFetch<any>(`/candles?symbol=${encodeURIComponent(symbol || '')}`)) ?? [],
  enabled: Boolean(symbol),
})

export const signOut = async () => {}
export const useSignOut = () => ({ mutate: () => {}, isPending: false } as any)
export const addDemoConnections = async () => await apiFetch<any>('/connections/add-demo', { method: 'POST' })
export const deleteConnection = async (_id: string) => {
  await apiFetch(`/connections/${encodeURIComponent(_id)}`, { method: 'DELETE' })
  return { grounded: 0 }
}
export const refreshInstrumentMaster = async () => ({ contracts: 0 })
export const testConnection = async (id?: string) => await apiFetch<any>('/connections/test', { method: 'POST', json: { id } })
export const useInstrumentMaster = () => useQuery({ queryKey: ['instrument-master'], queryFn: async () => ({ contracts: 0, syncedAt: null, ttlMs: 0, underlyings: [] } as any) })
export const adjustFunding = async (id: string, amount: number) => {
  await apiFetch(`/bots/${encodeURIComponent(id)}/funding`, { method: 'POST', json: { amount } })
  return {}
}
export const controlBot = async (id: string, action: string) => {
  await apiFetch(`/bots/${encodeURIComponent(id)}/action`, { method: 'POST', json: { action } })
  return {}
}
export type BotPatch = any
export type OptimizeResult = any
export type OptimizeRunRow = any

export const usePlans = () => useQuery({ queryKey: ['plans'], queryFn: async () => ({ items: (await apiFetch<any>('/plans'))?.items ?? [] }) })
export const useTrainingStatus = () => {
  const live = useLiveVersion()
  return useQuery({
    queryKey: ['training-status', live],
    queryFn: async () => {
      const snap = await fetchSnapshot()
      return { learning: snap.learning, bars: (snap.markets || []).reduce((s: number, m: any) => s + Number(m.bars || 0), 0), symbols: (snap.markets || []).length }
    },
  })
}
export const usePortfolioBots = () => useQuery({ queryKey: ['portfolio-bots'], queryFn: async () => ({ items: (await apiFetch<any>('/bots'))?.items ?? [] }) })
export const useConnectionsList = useConnections
export const useStrategiesList = useStrategies

export const runBacktest = async (input: any) => {
  const payload = { ...(input || {}) }
  if (payload.botId && !payload.symbol) payload.botId = payload.botId
  return await apiFetch<any>('/backtests/run', { method: 'POST', json: payload })
}

export const fetchMarketHistory = async (symbol: string, timeframe?: any) => {
  const tf = typeof timeframe === 'string' ? timeframe : timeframe?.key || timeframe?.timeframe
  const data = await apiFetch<any>(`/bars?symbol=${encodeURIComponent(symbol)}${tf ? `&tf=${encodeURIComponent(tf)}` : ''}`)
  const items = data?.items ?? []
  return {
    candles: items.map((b: any) => ({ t: b.t, o: b.o, h: b.h, l: b.l, c: b.c, v: b.v ?? 0 })),
    bars: items.length,
  }
}

export const createBot = async (input: any) => await apiFetch<any>('/bots', { method: 'POST', json: input || {} })
export const updateBot = async (id: string, input: any) => patchBot(id, input)
export const botAction = async (id: string, action: string) => controlBot(id, action)
export const launchBot = async (input: any) => await apiFetch<any>('/bots', { method: 'POST', json: input || {} })
export const importBots = async (input: any) => {
  const bots = Array.isArray(input?.bots) ? input.bots : []
  for (const bot of bots) await apiFetch('/bots', { method: 'POST', json: bot })
  return { imported: bots.length, errors: [] }
}
export const importBotsFromGithub = async (_url: string) => ({ imported: 0, errors: ['Remote bot import is not enabled in the backend. Upload exported bot JSON instead.'] })
export const createConnection = async (_input: any) => ({})
export const updateConnection = async (_id: string, _input: any) => ({})
export const uploadConnections = async (_input: any) => ({})
export type BacktestInput = any
export type ImportIntent = any
export type LaunchInput = any

export const deleteBacktest = async (id: string) => {
  await apiFetch(`/backtests/${encodeURIComponent(id)}`, { method: 'DELETE' })
  return { ok: true }
}
export const deleteBot = async (id: string) => {
  await apiFetch(`/bots/${encodeURIComponent(id)}`, { method: 'DELETE' })
  return { ok: true }
}

export const useRunBacktest = () => {
  const qc = useQueryClient()
  return useMutation({ mutationFn: runBacktest, onSuccess: async () => { await qc.invalidateQueries() } })
}
export const useCreateBot = () => useMutation({ mutationFn: createBot })
export const useUpdateBot = () => useMutation({ mutationFn: (args: any) => updateBot(args.id, args.patch ?? args) })
export const useDeleteBot = () => useMutation({ mutationFn: deleteBot })
export const useBotAction = () => useMutation({ mutationFn: (args: any) => botAction(args.id, args.action) })
export const useCreateConnection = () => ({ mutate: () => {}, mutateAsync: async () => ({}), isPending: false } as any)
export const useDeleteConnection = () => ({ mutate: () => {}, mutateAsync: async () => ({}), isPending: false } as any)
export const useSeedDemo = () => ({ mutate: () => {}, mutateAsync: async () => ({}), isPending: false } as any)
export const useClearDemo = () => ({ mutate: () => {}, mutateAsync: async () => ({}), isPending: false } as any)
export type BookSignal = any
