import type { Draft, Preferences } from './types'

export const emptyDraft = (): Draft => ({ origin: null, region: null, startAt: null, days: null, travelMode: null, maxOneWayKm: null, budgetVnd: null, travelers: null, wishes: '', mustVisit: [], avoid: [], budgetHard: false, weights: { vibe: 50, price: 20, reviews: 15, proximity: 15 }, useDemoVideo: false, dayEndHour: 20 })
export const ready = (d: Draft): d is Preferences => [d.origin, d.region, d.startAt, d.days, d.travelMode, d.maxOneWayKm, d.budgetVnd, d.travelers].every(value => value !== null && value !== '')
export const modeName = { DRIVE: 'Ô tô', TWO_WHEELER: 'Xe máy', WALK: 'Đi bộ' }
export const money = (value: number) => new Intl.NumberFormat('vi-VN', { style: 'currency', currency: 'VND', maximumFractionDigits: 0 }).format(value)
export const clock = (iso: string) => new Date(iso).toLocaleTimeString('vi-VN', { hour: '2-digit', minute: '2-digit', timeZone: 'Asia/Ho_Chi_Minh' })
export const date = (iso: string) => new Date(iso).toLocaleDateString('vi-VN', { day: '2-digit', month: '2-digit', year: 'numeric', timeZone: 'Asia/Ho_Chi_Minh' })
export function tomorrow() {
  const now = new Date(Date.now() + 86400000)
  const localDay = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Ho_Chi_Minh', year: 'numeric', month: '2-digit', day: '2-digit' }).format(now)
  return `${localDay}T07:00:00+07:00`
}
export const sampleDraft = (): Preferences => ({ ...emptyDraft(), origin: 'TP.HCM', region: 'Vũng Tàu', startAt: tomorrow(), days: 1, travelMode: 'DRIVE', maxOneWayKm: 150, budgetVnd: 1500000, travelers: 2, wishes: 'Ưu tiên biển, cà phê và yên tĩnh', useDemoVideo: true })
