// Backend client for the Python expert-system core.
// The UI shell stays unchanged; this module is the transport/adapter boundary.
import { useEffect, useState } from 'react'
import {
  loadAppState, saveAppState, saveBars, saveCompany, savePins,
  defaultHarvesterConfig, type HistoricBar,
} from '../../env/db/stores'

const API_BASE = ((import.meta as any)?.env?.VITE_API_BASE_URL as string | undefined) || '/api'

export class ApiError extends Error {
  status: number
  code?: string
  constructor(status: number, message: string, code?: string) {
    super(message)
    this.status = status
    this.code = code
  }
}

export async function apiFetch<T = unknown>(path: string, init?: RequestInit & { json?: unknown }): Promise<T> {
  const { json, ...rest } = init || {}
  const headers: Record<string, string> = { ...(rest.headers as Record<string, string> | undefined) }
  let body = rest.body
  if (json !== undefined) {
    headers['content-type'] = 'application/json'
    body = JSON.stringify(json)
  }
  const res = await fetch(`${API_BASE}${path}`, { ...rest, headers, body })
  if (!res.ok) {
    let message = `${res.status} ${res.statusText}`
    try {
      const payload = await res.json()
      message = payload?.detail || payload?.error || message
    } catch { /* keep status text */ }
    throw new ApiError(res.status, message)
  }
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

// --- live events -------------------------------------------------------------
let version = 0
const listeners = new Set<() => void>()
let socket: WebSocket | null = null
let socketStarted = false
let reconnectTimer: any = null

function emit() {
  version += 1
  for (const fn of listeners) {
    try { fn() } catch { /* noop */ }
  }
}

function ensureSocket() {
  if (socketStarted || typeof window === 'undefined' || typeof WebSocket === 'undefined') return
  socketStarted = true
  const base = API_BASE.startsWith('http')
    ? API_BASE
    : `${window.location.protocol === 'https:' ? 'wss' : 'ws'}://${window.location.host}${API_BASE}`
  const url = `${base.replace(/\/$/, '')}/ws`
  const open = () => {
    try {
      socket = new WebSocket(url)
      socket.onmessage = () => emit()
      socket.onclose = () => {
        socket = null
        if (reconnectTimer) clearTimeout(reconnectTimer)
        reconnectTimer = setTimeout(open, 3000)
      }
      socket.onerror = () => { try { socket?.close() } catch { /* noop */ } }
    } catch {
      if (reconnectTimer) clearTimeout(reconnectTimer)
      reconnectTimer = setTimeout(open, 4000)
    }
  }
  open()
}

/** Re-render subscribers whenever the backend emits an event (or reconnects). */
export function useLiveVersion(): number {
  const [value, setValue] = useState(version)
  useEffect(() => {
    const fn = () => setValue(version)
    listeners.add(fn)
    ensureSocket()
    return () => { listeners.delete(fn) }
  }, [])
  return value
}

// --- IndexedDB mirror --------------------------------------------------------
// The Python backend is authoritative. The three browsers DBs stay as a
// write-through client cache: htf-app-db (state/config/weights/pipeline/pins),
// htf-historic-db (bars), htf-company-db (companies).
let lastReferenceSync = 0
let referenceSync: Promise<void> | null = null

/** Populate htf-historic-db and htf-company-db from the backend (throttled). */
async function ensureReferenceMirror(config: any) {
  if (Date.now() - lastReferenceSync < 60_000) return
  if (referenceSync) return referenceSync
  lastReferenceSync = Date.now()
  referenceSync = (async () => {
    try {
      const companies = await apiFetch<any>('/companies')
      await mirrorCompanies(companies?.items ?? [])
      const tf = config?.timeframe || '1m'
      for (const symbol of config?.symbols ?? []) {
        const bars = await apiFetch<any>(`/bars?symbol=${encodeURIComponent(symbol)}&tf=${encodeURIComponent(tf)}`)
        await mirrorBars(symbol, tf, bars?.items ?? [])
      }
    } catch { /* best-effort */ } finally { referenceSync = null }
  })()
  return referenceSync
}

export async function mirrorSnapshot(snap: any) {
  try {
    const existing = await loadAppState()
    const next = {
      ...existing,
      id: 'main',
      harvester: { ...defaultHarvesterConfig, ...(snap?.config || {}) },
      weights: { ...(existing.weights || {}), ...(snap?.learning?.weights ? { global: snap.learning.weights } : {}) },
      agentPipeline: snap?.agentPipeline ?? existing.agentPipeline ?? null,
    }
    await saveAppState(next)
    if (Array.isArray(snap?.pins) && snap.pins.length) await savePins(snap.pins)
    void ensureReferenceMirror(snap?.config)
  } catch { /* mirror is best-effort */ }
}

export async function mirrorBars(symbol: string, tf: string, bars: any[]) {
  if (!Array.isArray(bars) || bars.length === 0) return
  try {
    const rows: HistoricBar[] = bars.map((b: any) => ({
      symbol, tf, t: Number(b.t), o: Number(b.o), h: Number(b.h),
      l: Number(b.l), c: Number(b.c), v: Number(b.v ?? 0), source: String(b.source ?? 'backend'),
    })).filter((b) => Number.isFinite(b.c))
    await saveBars(rows)
  } catch { /* best-effort */ }
}

export async function mirrorCompanies(items: any[]) {
  if (!Array.isArray(items)) return
  try {
    for (const item of items) {
      if (!item?.ticker) continue
      await saveCompany({
        ticker: item.ticker,
        ownership: item.ownership ?? [],
        affiliations: item.affiliations ?? item.affiliation ?? [],
        profile: item.profile,
        updatedAt: Date.now(),
      } as any)
    }
  } catch { /* best-effort */ }
}

export async function loadBarsFor(symbol: string, timeframe: string, limit = 5000): Promise<any[]> {
  const data = await apiFetch<any>(`/bars?symbol=${encodeURIComponent(symbol)}&tf=${encodeURIComponent(timeframe)}`)
  const items = data?.items ?? []
  await mirrorBars(symbol, timeframe, items)
  return items.slice(-limit)
}

export const backendBase = API_BASE
