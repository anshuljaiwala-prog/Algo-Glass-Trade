// @ts-nocheck
import { useSyncExternalStore } from 'react'
import type { Me } from '../../shared_htf/types'

export const analyticsConfigured = false
let consent = true
const listeners = new Set<() => void>()
export const getAnalyticsConsent = () => consent
export function setAnalyticsConsent(next: boolean) { consent = next; listeners.forEach((fn) => fn()) }
function subscribe(fn: () => void) { listeners.add(fn); return () => listeners.delete(fn) }
export function useAnalyticsConsent(): boolean { return useSyncExternalStore(subscribe, getAnalyticsConsent) }
export function capture(_event: string, _properties?: any) {}
export function identifyUser(_me: Me) {}
export function capturePageview(_path: string) {}
