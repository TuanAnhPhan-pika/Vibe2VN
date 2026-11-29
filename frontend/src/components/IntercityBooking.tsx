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
  ferry: [{ name: 'Tàu thủy ở Việt Nam', url: 'https://www.baolau.com/vi/van-tai/viet-nam/tau-thuy/' }],
}
const bookingModes = { flight: 'plane', train: 'train', bus: 'bus', ferry: 'boat' }
const icons = { flight: Plane, train: TrainFront, bus: Bus, ferry: Ship }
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

export function IntercityBooking({ origin, region, intercityMode }: Props) {
  if (!origin?.trim() || !region?.trim() || !usesIntercityTransport(intercityMode)) return null

  const from = bookingSlug(origin)
  const to = bookingSlug(region)
  const phuQuoc = to === 'phu-quoc'
  const fromHcm = from === 'ho-chi-minh'
  const Icon = icons[intercityMode]
  const routeSite = from && to && from !== to
    ? { name: 'Tra vé theo tuyến · Baolau', url: `https://www.baolau.com/vi/s/${from}/${to}/${bookingModes[intercityMode]}/` }
    : null
  let sites = [...(routeSite ? [routeSite] : []), ...bookingSites[intercityMode]]
  let note = 'Kiểm tra lịch và giá vé trên trang đặt vé. Nếu không thấy chuyến thẳng, hãy tra từng chặng qua sân bay, ga hoặc bến gần nhất.'

  if (phuQuoc && fromHcm && intercityMode === 'flight') {
    sites = [
      { name: 'Vietnam Airlines', url: 'https://www.vietnamairlines.com/en-vn/flights-from-ho-chi-minh-city-to-phu-quoc' },
      ...(routeSite ? [routeSite] : []),
      bookingSites.flight[1],
    ]
    note = 'Tra chuyến bay Tân Sơn Nhất (SGN) đến Phú Quốc (PQC).'
  } else if (phuQuoc && intercityMode === 'train') {
    sites = []
    note = 'Phú Quốc không có ga tàu hỏa. Để đến đảo, chọn máy bay hoặc tàu cao tốc / phà.'
  } else if (phuQuoc && (intercityMode === 'ferry' || intercityMode === 'bus')) {
    sites = [
      ...(fromHcm ? [{ name: '12Go · Tuyến TP.HCM – Phú Quốc', url: 'https://12go.asia/en/travel/ho-chi-minh-city/phu-quoc' }] : []),
      ...(intercityMode === 'ferry' && routeSite ? [routeSite] : []),
      { name: 'Superdong', url: 'https://online.superdong.com.vn/' },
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
