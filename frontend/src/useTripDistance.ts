import { useEffect, useState } from 'react'
import { api } from './api/client'
import { maxRoadKm, plansAtDestination } from './state'
import type { Draft, TripDistance } from './types'

export function useTripDistance({ origin, region, travelMode, intercityMode }: Draft, enabled = true) {
  const [retryCount, setRetryCount] = useState(0)
  const [result, setResult] = useState<{ key: string; distance?: TripDistance; error?: string }>()
  const start = origin?.trim()
  const end = region?.trim()
  const key = enabled && !plansAtDestination(intercityMode) && start && start.length >= 2 && end && end.length >= 2 && travelMode
    ? JSON.stringify([start, end, travelMode, retryCount]) : null
  useEffect(() => {
    if (!key || !start || !end || !travelMode) return
    const controller = new AbortController()
    const timer = window.setTimeout(() => {
      void api.distance(start, end, travelMode, controller.signal)
        .then(distance => { if (!controller.signal.aborted) setResult({ key, distance }) })
        .catch(error => {
          if (!controller.signal.aborted) setResult({ key, error: error instanceof Error ? error.message : 'Chưa lấy được quãng đường.' })
        })
    }, 400)
    return () => { window.clearTimeout(timer); controller.abort() }
  }, [key, start, end, travelMode])
  const current = result?.key === key ? result : undefined
  const minimum = current?.distance ? current.distance.distanceMeters / 1000 : null
  const base = minimum === null ? null : Math.min(maxRoadKm, Math.max(10, Math.ceil(minimum / 10) * 10))
  const suggestions = base === null || (minimum ?? 0) > maxRoadKm
    ? [] : [base, base + 20, base + 50].filter(value => value <= maxRoadKm)
  return { distance: current?.distance, error: current?.error, pending: !!key && !current, minimum, suggestions, retry: () => setRetryCount(n => n + 1) }
}
