import type { ChatField, Draft, IntercityMode, Place, Preferences, Weights } from './types'

export const emptyDraft = (): Draft => ({ origin: null, region: null, startAt: null, days: null, intercityMode: null, travelMode: null, tripEnd: 'destination', transport: null, maxOneWayKm: null, budgetVnd: null, travelers: null, partyComposition: null, pace: 'balanced', stopsPerDay: null, activeSessions: ['morning', 'afternoon', 'evening'], dietaryConstraints: [], accessibilityNotes: [], wishes: '', mustVisit: [], avoid: [], budgetHard: false, weights: { vibe: 50, price: 20, reviews: 15, proximity: 15 }, useDemoVideo: false, dayEndHour: 22, vibeMode: 'balanced' })
export const formatEndHour = (hour: number) => hour >= 24 ? `${String(hour - 24).padStart(2, '0')}:00 (đêm${hour > 24 ? ' muộn' : ''})` : `${hour}:00`
export const vibeModeName = { balanced: 'Cân bằng', strict: 'Theo sát video', flexible: 'Linh hoạt' }
export const nextDraftField = (d: Draft): ChatField =>
  (['origin', 'region', 'intercityMode', 'startAt', 'days', 'travelMode', 'budgetVnd', 'travelers'] as const)
    .find(key => d[key] === null || d[key] === '') ?? null
export const ready = (d: Draft): d is Preferences => nextDraftField(d) === null
export const maxRoadKm = 3000
export const km = (value: number) => value.toLocaleString('vi-VN', { maximumFractionDigits: 1 })
export const modeName = { DRIVE: 'Ô tô', TWO_WHEELER: 'Xe máy', WALK: 'Đi bộ' }
export const intercityModeName = {
  flight: 'Máy bay', train: 'Tàu hỏa', bus: 'Xe khách', ferry: 'Tàu cao tốc / phà', self_drive: 'Tự lái / đi phượt',
} satisfies Record<IntercityMode, string>
export const usesIntercityTransport = (mode: Draft['intercityMode']): mode is Exclude<IntercityMode, 'self_drive'> =>
  mode != null && mode !== 'self_drive' && mode !== 'unspecified'
export const plansAtDestination = (mode: Draft['intercityMode']) => mode === 'unspecified' || usesIntercityTransport(mode)
export const transportName = { self: 'Tự túc', booked: 'Đặt xe', rental: 'Thuê xe tự lái' }
export const weightLabels = {
  vibe: 'Giống trải nghiệm video', price: 'Chi phí', reviews: 'Đánh giá', proximity: 'Khoảng cách',
} satisfies Record<keyof Weights, string>
export const weightKeys = Object.keys(weightLabels) as (keyof Weights)[]
export const money = (value: number) => new Intl.NumberFormat('vi-VN', { style: 'currency', currency: 'VND', maximumFractionDigits: 0 }).format(value)
export const clock = (iso: string) => new Date(iso).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit', hourCycle: 'h23', timeZone: 'Asia/Ho_Chi_Minh' })
export const date = (iso: string) => new Date(iso).toLocaleDateString('vi-VN', { day: '2-digit', month: '2-digit', year: 'numeric', timeZone: 'Asia/Ho_Chi_Minh' })
export function placeAddress(place: Place) {
  const address = place.address.trim()
  const name = place.name.trim()
  if (address.startsWith(name + ',')) return address.slice(name.length + 1).trim() || place.streetAddress?.trim()
  return address && address !== name ? address : place.streetAddress?.trim()
}
export function tomorrow() {
  const now = new Date(Date.now() + 86400000)
  const localDay = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Ho_Chi_Minh', year: 'numeric', month: '2-digit', day: '2-digit' }).format(now)
  return `${localDay}T07:00:00+07:00`
}
export const sampleDraft = (): Preferences => ({ ...emptyDraft(), origin: 'TP.HCM', region: 'Vũng Tàu', startAt: tomorrow(), days: 1, intercityMode: 'self_drive', travelMode: 'DRIVE', transport: { method: 'self' }, maxOneWayKm: 150, budgetVnd: 1500000, travelers: 2, wishes: 'Ưu tiên biển, cà phê và yên tĩnh', useDemoVideo: true })
