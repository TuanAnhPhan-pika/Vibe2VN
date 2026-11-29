import { Bus, Plane, Ship, TrainFront } from 'lucide-react'
import { intercityModeName, usesIntercityTransport } from '../state'
import type { Draft } from '../types'

type Props = Pick<Draft, 'origin' | 'region' | 'intercityMode'>

const bookingSites = {
  flight: [
    { name: 'Vietnam Airlines', url: 'https://www.vietnamairlines.com/vn/vi/home' },
    { name: 'Vietjet Air', url: 'https://www.vietjetair.com/vi' },
  ],
  train: [{ name: 'Đường sắt Việt Nam', url: 'https://dsvn.vn/' }],
  bus: [{ name: 'Vexere', url: 'https://vexere.com/vi-VN' }],
  ferry: [{ name: 'Superdong', url: 'https://online.superdong.com.vn/' }],
}
const icons = { flight: Plane, train: TrainFront, bus: Bus, ferry: Ship }
const plainPlace = (name: string) => name.toLowerCase().normalize('NFD').replace(/\p{M}/gu, '').replaceAll('đ', 'd')

export function IntercityBooking({ origin, region, intercityMode }: Props) {
  if (!origin?.trim() || !region?.trim() || !usesIntercityTransport(intercityMode)) return null

  const from = plainPlace(origin)
  const to = plainPlace(region)
  const phuQuoc = /\bphu quoc\b/.test(to)
  const fromHcm = /\b(?:tp\.?\s*hcm|hcm|ho chi minh|sai gon|sgn)\b/.test(from)
  const Icon = icons[intercityMode]
  let sites = bookingSites[intercityMode]
  let note = 'Xem lịch chạy và giá vé trên trang đặt vé.'

  if (phuQuoc && fromHcm && intercityMode === 'flight') {
    sites = [
      { name: 'Vietnam Airlines', url: 'https://www.vietnamairlines.com/en-vn/flights-from-ho-chi-minh-city-to-phu-quoc' },
      ...sites.slice(1),
    ]
    note = 'Tra chuyến bay Tân Sơn Nhất (SGN) đến Phú Quốc (PQC).'
  } else if (phuQuoc && intercityMode === 'train') {
    sites = []
    note = 'Phú Quốc không có ga tàu hỏa. Để đến đảo, chọn máy bay hoặc tàu cao tốc / phà.'
  } else if (phuQuoc && (intercityMode === 'ferry' || intercityMode === 'bus')) {
    sites = [
      ...(fromHcm ? [{ name: '12Go · Tuyến TP.HCM – Phú Quốc', url: 'https://12go.asia/en/travel/ho-chi-minh-city/phu-quoc' }] : []),
      ...bookingSites.ferry,
    ]
    note = 'Chặng qua biển đi từ bến Rạch Giá hoặc Hà Tiên. Kiểm tra cả chặng đến bến và vé tàu / phà.'
  }

  return <section className="intercity-booking" aria-label="Chặng đến điểm đến">
    <div className="intercity-booking-heading">
      <Icon aria-hidden="true" size={18} />
      <div>
        <h3>Chặng đến · {intercityModeName[intercityMode]}</h3>
        <p>{origin.trim()} đến {region.trim()}</p>
      </div>
    </div>
    <p className="intercity-booking-note">{note}</p>
    {sites.length > 0 && <ul className="intercity-booking-links">
      {sites.map(site => <li key={site.url}>
        <a href={site.url} target="_blank" rel="noopener noreferrer">{site.name}</a>
      </li>)}
    </ul>}
  </section>
}
