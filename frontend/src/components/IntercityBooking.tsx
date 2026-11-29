import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Bus, Clock3, ExternalLink, Plane, Ship, TrainFront } from 'lucide-react'
import { api } from '../api/client'
import { clock, date, money, usesIntercityTransport } from '../state'
import type { Draft, TicketMode, TicketSearchResult } from '../types'

export type TicketLookup = { routeKey: string; departureDate: string; result: TicketSearchResult }
type Props = Pick<Draft, 'origin' | 'region' | 'intercityMode' | 'travelers'> & {
  lookup: TicketLookup | null
  onLookup: (lookup: TicketLookup) => void
}

const bookingSites = {
  flight: [
    { name: 'Vietnam Airlines', url: 'https://www.vietnamairlines.com/vn/vi/home' },
    { name: 'Vietjet Air', url: 'https://www.vietjetair.com/vi' },
  ],
  train: [{ name: 'Đường sắt Việt Nam', url: 'https://dsvn.vn/' }],
  bus: [{ name: 'Vexere', url: 'https://vexere.com/vi-VN' }],
  ferry: [{ name: 'Tàu thủy ở Việt Nam', url: 'https://www.baolau.com/vi/van-tai/viet-nam/tau-thuy/' }],
}
const bookingModes = { flight: 'plane', train: 'train', bus: 'bus', ferry: 'boat' }
const icons = { flight: Plane, train: TrainFront, bus: Bus, ferry: Ship }
const ticketLabels = { flight: 'Vé máy bay', train: 'Vé tàu hỏa', bus: 'Vé xe khách', ferry: 'Vé tàu cao tốc / phà' }
const bookingAliases = new Map([
  ['ha-noi', 'hanoi'], ['hn', 'hanoi'], ['han', 'hanoi'], ['noi-bai', 'hanoi'],
  ['hcm', 'ho-chi-minh'], ['tphcm', 'ho-chi-minh'], ['sai-gon', 'ho-chi-minh'],
  ['sgn', 'ho-chi-minh'], ['tan-son-nhat', 'ho-chi-minh'],
  ['sa-pa', 'sapa'], ['phuquoc', 'phu-quoc'], ['pqc', 'phu-quoc'],
])

function bookingSlug(place: string) {
  for (const part of place.split(/[,;\n]/)) {
    const name = part.trim().toLowerCase().normalize('NFD').replace(/\p{M}/gu, '').replaceAll('đ', 'd')
      .replace(/^(?:tp\.?\s*|(?:thanh pho|tinh|dac khu|thi xa|san bay|ga)\s+)/, '')
    // Pass a locality or station label to the booking provider, rather than a street address.
    if (name === 'viet nam' || !/^[a-z][a-z .-]{1,79}$/.test(name) ||
        /^(?:duong|pho|phuong|quan|ngo|hem|thon|khach san)\b/.test(name)) continue
    const slug = name.replace(/[^a-z]+/g, '-').replace(/-$/, '')
    return bookingAliases.get(slug) ?? slug
  }
  return null
}

export function IntercityBooking({ origin, region, intercityMode, travelers, lookup, onLookup }: Props) {
  if (!origin?.trim() || !region?.trim() || !usesIntercityTransport(intercityMode)) return null
  const routeKey = JSON.stringify([origin.trim(), region.trim(), intercityMode, travelers ?? 1])
  return <TicketPanel key={routeKey} origin={origin.trim()} region={region.trim()} mode={intercityMode} travelers={travelers ?? 1}
    lookup={lookup?.routeKey === routeKey ? lookup : null}
    onLookup={(departureDate, result) => onLookup({ routeKey, departureDate, result })} />
}

function TicketPanel({ origin, region, mode, travelers, lookup, onLookup }: {
  origin: string; region: string; mode: TicketMode; travelers: number
  lookup: TicketLookup | null
  onLookup: (departureDate: string, result: TicketSearchResult) => void
}) {
  const [departureDate, setDepartureDate] = useState(lookup?.departureDate ?? '')
  const [result, setResult] = useState<TicketSearchResult | null>(lookup?.result ?? null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const active = useRef<AbortController | null>(null)
  useEffect(() => () => active.current?.abort(), [])
  const from = bookingSlug(origin)
  const to = bookingSlug(region)
  const phuQuoc = to === 'phu-quoc'
  const fromHcm = from === 'ho-chi-minh'
  const canSearch = !!(from && to && from !== to && !(phuQuoc && mode === 'train'))
  const Icon = icons[mode]
  const routeSite = canSearch
    ? { name: 'Tra vé theo tuyến · Baolau', url: `https://www.baolau.com/vi/s/${from}/${to}/${bookingModes[mode]}/` }
    : null
  let sites = [...(routeSite ? [routeSite] : []), ...bookingSites[mode]]
  let note = canSearch ? '' : 'Chọn điểm đi và điểm đến theo tên thành phố, ga hoặc bến để tra vé theo tuyến.'

  if (phuQuoc && fromHcm && mode === 'flight') {
    sites = [
      { name: 'Vietnam Airlines', url: 'https://www.vietnamairlines.com/en-vn/flights-from-ho-chi-minh-city-to-phu-quoc' },
      ...(routeSite ? [routeSite] : []),
      bookingSites.flight[1],
    ]
  } else if (phuQuoc && mode === 'train') {
    sites = []
    note = 'Phú Quốc không có ga tàu hỏa. Để đến đảo, chọn máy bay hoặc tàu cao tốc / phà.'
  } else if (phuQuoc && (mode === 'ferry' || mode === 'bus')) {
    sites = [
      ...(fromHcm ? [{ name: '12Go · Tuyến TP.HCM – Phú Quốc', url: 'https://12go.asia/en/travel/ho-chi-minh-city/phu-quoc' }] : []),
      ...(mode === 'ferry' && routeSite ? [routeSite] : []),
      { name: 'Superdong', url: 'https://online.superdong.com.vn/' },
    ]
    note = 'Chặng qua biển đi từ bến Rạch Giá hoặc Hà Tiên. Kiểm tra cả chặng đến bến và vé tàu / phà.'
  }

  async function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!from || !to || !canSearch || !departureDate || active.current) return
    const controller = new AbortController()
    active.current = controller
    setLoading(true)
    setError('')
    setResult(null)
    try {
      const next = await api.tickets({ origin: from, destination: to, mode, departureDate, passengers: travelers }, controller.signal)
      if (!controller.signal.aborted) {
        setResult(next)
        onLookup(departureDate, next)
      }
    } catch (reason) {
      if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : 'Chưa tra được vé. Bạn có thể mở trang đối tác bên dưới.')
    } finally {
      if (!controller.signal.aborted) {
        active.current = null
        setLoading(false)
      }
    }
  }

  const fixture = result?.source === 'fixture'
  const today = new Date(Date.now() + 7 * 60 * 60 * 1000).toISOString().slice(0, 10)
  return <section className="layla-stay-section ticket-panel" aria-label="Gợi ý vé chặng đến" aria-busy={loading}>
    <div className="layla-stay-head">
      <span className="layla-booking-icon tone-flight"><Icon aria-hidden="true" size={17} /></span>
      <div>
        <h3>{ticketLabels[mode]} chặng đến</h3>
        <span>{origin} → {region} · {travelers} khách</span>
      </div>
    </div>
    {canSearch && <form className="ticket-search" onSubmit={search}>
      <label>Ngày khởi hành<input type="date" min={today} value={departureDate} disabled={loading} required
        onChange={event => { setDepartureDate(event.target.value); setResult(null); setError('') }} /></label>
      <button type="submit" className="layla-book-btn primary" disabled={!departureDate || loading}>
        {loading ? 'Đang tìm chuyến…' : 'Tìm chuyến'}
      </button>
    </form>}
    {error && <p role="alert" className="ticket-note">{error}</p>}
    {note && <p className="ticket-note">{note}</p>}
    {result && <div aria-live="polite">
      {result.offers.length === 0 ? <p className="ticket-note">{fixture
        ? 'MOCK · Chưa có chuyến minh họa cho tuyến này.'
        : 'Baolau chưa có chuyến cho ngày và phương tiện đã chọn. Bạn có thể tra trên trang đối tác hoặc thử ngày khác.'}</p>
        : <>
          <p className="ticket-note">{fixture ? 'MOCK · Chuyến và giá minh họa' : 'Nguồn Baolau · Giá tham khảo, xác nhận lại khi đặt'}</p>
          <div className="layla-stay-list">
            {result.offers.map(offer => {
              const overnight = date(offer.departureAt) !== date(offer.arrivalAt)
              return <article key={offer.id} className="layla-stay-card ticket-card">
                <span className="ticket-card-symbol"><Icon aria-hidden="true" size={22} /></span>
                <div className="layla-stay-body">
                  <div className="layla-stay-title-row">
                    <h4>{offer.operator}</h4>
                    {offer.service && <span className="luxury-tier-pill tier-can-bang">{offer.service}</span>}
                  </div>
                  <p className="ticket-stations">{offer.departureStation} → {offer.arrivalStation}</p>
                  <p className="ticket-times"><Clock3 aria-hidden="true" size={13} />
                    {clock(offer.departureAt)} – {clock(offer.arrivalAt)}{overnight ? ` (${date(offer.arrivalAt)})` : ''}
                    {' · '}{Math.floor(offer.durationMinutes / 60) > 0 ? `${Math.floor(offer.durationMinutes / 60)} giờ ` : ''}
                    {offer.durationMinutes % 60 > 0 ? `${offer.durationMinutes % 60} phút` : ''}
                    {offer.legs > 1 && ` · ${offer.legs} chặng`}
                  </p>
                </div>
                <div className="layla-stay-actions ticket-card-actions">
                  <strong>{offer.priceFromVnd == null ? 'Chưa có giá' : `Từ ${money(offer.priceFromVnd)}`}</strong>
                  {offer.bookingUrl && <a className="layla-book-btn primary" href={offer.bookingUrl} target="_blank" rel="noopener noreferrer">
                    Đặt vé · Baolau <ExternalLink aria-hidden="true" size={12} />
                  </a>}
                  {fixture && <button type="button" className="layla-book-btn" disabled>Đặt vé mẫu</button>}
                </div>
              </article>
            })}
          </div>
        </>}
    </div>}
    {sites.length > 0 && <ul className="ticket-provider-links" aria-label="Trang tra vé">
      {sites.map(site => <li key={site.url}>
        <a className="layla-book-btn" href={site.url} target="_blank" rel="noopener noreferrer">
          {site.name} <ExternalLink aria-hidden="true" size={12} />
        </a>
      </li>)}
    </ul>}
  </section>
}
