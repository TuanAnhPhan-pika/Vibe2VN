/// <reference types="vite/client" />
import { useEffect, useMemo, useRef, useState } from 'react'
import { ExternalLink } from 'lucide-react'
import { importLibrary, setOptions } from '@googlemaps/js-api-loader'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import * as maplibregl from 'maplibre-gl'
import maplibreglWorkerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?url'
import 'maplibre-gl/dist/maplibre-gl.css'

maplibregl.setWorkerUrl(maplibreglWorkerUrl)
import { API_BASE } from '../api/client'
import { resolveFlightAirports } from '../data/airports'
import { clock, km, placeAddress } from '../state'
import type { Location, Plan, RouteLeg, Stop } from '../types'

type IntercityIntro = {
  mode: 'flight' | 'train' | 'ferry' | 'bus'
  from: [number, number]
  to: [number, number]
  fromBadge: string
  toBadge: string
}

type Day = Plan['days'][number]
type Pin = { label: string; title: string; location: Location; time: string; activities: string[]; address?: string }
type MapDay = { pins: Pin[]; legs: RouteLeg[]; legTargets: string[]; mock: boolean }
type MapControls = { focus: (label: string) => void; dispose: () => void }
const routeColor = '#0f766e'
const tileUrl = import.meta.env.VITE_OSM_TILE_URL || 'https://tile.openstreetmap.org/{z}/{x}/{y}.png'
const googleKey = import.meta.env.VITE_GOOGLE_MAPS_BROWSER_KEY
const authError = 'vibe-google-map-auth-error'
let googleConfigured = false
let googleAuthFailed = false
let goongStyleCache: maplibregl.StyleSpecification | null | undefined
let goongStylePromise: Promise<maplibregl.StyleSpecification | null> | null = null

async function loadGoongStyle(): Promise<maplibregl.StyleSpecification | null> {
  if (goongStyleCache !== undefined) return goongStyleCache
  if (goongStylePromise) return goongStylePromise
  goongStylePromise = (async () => {
    try {
      const res = await fetch(`${API_BASE}/api/map/goong-style`)
      if (!res.ok) {
        goongStyleCache = null
        return null
      }
      goongStyleCache = await res.json() as maplibregl.StyleSpecification
      return goongStyleCache
    } catch {
      return null
    } finally {
      goongStylePromise = null
    }
  })()
  return goongStylePromise
}

function stopActivities(plan: Plan, stop: Stop) {
  const indices = stop.place.groupOffer?.matchedIndices ?? (stop.matchedActivityIndex == null ? [] : [stop.matchedActivityIndex])
  return indices.map(i => plan.dna.activities?.[i]?.name).filter((name): name is string => Boolean(name))
}

function dayModel(plan: Plan, day: Day): MapDay {
  const pins: Pin[] = day.stops.map((stop, index) => ({
    label: String(index + 1), title: stop.place.name, location: stop.place.location,
    address: placeAddress(stop.place) || 'Chưa có địa chỉ từ nguồn',
    time: clock(stop.arriveAt) + '–' + clock(stop.departAt), activities: stopActivities(plan, stop),
  }))
  const lastLeg = day.endLeg ?? day.returnLeg
  const legs = [...day.stops.map(stop => stop.leg), ...(lastLeg ? [lastLeg] : [])]
  const points = [plan.originPoint, plan.destinationPoint]
  const start = points.find(point => point?.id === legs[0]?.fromPlaceId)
  const end = points.find(point => point?.id === lastLeg?.toPlaceId)
  const endLabel = end && end.id !== start?.id ? 'K' : 'Đ'
  const legTargets = [...day.stops.map((_, index) => String(index + 1)), ...(lastLeg ? [endLabel] : [])]
  const endTime = lastLeg?.durationSeconds != null
    ? clock(new Date(Date.parse(lastLeg.departureTime) + lastLeg.durationSeconds * 1000).toISOString()) : ''
  if (start && legs[0]) {
    pins.unshift({
      label: 'Đ', title: start.name, location: start.location,
      time: 'Xuất phát ' + clock(legs[0].departureTime) + (end?.id === start.id && endTime ? ' · về ' + endTime : ''),
      activities: [],
    })
  }
  if (end && end.id !== start?.id) {
    pins.push({ label: 'K', title: end.name, location: end.location, time: 'Đến ' + endTime, activities: [] })
  }
  return { pins, legs, legTargets, mock: plan.dataStatus === 'fixture' }
}

function allDaysModel(plan: Plan): MapDay {
  const pins: Pin[] = []
  const legs: RouteLeg[] = []
  const legTargets: string[] = []
  let seq = 1
  for (const day of plan.days) {
    for (const stop of day.stops) {
      const label = String(seq++)
      pins.push({
        label,
        title: stop.place.name,
        location: stop.place.location,
        address: placeAddress(stop.place) || 'Chưa có địa chỉ từ nguồn',
        time: `Ngày ${day.day} · ${clock(stop.arriveAt)}–${clock(stop.departAt)}`,
        activities: stopActivities(plan, stop),
      })
      legs.push(stop.leg)
      legTargets.push(label)
    }
  }
  const finalDay = plan.days.at(-1)
  const lastLeg = finalDay ? (finalDay.endLeg ?? finalDay.returnLeg) : null
  const points = [plan.originPoint, plan.destinationPoint]
  const start = points.find(point => point?.id === legs[0]?.fromPlaceId)
  const end = points.find(point => point?.id === lastLeg?.toPlaceId)
  const endLabel = end && end.id !== start?.id ? 'K' : 'Đ'
  if (lastLeg) {
    legs.push(lastLeg)
    legTargets.push(endLabel)
  }
  const endTime = lastLeg?.durationSeconds != null
    ? clock(new Date(Date.parse(lastLeg.departureTime) + lastLeg.durationSeconds * 1000).toISOString()) : ''
  if (start && legs[0]) {
    pins.unshift({
      label: 'Đ', title: start.name, location: start.location,
      time: 'Xuất phát ' + clock(legs[0].departureTime) + (end?.id === start.id && endTime ? ' · về ' + endTime : ''),
      activities: [],
    })
  }
  if (end && end.id !== start?.id) {
    pins.push({ label: 'K', title: end.name, location: end.location, time: 'Đến ' + endTime, activities: [] })
  }
  return { pins, legs, legTargets, mock: plan.dataStatus === 'fixture' }
}

function popup(pin: Pin) {
  const body = document.createElement('div')
  body.className = 'map-popup'
  const name = document.createElement('strong')
  name.textContent = pin.title
  body.append(name)
  if (pin.address) {
    const address = document.createElement('p')
    address.textContent = pin.address
    body.append(address)
  }
  const time = document.createElement('p')
  time.textContent = pin.time
  body.append(time)
  if (pin.activities.length) {
    const list = document.createElement('ul')
    for (const activity of pin.activities) {
      const item = document.createElement('li')
      item.textContent = activity
      list.append(item)
    }
    body.append(list)
  } else if (/^\d+$/.test(pin.label)) {
    const visit = document.createElement('p')
    visit.textContent = 'Ghé địa điểm theo lịch.'
    body.append(visit)
  }
  return body
}

const leafletPoint = ({ lat, lng }: Location): L.LatLngTuple => [lat, lng]

type OpenMapOptions = {
  animate?: boolean
  onStopReached?: (stopNumber: number) => Promise<void> | void
  onAnimationComplete?: () => void
}

function legLatLngs(leg: RouteLeg, fromPin?: Pin, toPin?: Pin): L.LatLngTuple[] {
  const pts: L.LatLngTuple[] = []
  if (leg.geometry?.length) {
    for (const line of leg.geometry) {
      for (const p of line) pts.push(leafletPoint(p))
    }
  }
  if (pts.length < 2 && fromPin && toPin) {
    return [leafletPoint(fromPin.location), leafletPoint(toPin.location)]
  }
  return pts
}

function interpolatePath(pts: L.LatLngTuple[], t: number): L.LatLngTuple[] {
  if (pts.length <= 1 || t <= 0) return pts.slice(0, 1)
  if (t >= 1) return pts
  const coords = pts.map(([lat, lng]) => [lng, lat] as [number, number])
  return slicePolyline(coords, t).map(([lng, lat]) => [lat, lng] as L.LatLngTuple)
}

function renderOpenMap(container: HTMLElement, model: MapDay, options?: OpenMapOptions): MapControls {
  const map = L.map(container)
  const requireModifier = (event: WheelEvent) => {
    // Leave the browser's normal scroll action enabled while blocking Leaflet's wheel handler.
    if (!event.ctrlKey && !event.metaKey) event.stopImmediatePropagation()
  }
  container.addEventListener('wheel', requireModifier, { capture: true, passive: true })
  const attribution = '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
  L.tileLayer(tileUrl, { attribution, maxZoom: 19 }).addTo(map)
  const bounds = L.latLngBounds(model.pins.map(pin => leafletPoint(pin.location)))
  const staticPolylines: L.Polyline[] = []
  const shouldAnimate = Boolean(options?.animate && model.legs.length > 0)

  if (!shouldAnimate) {
    for (const leg of model.legs) {
      if (!leg.geometry?.length) continue
      const path = L.polyline(leg.geometry.map(line => line.map(leafletPoint)), {
        color: routeColor, weight: 5, opacity: 0.87,
      }).addTo(map)
      staticPolylines.push(path)
      bounds.extend(path.getBounds())
    }
    if (model.mock && model.pins.length > 1) {
      const positions = model.pins.map(pin => leafletPoint(pin.location))
      if (model.legs.at(-1)?.toPlaceId === model.legs[0]?.fromPlaceId) positions.push(positions[0])
      L.polyline(positions, { color: routeColor, weight: 4, dashArray: '7 7' }).addTo(map)
    }
  } else {
    for (const leg of model.legs) {
      if (!leg.geometry?.length) continue
      for (const line of leg.geometry) {
        for (const pt of line) bounds.extend(leafletPoint(pt))
      }
    }
  }

  const markers = new Map<string, L.Marker>()
  const pinMap = new Map<string, Pin>()
  for (const pin of model.pins) {
    pinMap.set(pin.label, pin)
    const marker = L.marker(leafletPoint(pin.location), {
      title: pin.title, alt: pin.title,
      icon: L.divIcon({ className: 'route-map-pin', html: pin.label, iconSize: [32, 32], iconAnchor: [16, 16], popupAnchor: [0, -16] }),
    }).addTo(map).bindPopup(popup(pin))
    const el = marker.getElement()
    el?.setAttribute('aria-label', 'Mốc ' + pin.label + ' · ' + pin.title)
    if (shouldAnimate && pin.label !== 'Đ' && el) {
      el.style.opacity = '0'
      el.style.transition = 'opacity 220ms ease'
    }
    markers.set(pin.label, marker)
  }

  const fit = () => map.fitBounds(bounds, { padding: [28, 28], maxZoom: 15, animate: false })
  const firstPin = pinMap.get('Đ') ?? model.pins[0]
  if (shouldAnimate && firstPin) {
    const firstLeg = model.legs[0]
    const firstEndPin = pinMap.get(model.legTargets[0] ?? '') ?? model.pins[1]
    const roughFirst = firstEndPin
      ? Math.hypot(firstEndPin.location.lng - firstPin.location.lng, firstEndPin.location.lat - firstPin.location.lat)
      : 0
    const initialZoom = (firstLeg?.distanceMeters != null ? firstLeg.distanceMeters > 30_000 : roughFirst > 0.27) ? 11 : 14.2
    map.setView(leafletPoint(firstPin.location), initialZoom, { animate: false })
    window.requestAnimationFrame(() => {
      map.invalidateSize({ pan: false })
    })
  } else {
    fit()
    window.requestAnimationFrame(() => {
      map.invalidateSize({ pan: false })
      fit()
    })
  }
  const size = new ResizeObserver(() => map.invalidateSize({ pan: false }))
  size.observe(container)

  let cancelled = false
  let rafId = 0
  let timerId = 0
  let movingDot: L.CircleMarker | null = null
  const animPolylines: L.Polyline[] = []

  const revealAll = () => {
    for (const marker of markers.values()) {
      const el = marker.getElement()
      if (el) {
        el.style.opacity = '1'
        el.classList.remove('is-active')
      }
    }
  }

  const cancelAnimation = (skipDrawRemaining = false) => {
    cancelled = true
    if (rafId) {
      window.cancelAnimationFrame(rafId)
      rafId = 0
    }
    if (timerId) {
      window.clearTimeout(timerId)
      timerId = 0
    }
    movingDot?.remove()
    movingDot = null
    revealAll()
    if (!skipDrawRemaining && shouldAnimate && staticPolylines.length === 0) {
      for (const p of animPolylines) p.remove()
      for (const leg of model.legs) {
        if (!leg.geometry?.length) continue
        staticPolylines.push(
          L.polyline(leg.geometry.map(line => line.map(leafletPoint)), {
            color: routeColor, weight: 5, opacity: 0.87,
          }).addTo(map),
        )
      }
    }
  }

  const waitMs = (ms: number) => new Promise<boolean>(resolve => {
    if (cancelled) { resolve(false); return }
    timerId = window.setTimeout(() => {
      timerId = 0
      resolve(!cancelled)
    }, ms)
  })

  if (shouldAnimate) {
    map.on('dragstart', () => cancelAnimation(false))
    void (async () => {
      await waitMs(220)
      if (cancelled) return
      const startPin = pinMap.get('Đ') ?? model.pins[0]
      if (startPin) {
        movingDot = L.circleMarker(leafletPoint(startPin.location), {
          radius: 7,
          color: '#ffffff',
          weight: 2.5,
          fillColor: routeColor,
          fillOpacity: 1,
        }).addTo(map)
      }

      const visibleIndices = options?.onStopReached
        ? model.legs.map((_, idx) => idx).filter(idx => /^\d+$/.test(model.legTargets[idx] ?? '') || idx === 0)
        : model.legs.map((_, idx) => idx)

      for (const i of visibleIndices) {
        if (cancelled) return
        const leg = model.legs[i]
        const targetLabel = model.legTargets[i]
        const prevLabel = i === 0 ? 'Đ' : model.legTargets[i - 1]
        const pts = legLatLngs(leg, pinMap.get(prevLabel), pinMap.get(targetLabel))
        if (pts.length >= 2) {
          const startPt = pts[0]
          const endPt = pts[pts.length - 1]
          const roughDeg = Math.hypot(endPt[1] - startPt[1], endPt[0] - startPt[0])
          const isLongLeg = leg.distanceMeters != null ? leg.distanceMeters > 30_000 : roughDeg > 0.27
          if (isLongLeg) {
            const legBounds = L.latLngBounds(pts)
            map.fitBounds(legBounds, { padding: [56, 56], maxZoom: 11, animate: false })
          }
          const startZoom = isLongLeg ? 11 : Math.max(13.8, Math.min(14.8, map.getZoom() || 14.2))
          const line = L.polyline([pts[0]], {
            color: routeColor,
            weight: 5,
            opacity: 0.92,
            dashArray: model.mock ? '7 7' : undefined,
          }).addTo(map)
          animPolylines.push(line)

          const duration = 1800
          await new Promise<void>(resolve => {
            const started = performance.now()
            const tick = (now: number) => {
              if (cancelled) { resolve(); return }
              const raw = Math.min(1, (now - started) / duration)
              const eased = raw < 0.5 ? 2 * raw * raw : 1 - Math.pow(-2 * raw + 2, 2) / 2
              const sub = interpolatePath(pts, eased)
              line.setLatLngs(sub)
              const tip = sub[sub.length - 1]
              movingDot?.setLatLng(tip)
              if (!isLongLeg) {
                const targetZoom = startZoom + (14.8 - startZoom) * eased
                map.setView(tip, targetZoom, { animate: false })
              }
              if (raw < 1) {
                rafId = window.requestAnimationFrame(tick)
              } else {
                rafId = 0
                resolve()
              }
            }
            rafId = window.requestAnimationFrame(tick)
          })
        }

        if (cancelled) return
        const targetMarker = markers.get(targetLabel)
        if (targetMarker) {
          const el = targetMarker.getElement()
          if (el) {
            el.style.opacity = '1'
            el.classList.add('is-active')
          }
          targetMarker.openPopup()
          if (/^\d+$/.test(targetLabel) && options?.onStopReached) {
            await options.onStopReached(Number(targetLabel))
          } else {
            await waitMs(450)
          }
          if (cancelled) return
          el?.classList.remove('is-active')
          targetMarker.closePopup()
        }
      }

      if (cancelled) return
      revealAll()
      movingDot?.remove()
      movingDot = null
      if (!options?.onStopReached) {
        fit()
        await waitMs(450)
      }
      if (!cancelled) options?.onAnimationComplete?.()
    })()
  }

  return {
    focus: label => {
      cancelAnimation()
      const marker = markers.get(label)
      if (!marker) { map.closePopup(); fit(); return }
      map.setView(marker.getLatLng(), 16, { animate: false })
      marker.openPopup()
    },
    dispose: () => {
      cancelAnimation(true)
      container.removeEventListener('wheel', requireModifier, true)
      size.disconnect()
      map.remove()
    },
  }
}

async function loadGoogleLibraries() {
  if (!googleConfigured) {
    setOptions({ key: googleKey, v: 'weekly', language: 'vi' })
    const googleWindow = window as Window & { gm_authFailure?: () => void }
    const previous = googleWindow.gm_authFailure
    googleWindow.gm_authFailure = () => {
      googleAuthFailed = true
      window.dispatchEvent(new Event(authError))
      previous?.()
    }
    googleConfigured = true
  }
  return Promise.all([importLibrary('maps'), importLibrary('marker'), importLibrary('geometry')])
}

function renderGoogleMap(
  container: HTMLElement, model: MapDay,
  [{ Map, InfoWindow, Polyline }, { AdvancedMarkerElement, PinElement }, { encoding }]: Awaited<ReturnType<typeof loadGoogleLibraries>>,
): MapControls {
  const map = new Map(container, {
    center: model.pins[0].location, zoom: 12, mapId: import.meta.env.VITE_GOOGLE_MAP_ID || 'DEMO_MAP_ID',
    gestureHandling: 'cooperative', streetViewControl: false, mapTypeControl: false,
  })
  const bounds = new google.maps.LatLngBounds()
  const info = new InfoWindow()
  const overlays: google.maps.Polyline[] = []
  for (const leg of model.legs) {
    const paths = leg.geometry ?? (leg.encodedPolyline ? [encoding.decodePath(leg.encodedPolyline)] : [])
    for (const path of paths) {
      for (const position of path) bounds.extend(position)
      overlays.push(new Polyline({ map, path, strokeColor: routeColor, strokeWeight: 5, strokeOpacity: 0.87 }))
    }
  }
  const markers = model.pins.map(pin => {
    bounds.extend(pin.location)
    const icon = new PinElement({ glyphText: pin.label, glyphColor: '#fff', background: routeColor, borderColor: '#fff' })
    const marker = new AdvancedMarkerElement({ map, position: pin.location, title: pin.title })
    marker.append(icon)
    const showPopup = () => {
      info.setContent(popup(pin))
      info.open({ map, anchor: marker })
    }
    marker.addListener('click', showPopup)
    return { pin, marker, showPopup }
  })
  const fit = () => {
    if (model.pins.length > 1 || overlays.length) map.fitBounds(bounds, 28)
  }
  fit()
  return {
    focus: label => {
      const match = markers.find(item => item.pin.label === label)
      if (!match) { info.close(); fit(); return }
      map.setCenter(match.pin.location)
      map.setZoom(16)
      match.showPopup()
    },
    dispose: () => {
      info.close()
      for (const { marker } of markers) { google.maps.event.clearInstanceListeners(marker); marker.map = null }
      for (const overlay of overlays) overlay.setMap(null)
      google.maps.event.clearInstanceListeners(map)
      container.replaceChildren()
    },
  }
}

function slicePolyline(coords: [number, number][], progress: number): [number, number][] {
  if (coords.length < 2 || progress <= 0) return coords.length ? [coords[0]] : []
  if (progress >= 1) return coords
  const dists: number[] = [0]
  let total = 0
  for (let i = 1; i < coords.length; i++) {
    const dx = coords[i][0] - coords[i - 1][0]
    const dy = coords[i][1] - coords[i - 1][1]
    total += Math.hypot(dx, dy)
    dists.push(total)
  }
  if (total <= 0) return [coords[0]]
  const target = total * progress
  const out: [number, number][] = [coords[0]]
  for (let i = 1; i < coords.length; i++) {
    if (dists[i] < target) {
      out.push(coords[i])
    } else {
      const segLen = dists[i] - dists[i - 1]
      const t = segLen > 0 ? (target - dists[i - 1]) / segLen : 0
      out.push([
        coords[i - 1][0] + (coords[i][0] - coords[i - 1][0]) * t,
        coords[i - 1][1] + (coords[i][1] - coords[i - 1][1]) * t,
      ])
      break
    }
  }
  return out
}

function buildCurvedArc(
  from: [number, number],
  to: [number, number],
  steps = 48,
  curvature = 0.18,
): [number, number][] {
  const dx = to[0] - from[0]
  const dy = to[1] - from[1]
  const midX = (from[0] + to[0]) / 2
  const midY = (from[1] + to[1]) / 2
  const ctrl: [number, number] = [midX - dy * curvature, midY + dx * curvature]
  const pts: [number, number][] = []
  for (let i = 0; i <= steps; i++) {
    const t = i / steps
    const u = 1 - t
    pts.push([
      u * u * from[0] + 2 * u * t * ctrl[0] + t * t * to[0],
      u * u * from[1] + 2 * u * t * ctrl[1] + t * t * to[1],
    ])
  }
  return pts
}

function segmentBearingDeg(a: [number, number], b: [number, number]): number {
  const dx = b[0] - a[0]
  const dy = b[1] - a[1]
  if (Math.abs(dx) < 1e-9 && Math.abs(dy) < 1e-9) return 0
  return (Math.atan2(dx, dy) * 180) / Math.PI
}

function createVehicleMarkerEl(mode: IntercityIntro['mode']): HTMLElement {
  const wrap = document.createElement('div')
  wrap.className = `route-vehicle-marker mode-${mode}`
  if (mode === 'flight') {
    // Upward-pointing plane SVG so rotation = bearingDeg aligns nose with flight direction
    wrap.innerHTML = `<svg width="24" height="24" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M21 16v-2l-8-5V3.5a1.5 1.5 0 0 0-3 0V9l-8 5v2l8-2.5V19l-2 1.5V22l3.5-1 3.5 1v-1.5L13 19v-5.5l8 2.5z"/></svg>`
  } else if (mode === 'ferry') {
    wrap.innerHTML = `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 21c.6.5 1.2 1 2.5 1 2.5 0 2.5-2 5-2 1.3 0 1.9.5 2.5 1 .6.5 1.2 1 2.5 1 2.5 0 2.5-2 5-2 1.3 0 1.9.5 2.5 1"/><path d="M19.38 20A11.6 11.6 0 0 0 21 14l-9-4-9 4c0 2.9.94 5.34 2.81 7.76"/><path d="M19 13V7a2 2 0 0 0-2-2H7a2 2 0 0 0-2 2v6"/><path d="M12 10v4"/><path d="M12 2v3"/></svg>`
  } else if (mode === 'train') {
    wrap.innerHTML = `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect width="16" height="16" x="4" y="3" rx="2"/><path d="M4 11h16"/><path d="M12 3v8"/><path d="m8 19-2 3"/><path d="m18 22-2-3"/><path d="M8 15h.01"/><path d="M16 15h.01"/></svg>`
  } else {
    wrap.innerHTML = `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8 6v6"/><path d="M15 6v6"/><path d="M2 12h19.6"/><path d="M18 18h3s.5-1.7.8-2.8c.1-.4.2-.8.2-1.2 0-.4-.1-.8-.2-1.2l-1.4-5C20.1 6.8 19.1 6 18 6H4a2 2 0 0 0-2 2v10h3"/><circle cx="7" cy="18" r="2"/><path d="M9 18h5"/><circle cx="16" cy="18" r="2"/></svg>`
  }
  return wrap
}

function renderGoongVectorMap(
  container: HTMLElement,
  model: MapDay,
  style: maplibregl.StyleSpecification,
  options?: {
    animate?: boolean
    intercityIntro?: IntercityIntro | null
    onStopReached?: (stopNumber: number) => Promise<void> | void
    onAnimationComplete?: () => void
  },
): MapControls {
  const first = model.pins[0]?.location ?? { lat: 11.94, lng: 108.44 }
  const map = new maplibregl.Map({
    container,
    style,
    center: [first.lng, first.lat],
    zoom: 12,
    attributionControl: false,
  })
  requestAnimationFrame(() => map.resize())
  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'top-right')
  const bounds = new maplibregl.LngLatBounds()
  for (const pin of model.pins) bounds.extend([pin.location.lng, pin.location.lat])

  const lineCoords: [number, number][][] = []
  for (const leg of model.legs) {
    if (!leg.geometry?.length) continue
    for (const seg of leg.geometry) {
      const coords = seg.map(pt => [pt.lng, pt.lat] as [number, number])
      if (coords.length >= 2) {
        lineCoords.push(coords)
        for (const c of coords) bounds.extend(c)
      }
    }
  }
  if (!lineCoords.length && model.pins.length > 1) {
    const fallbackCoords = model.pins.map(p => [p.location.lng, p.location.lat] as [number, number])
    lineCoords.push(fallbackCoords)
  }

  const legPaths: Array<{ coords: [number, number][]; toLabel: string; distanceMeters?: number | null }> = []
  for (let i = 0; i < model.legs.length; i++) {
    const leg = model.legs[i]
    const rawCoords = (leg.geometry ?? []).flatMap(seg => seg.map(pt => [pt.lng, pt.lat] as [number, number]))
    const toLabel = model.legTargets[i] ?? ''
    const toPin = model.pins.find(p => p.label === toLabel) ?? model.pins[i + 1]
    const fromPin = model.pins[i]
    const coords = rawCoords.length >= 2
      ? rawCoords
      : (fromPin && toPin
        ? [[fromPin.location.lng, fromPin.location.lat] as [number, number], [toPin.location.lng, toPin.location.lat] as [number, number]]
        : [])
    if (coords.length >= 2) {
      legPaths.push({ coords, toLabel, distanceMeters: leg.distanceMeters })
    }
  }

  const reduceMotion = typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches
  const shouldAnimate = Boolean(options?.animate && !reduceMotion && legPaths.length > 0)

  const markers = new Map<string, { marker: maplibregl.Marker; pop: maplibregl.Popup; el: HTMLElement; added: boolean }>()
  for (let i = 0; i < model.pins.length; i++) {
    const pin = model.pins[i]
    const el = document.createElement('button')
    el.type = 'button'
    el.className = 'route-map-pin'
    el.textContent = pin.label
    el.style.width = '32px'
    el.style.height = '32px'
    el.setAttribute('aria-label', 'Mốc ' + pin.label + ' · ' + pin.title)
    const pop = new maplibregl.Popup({ offset: 18, maxWidth: '280px' }).setDOMContent(popup(pin))
    const marker = new maplibregl.Marker({ element: el })
      .setLngLat([pin.location.lng, pin.location.lat])
      .setPopup(pop)
    const shouldShowNow = !shouldAnimate || i === 0
    if (shouldShowNow) marker.addTo(map)
    markers.set(pin.label, { marker, pop, el, added: shouldShowNow })
  }

  const revealPin = (label: string) => {
    const entry = markers.get(label)
    if (entry && !entry.added) {
      entry.marker.addTo(map)
      entry.added = true
    }
  }

  const revealAllPins = () => {
    for (const entry of markers.values()) {
      if (!entry.added) {
        entry.marker.addTo(map)
        entry.added = true
      }
    }
  }

  const fit = (duration = 0) => {
    if (!bounds.isEmpty()) map.fitBounds(bounds, { padding: 48, maxZoom: 15, duration })
  }

  let cancelled = false
  let rafId = 0
  let timeoutId = 0
  let movingDot: maplibregl.Marker | null = null
  let vehicleMarker: maplibregl.Marker | null = null
  const hubMarkers: maplibregl.Marker[] = []

  const clearIntercityOverlays = () => {
    vehicleMarker?.remove()
    vehicleMarker = null
    while (hubMarkers.length) hubMarkers.pop()?.remove()
    try {
      if (map.getLayer('vibe-intercity-arc-line')) map.removeLayer('vibe-intercity-arc-line')
      if (map.getSource('vibe-intercity-arc')) map.removeSource('vibe-intercity-arc')
    } catch {
      // Map may already be tearing down
    }
  }

  const clearPinHighlights = () => {
    for (const entry of markers.values()) {
      entry.el.classList.remove('is-active')
      if (entry.pop.isOpen()) entry.marker.togglePopup()
    }
  }

  const cancelAnimation = (skipSourceUpdate = false) => {
    if (cancelled) return
    cancelled = true
    if (rafId) cancelAnimationFrame(rafId)
    if (timeoutId) window.clearTimeout(timeoutId)
    clearPinHighlights()
    movingDot?.remove()
    movingDot = null
    clearIntercityOverlays()
    if (skipSourceUpdate) return
    revealAllPins()
    try {
      const src = map.getSource('vibe-route-animated') as maplibregl.GeoJSONSource | undefined
      if (src && lineCoords.length) {
        src.setData({
          type: 'Feature',
          properties: {},
          geometry: { type: 'MultiLineString', coordinates: lineCoords },
        })
      }
    } catch {
      // Map may already be tearing down
    }
  }

  if (!shouldAnimate) {
    fit(0)
  }

  map.on('load', () => {
    if (!shouldAnimate) {
      if (lineCoords.length) {
        map.addSource('vibe-route', {
          type: 'geojson',
          data: {
            type: 'Feature',
            properties: {},
            geometry: { type: 'MultiLineString', coordinates: lineCoords },
          },
        })
        map.addLayer({
          id: 'vibe-route-line',
          type: 'line',
          source: 'vibe-route',
          layout: { 'line-join': 'round', 'line-cap': 'round' },
          paint: {
            'line-color': routeColor,
            'line-width': 4.5,
            'line-opacity': 0.88,
            ...(model.mock ? { 'line-dasharray': [2, 2] } : {}),
          },
        })
      }
      return
    }

    map.addSource('vibe-route-animated', {
      type: 'geojson',
      data: {
        type: 'Feature',
        properties: {},
        geometry: { type: 'MultiLineString', coordinates: [] },
      },
    })
    map.addLayer({
      id: 'vibe-route-animated-line',
      type: 'line',
      source: 'vibe-route-animated',
      layout: { 'line-join': 'round', 'line-cap': 'round' },
      paint: {
        'line-color': routeColor,
        'line-width': 4.5,
        'line-opacity': 0.96,
      },
    })

    const dotEl = document.createElement('div')
    dotEl.className = 'route-moving-dot'
    movingDot = new maplibregl.Marker({ element: dotEl }).setLngLat(legPaths[0].coords[0]).addTo(map)

    map.on('dragstart', () => cancelAnimation(false))
    map.on('wheel', () => cancelAnimation(false))

    const waitMs = (ms: number) => new Promise<void>(resolve => {
      timeoutId = window.setTimeout(resolve, ms)
    })

    const animateLeg = (
      coords: [number, number][],
      completed: [number, number][][],
      startZoom: number,
      isLongLeg: boolean,
    ) =>
      new Promise<void>(resolve => {
        if (isLongLeg) {
          const legBounds = new maplibregl.LngLatBounds()
          for (const c of coords) legBounds.extend(c)
          if (!legBounds.isEmpty()) map.fitBounds(legBounds, { padding: 64, maxZoom: 10.5, duration: 350 })
        }
        const duration = 2200
        const start = performance.now()
        const step = (now: number) => {
          if (cancelled) { resolve(); return }
          const raw = Math.min(1, (now - start) / duration)
          const eased = raw < 0.5 ? 2 * raw * raw : 1 - Math.pow(-2 * raw + 2, 2) / 2
          const partial = slicePolyline(coords, eased)
          const head = partial[partial.length - 1] ?? coords[coords.length - 1]
          const src = map.getSource('vibe-route-animated') as maplibregl.GeoJSONSource | undefined
          if (src) {
            src.setData({
              type: 'Feature',
              properties: {},
              geometry: { type: 'MultiLineString', coordinates: [...completed, partial] },
            })
          }
          movingDot?.setLngLat(head)
          if (!isLongLeg) {
            const targetZoom = startZoom + (14.8 - startZoom) * eased
            map.jumpTo({ center: head, zoom: targetZoom })
          }
          if (raw < 1) {
            rafId = requestAnimationFrame(step)
          } else {
            resolve()
          }
        }
        rafId = requestAnimationFrame(step)
      })

    void (async () => {
      const firstCoord = legPaths[0].coords[0]
      const firstEnd = legPaths[0].coords[legPaths[0].coords.length - 1]
      const roughFirst = Math.hypot(firstEnd[0] - firstCoord[0], firstEnd[1] - firstCoord[1])
      let currentZoom = (legPaths[0].distanceMeters != null ? legPaths[0].distanceMeters > 30_000 : roughFirst > 0.27) ? 10.5 : 14.2

      const intro = options?.intercityIntro
      if (intro) {
        const arcColor = intro.mode === 'flight'
          ? '#5B21B6'
          : intro.mode === 'ferry'
            ? '#0369A1'
            : intro.mode === 'train'
              ? '#B45309'
              : '#166534'
        const curvature = intro.mode === 'flight' ? 0.18 : intro.mode === 'ferry' ? 0.10 : 0.06
        const arcCoords = buildCurvedArc(intro.from, intro.to, 56, curvature)
        const arcBounds = new maplibregl.LngLatBounds()
        for (const c of arcCoords) arcBounds.extend(c)

        map.addSource('vibe-intercity-arc', {
          type: 'geojson',
          data: {
            type: 'Feature',
            properties: {},
            geometry: { type: 'LineString', coordinates: [arcCoords[0]] },
          },
        })
        map.addLayer({
          id: 'vibe-intercity-arc-line',
          type: 'line',
          source: 'vibe-intercity-arc',
          layout: { 'line-join': 'round', 'line-cap': 'round' },
          paint: {
            'line-color': arcColor,
            'line-width': 3.5,
            'line-opacity': 0.9,
            'line-dasharray': [2.2, 2.2],
          },
        })

        for (const [coord, label] of [[intro.from, intro.fromBadge], [intro.to, intro.toBadge]] as const) {
          const badgeEl = document.createElement('div')
          badgeEl.className = `route-hub-badge mode-${intro.mode}`
          badgeEl.textContent = intro.mode === 'flight' ? `✈ ${label}` : label
          hubMarkers.push(new maplibregl.Marker({ element: badgeEl, anchor: 'bottom' }).setLngLat(coord).addTo(map))
        }

        const vehicleEl = createVehicleMarkerEl(intro.mode)
        const initBearing = intro.mode === 'flight' ? segmentBearingDeg(arcCoords[0], arcCoords[1]) : 0
        vehicleEl.style.transform = `rotate(${initBearing}deg)`
        vehicleMarker = new maplibregl.Marker({ element: vehicleEl }).setLngLat(arcCoords[0]).addTo(map)

        if (!arcBounds.isEmpty()) {
          map.fitBounds(arcBounds, { padding: 72, maxZoom: 9.5, duration: 500 })
        }
        await waitMs(450)
        if (cancelled) return

        const introDuration = intro.mode === 'flight' ? 2000 : 1600
        await new Promise<void>(resolve => {
          const started = performance.now()
          const stepIntro = (now: number) => {
            if (cancelled) { resolve(); return }
            const raw = Math.min(1, (now - started) / introDuration)
            const eased = raw < 0.5 ? 2 * raw * raw : 1 - Math.pow(-2 * raw + 2, 2) / 2
            const idx = Math.min(arcCoords.length - 1, Math.max(1, Math.round(eased * (arcCoords.length - 1))))
            const sub = arcCoords.slice(0, idx + 1)
            const src = map.getSource('vibe-intercity-arc') as maplibregl.GeoJSONSource | undefined
            if (src) {
              src.setData({
                type: 'Feature',
                properties: {},
                geometry: { type: 'LineString', coordinates: sub },
              })
            }
            const head = sub[sub.length - 1]
            vehicleMarker?.setLngLat(head)
            if (intro.mode === 'flight' && sub.length >= 2) {
              const deg = segmentBearingDeg(sub[sub.length - 2], head)
              vehicleEl.style.transform = `rotate(${deg}deg)`
            }
            if (raw < 1) {
              rafId = requestAnimationFrame(stepIntro)
            } else {
              resolve()
            }
          }
          rafId = requestAnimationFrame(stepIntro)
        })
        if (cancelled) return
        await waitMs(380)
        if (cancelled) return
        clearIntercityOverlays()
        map.easeTo({ center: firstCoord, zoom: currentZoom, duration: 750 })
        await waitMs(750)
        if (cancelled) return
      } else {
        map.jumpTo({ center: firstCoord, zoom: currentZoom })
      }

      const completed: [number, number][][] = []
      const visibleLegs = options?.onStopReached
        ? legPaths.filter((leg, idx) => /^\d+$/.test(leg.toLabel) || idx === 0)
        : legPaths
      for (const leg of visibleLegs) {
        if (cancelled) return
        const startPt = leg.coords[0]
        const endPt = leg.coords[leg.coords.length - 1]
        const roughDeg = Math.hypot(endPt[0] - startPt[0], endPt[1] - startPt[1])
        const isLongLeg = leg.distanceMeters != null ? leg.distanceMeters > 30_000 : roughDeg > 0.27
        await animateLeg(leg.coords, completed, currentZoom, isLongLeg)
        if (cancelled) return
        completed.push(leg.coords)
        currentZoom = 14.8

        if (leg.toLabel) revealPin(leg.toLabel)
        const targetPin = leg.toLabel ? markers.get(leg.toLabel) : undefined
        const stopNum = /^\d+$/.test(leg.toLabel) ? Number(leg.toLabel) : null
        if (targetPin) {
          clearPinHighlights()
          map.easeTo({ center: targetPin.marker.getLngLat(), zoom: 15, duration: isLongLeg ? 550 : 260 })
          targetPin.el.classList.add('is-active')
          if (!targetPin.pop.isOpen()) targetPin.marker.togglePopup()
          await waitMs(1000)
          if (cancelled) return
          if (stopNum !== null && options?.onStopReached) {
            await options.onStopReached(stopNum)
            if (cancelled) return
          }
          targetPin.el.classList.remove('is-active')
          if (targetPin.pop.isOpen()) targetPin.marker.togglePopup()
        }
      }

      if (cancelled) return
      revealAllPins()
      movingDot?.remove()
      movingDot = null
      if (!options?.onStopReached) {
        fit(650)
        await waitMs(650)
      }
      if (!cancelled) options?.onAnimationComplete?.()
    })()
  })

  const size = new ResizeObserver(() => map.resize())
  size.observe(container)

  return {
    focus: label => {
      cancelAnimation()
      clearPinHighlights()
      const found = markers.get(label)
      if (!found) { fit(350); return }
      const lngLat = found.marker.getLngLat()
      map.easeTo({ center: lngLat, zoom: 15.5, duration: 350 })
      found.marker.togglePopup()
    },
    dispose: () => {
      cancelAnimation(true)
      size.disconnect()
      for (const entry of markers.values()) entry.marker.remove()
      map.remove()
    },
  }
}

function legDirections(leg: RouteLeg, from: string | Location, to: string | Location) {
  const format = (point: string | Location) => typeof point === 'string' ? point : point.lat + ',' + point.lng
  const params = new URLSearchParams({
    api: '1', origin: format(from), destination: format(to),
    travelmode: leg.mode === 'WALK' ? 'walking' : leg.mode === 'TWO_WHEELER' ? 'two-wheeler' : 'driving',
  })
  if (leg.fromPlaceId.startsWith('google:')) params.set('origin_place_id', leg.fromPlaceId.slice(7))
  if (leg.toPlaceId.startsWith('google:')) params.set('destination_place_id', leg.toPlaceId.slice(7))
  return 'https://www.google.com/maps/dir/?' + params
}

export function TripMap({
  plan,
  selectedDay,
  focusedLabel,
  compact = false,
  animate = false,
  onStopReached,
  onAnimationComplete,
}: {
  plan: Plan
  selectedDay?: number | null
  focusedLabel?: string
  compact?: boolean
  animate?: boolean
  onStopReached?: (stopNumber: number) => Promise<void> | void
  onAnimationComplete?: () => void
}) {
  const [dayNumber, setDayNumber] = useState<number | null>(selectedDay !== undefined ? selectedDay : (plan.days[0]?.day ?? null))
  const [googleFailed, setGoogleFailed] = useState(googleAuthFailed)
  const [mapEngine, setMapEngine] = useState<'goong' | 'osm' | 'google'>('osm')
  const mapContainer = useRef<HTMLDivElement>(null)
  const controls = useRef<MapControls | null>(null)
  const completeRef = useRef(onAnimationComplete)
  completeRef.current = onAnimationComplete
  const stopReachedRef = useRef(onStopReached)
  stopReachedRef.current = onStopReached
  const effectiveDay = selectedDay !== undefined ? selectedDay : dayNumber
  const day = effectiveDay == null ? null : (plan.days.find(item => item.day === effectiveDay) ?? plan.days[0])
  const model = useMemo(() => {
    if (effectiveDay == null) return plan.days.some(d => d.stops.length > 0) ? allDaysModel(plan) : null
    return day ? dayModel(plan, day) : null
  }, [plan, day, effectiveDay])
  const useGoogle = Boolean(googleKey && !googleFailed && !model?.mock)
  const googleData = plan.sources.some(source => source.provider === 'google_routes' || source.provider === 'google_places')
  const canRender = !!model?.pins.length && (useGoogle || !googleData)

  const intercityIntro = useMemo<IntercityIntro | null>(() => {
    const ic = plan.preferences.intercityTransport
    if (ic !== 'flight' && ic !== 'train' && ic !== 'ferry' && ic !== 'bus') return null
    if (effectiveDay != null && effectiveDay !== plan.days[0]?.day) return null
    const origLoc = plan.originPoint?.location
    const destLoc = plan.destinationPoint?.location
    if (!origLoc || !destLoc) return null
    if (ic === 'flight') {
      const pair = resolveFlightAirports(origLoc, destLoc)
      if (!pair) return null
      return {
        mode: 'flight',
        from: [pair.dep.lng, pair.dep.lat],
        to: [pair.arr.lng, pair.arr.lat],
        fromBadge: pair.dep.code,
        toBadge: pair.arr.code,
      }
    }
    if (plan.originPoint?.id === plan.destinationPoint?.id) return null
    return {
      mode: ic,
      from: [origLoc.lng, origLoc.lat],
      to: [destLoc.lng, destLoc.lat],
      fromBadge: plan.preferences.origin,
      toBadge: plan.preferences.region,
    }
  }, [plan, effectiveDay])

  useEffect(() => {
    const container = mapContainer.current
    if (!container || !model || !canRender) return
    if (!useGoogle) {
      let disposed = false
      void loadGoongStyle().then(style => {
        if (disposed) return
        if (style) {
          setMapEngine('goong')
          controls.current = renderGoongVectorMap(container, model, style, {
            animate,
            intercityIntro,
            onStopReached: onStopReached ? stopNumber => stopReachedRef.current?.(stopNumber) : undefined,
            onAnimationComplete: () => completeRef.current?.(),
          })
        } else {
          setMapEngine('osm')
          controls.current = renderOpenMap(container, model, {
            animate,
            onStopReached: onStopReached ? stopNumber => stopReachedRef.current?.(stopNumber) : undefined,
            onAnimationComplete: () => completeRef.current?.(),
          })
        }
      })
      return () => { disposed = true; controls.current?.dispose(); controls.current = null }
    }
    setMapEngine('google')
    let disposed = false
    const unavailable = () => { if (!disposed) setGoogleFailed(true) }
    window.addEventListener(authError, unavailable)
    void loadGoogleLibraries().then(libraries => {
      if (!disposed) controls.current = renderGoogleMap(container, model, libraries)
    }).catch(unavailable)
    return () => {
      disposed = true
      controls.current?.dispose()
      controls.current = null
      window.removeEventListener(authError, unavailable)
    }
  }, [model, useGoogle, canRender, animate, intercityIntro])

  useEffect(() => {
    if (focusedLabel) controls.current?.focus(focusedLabel)
  }, [focusedLabel])

  if (!model) return <div className="map-panel"><p>Chưa có chặng nào để vẽ trên bản đồ.</p></div>
  const mapAriaLabel = day ? `Bản đồ tuyến ngày ${day.day}` : 'Bản đồ toàn tuyến'
  if (compact) {
    return <div className="map-panel trip-map trip-map-compact">
      {canRender
        ? <div className="trip-map-canvas" ref={mapContainer} aria-label={mapAriaLabel} />
        : <p className="muted">Chưa có nền bản đồ cho tuyến này.</p>}
    </div>
  }
  const points = new Map([plan.originPoint, plan.destinationPoint].filter(point => point != null)
    .map(point => [point.id, point]))
  const visibleStops = day ? day.stops : plan.days.flatMap(d => d.stops)
  for (const { place } of visibleStops) points.set(place.canonicalId, { id: place.canonicalId, name: place.name, location: place.location })
  const missingGeometry = model.legs.some(leg => (leg.distanceMeters ?? 0) > 0 &&
    !leg.geometry?.length && !(useGoogle && leg.encodedPolyline))
  return <div className="map-panel trip-map">
    {plan.days.length > 1 && <label>Ngày trên bản đồ<select value={day?.day ?? ''} onChange={event => setDayNumber(event.target.value ? Number(event.target.value) : null)}>
      <option value="">Tất cả các ngày</option>
      {plan.days.map(item => <option value={item.day} key={item.day}>Ngày {item.day}</option>)}
    </select></label>}
    {canRender ? <>
      <label>Xem mốc trên bản đồ<select key={day?.day ?? 'all'} defaultValue="" onChange={event => controls.current?.focus(event.target.value)}>
        <option value="">Toàn tuyến</option>
        {model.pins.map(pin => <option value={pin.label} key={pin.label}>{pin.label} · {pin.title}</option>)}
      </select></label>
      <div className="trip-map-canvas" ref={mapContainer} aria-label={mapAriaLabel} />
    </>
      : <p>Chưa có nền bản đồ cho tuyến này. Có thể mở từng chặng bên dưới.</p>}
    {model.mock ? <p className="muted">Tuyến nét đứt là sơ đồ MOCK. Bấm mốc để xem giờ và hoạt động minh họa.</p>
      : canRender && <p className="muted">{mapEngine === 'goong' ? 'Goong Vector Map' : mapEngine === 'google' ? 'Google Maps' : 'OpenStreetMap'} · Bấm mốc để xem giờ dự kiến và hoạt động.</p>}
    {!model.mock && canRender && missingGeometry && <p className="muted">Một số chặng chưa có hình tuyến từ nguồn định tuyến.</p>}
    {!model.mock && !!model.legs.length && <details className="map-direction-links">
      <summary>Mở từng chặng trong Google Maps</summary>
      <ul>{model.legs.map((leg, index) => {
        const from = points.get(leg.fromPlaceId)
        const to = points.get(leg.toPlaceId)
        const fromTitle = from?.name ?? plan.preferences.origin
        const toTitle = to?.name ?? (day?.endLeg ? plan.preferences.region : plan.preferences.origin)
        return <li key={index}><a href={legDirections(leg, from?.location ?? fromTitle, to?.location ?? toTitle)} target="_blank" rel="noreferrer">
          {fromTitle} → {toTitle} <ExternalLink size={14} />
        </a>{leg.distanceMeters != null && <span className="muted"> · {km(leg.distanceMeters / 1000)} km</span>}</li>
      })}</ul>
    </details>}
  </div>
}
