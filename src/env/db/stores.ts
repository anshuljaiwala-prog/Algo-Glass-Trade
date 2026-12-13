import { openDb, put, getAll, getByKey, putMany } from './idb'

/** Learned calibration weights mirrored from the Python core. */
export interface LearnedWeights {
  ownership: number
  anomaly: number
  news: number
  move: number
  samples: number
  brierSum: number
}

export interface HarvesterConfig {
  proxyBaseUrl: string
  alpaca: { enabled: boolean; wsPath: string; barsPath: string; keyId: string; secretKey: string; feed: string }
  finnhub: { enabled: boolean; newsPath: string; token: string; pollMs: number }
  sec: { enabled: boolean; basePath: string; userAgent: string }
  symbols: string[]
  timeframe: string
  screener: { minConfidence: number; dedupWindowMs: number; dedupThreshold: number }
}

export interface AppStateRecord {
  id: string
  harvester: HarvesterConfig
  weights: Record<string, LearnedWeights>
  bots: any[]
  toolbox: any
  plans: any[]
  bookOverrides: Record<string, string>
  backtests: any[]
  customStrategies: any[]
  agentPipeline?: any
}

export interface HistoricBar { symbol: string; tf: string; t: number; o: number; h: number; l: number; c: number; v: number; source: string }
export interface CompanyRecord { ticker: string; ownership: any[]; affiliations: string[]; profile?: any; updatedAt: number }
export interface PinRecord { id: string; ticker: string; title: string; summary: string; source: string; timestamp: number; impactLevel: string; sentiment: number; confidence?: number }

let appDb: IDBDatabase | null = null
let histDb: IDBDatabase | null = null
let companyDb: IDBDatabase | null = null

export async function getAppDb() {
  if (appDb) return appDb
  appDb = await openDb('htf-app-db', 1, (db) => {
    if (!db.objectStoreNames.contains('state')) db.createObjectStore('state', { keyPath: 'id' })
    if (!db.objectStoreNames.contains('pins')) db.createObjectStore('pins', { keyPath: 'id' })
  })
  return appDb
}
export async function getHistoricDb() {
  if (histDb) return histDb
  histDb = await openDb('htf-historic-db', 1, (db) => {
    if (!db.objectStoreNames.contains('bars')) {
      const s = db.createObjectStore('bars', { keyPath: ['symbol', 'tf', 't'] })
      s.createIndex('symbol_tf', ['symbol', 'tf'])
    }
  })
  return histDb
}
export async function getCompanyDb() {
  if (companyDb) return companyDb
  companyDb = await openDb('htf-company-db', 1, (db) => {
    if (!db.objectStoreNames.contains('companies')) db.createObjectStore('companies', { keyPath: 'ticker' })
  })
  return companyDb
}

export const defaultHarvesterConfig: HarvesterConfig = {
  proxyBaseUrl: 'http://localhost:8787',
  alpaca: { enabled: true, wsPath: '/proxy/alpaca/stream', barsPath: '/proxy/alpaca/bars', keyId: '', secretKey: '', feed: 'iex' },
  finnhub: { enabled: true, newsPath: '/proxy/finnhub/news', token: '', pollMs: 60000 },
  sec: { enabled: true, basePath: '/proxy/sec', userAgent: 'HTF-Env contact@example.com' },
  symbols: ['AAPL', 'MSFT', 'NVDA'],
  timeframe: '1m',
  screener: { minConfidence: 0.5, dedupWindowMs: 3600000, dedupThreshold: 0.8 },
}

export async function loadAppState(): Promise<AppStateRecord> {
  const db = await getAppDb()
  const existing = await getByKey<AppStateRecord>(db, 'state', 'main')
  if (existing) {
    return {
      ...existing,
      harvester: { ...defaultHarvesterConfig, ...existing.harvester },
      bots: Array.isArray(existing.bots) ? existing.bots : [],
      toolbox: (existing as any).toolbox && typeof (existing as any).toolbox === 'object' ? (existing as any).toolbox : {},
      plans: Array.isArray((existing as any).plans) ? (existing as any).plans : [],
      bookOverrides: (existing as any).bookOverrides && typeof (existing as any).bookOverrides === 'object' ? (existing as any).bookOverrides : {},
      weights: existing.weights && typeof existing.weights === 'object' ? existing.weights : {},
      backtests: Array.isArray((existing as any).backtests) ? (existing as any).backtests : [],
      customStrategies: Array.isArray((existing as any).customStrategies) ? (existing as any).customStrategies : [],
      agentPipeline: (existing as any).agentPipeline && typeof (existing as any).agentPipeline === 'object' ? (existing as any).agentPipeline : null,
    }
  }
  const init: AppStateRecord = { id: 'main', harvester: defaultHarvesterConfig, weights: {}, bots: [], toolbox: {}, plans: [], bookOverrides: {}, backtests: [], customStrategies: [], agentPipeline: null }
  await put(db, 'state', init)
  return init
}

export async function saveAppState(state: AppStateRecord): Promise<void> {
  const db = await getAppDb()
  await put(db, 'state', state)
}

export async function saveBars(bars: HistoricBar[]): Promise<void> {
  const db = await getHistoricDb()
  await putMany(db, 'bars', bars)
}
export async function loadBars(symbol: string, tf: string): Promise<HistoricBar[]> {
  const db = await getHistoricDb()
  const all = await getAll<HistoricBar>(db, 'bars')
  return all.filter((b) => b.symbol === symbol && b.tf === tf).sort((a, b) => a.t - b.t)
}
export async function saveCompany(record: CompanyRecord): Promise<void> {
  const db = await getCompanyDb()
  await put(db, 'companies', record)
}
export async function loadCompanies(): Promise<CompanyRecord[]> {
  const db = await getCompanyDb()
  return getAll<CompanyRecord>(db, 'companies')
}
export async function savePins(pins: PinRecord[]): Promise<void> {
  const db = await getAppDb()
  await putMany(db, 'pins', pins)
}
export async function loadPins(): Promise<PinRecord[]> {
  const db = await getAppDb()
  return getAll<PinRecord>(db, 'pins')
}
