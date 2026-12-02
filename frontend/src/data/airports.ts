import type { Location } from '../types'

export type Airport = {
  code: string
  name: string
  city: string
  lat: number
  lng: number
}

export const VN_AIRPORTS: Airport[] = [
  // Miền Bắc
  { code: 'HAN', name: 'Nội Bài', city: 'Hà Nội', lat: 21.2212, lng: 105.8072 },
  { code: 'HPH', name: 'Cát Bi', city: 'Hải Phòng', lat: 20.8194, lng: 106.7250 },
  { code: 'VDO', name: 'Vân Đồn', city: 'Quảng Ninh', lat: 21.1178, lng: 107.4142 },
  { code: 'DIN', name: 'Điện Biên Phủ', city: 'Điện Biên', lat: 21.3975, lng: 103.0078 },
  { code: 'THD', name: 'Thọ Xuân', city: 'Thanh Hóa', lat: 19.9017, lng: 105.4678 },
  // Miền Trung & Tây Nguyên
  { code: 'VII', name: 'Vinh', city: 'Nghệ An', lat: 18.7376, lng: 105.6708 },
  { code: 'VDH', name: 'Đồng Hới', city: 'Quảng Bình', lat: 17.5150, lng: 106.5906 },
  { code: 'HUI', name: 'Phú Bài', city: 'Huế', lat: 16.4015, lng: 107.7026 },
  { code: 'DAD', name: 'Đà Nẵng', city: 'Đà Nẵng', lat: 16.0439, lng: 108.1994 },
  { code: 'VCL', name: 'Chu Lai', city: 'Quảng Nam', lat: 15.4061, lng: 108.7056 },
  { code: 'UIH', name: 'Phù Cát', city: 'Bình Định', lat: 13.9550, lng: 109.0422 },
  { code: 'TBB', name: 'Tuy Hòa', city: 'Phú Yên', lat: 13.0496, lng: 109.3337 },
  { code: 'CXR', name: 'Cam Ranh', city: 'Khánh Hòa', lat: 11.9982, lng: 109.2194 },
  { code: 'PXU', name: 'Pleiku', city: 'Gia Lai', lat: 14.0045, lng: 108.0172 },
  { code: 'BMV', name: 'Buôn Ma Thuột', city: 'Đắk Lắk', lat: 12.6683, lng: 108.1203 },
  { code: 'DLI', name: 'Liên Khương', city: 'Lâm Đồng', lat: 11.7505, lng: 108.3735 },
  // Miền Nam
  { code: 'SGN', name: 'Tân Sơn Nhất', city: 'TP. Hồ Chí Minh', lat: 10.8188, lng: 106.6519 },
  { code: 'VCA', name: 'Cần Thơ', city: 'Cần Thơ', lat: 10.0851, lng: 105.7119 },
  { code: 'PQC', name: 'Phú Quốc', city: 'Kiên Giang', lat: 10.1698, lng: 103.9931 },
  { code: 'VKG', name: 'Rạch Giá', city: 'Kiên Giang', lat: 9.9597, lng: 105.1336 },
  { code: 'CAH', name: 'Cà Mau', city: 'Cà Mau', lat: 9.1757, lng: 105.1794 },
  { code: 'VCS', name: 'Côn Đảo', city: 'Bà Rịa – Vũng Tàu', lat: 8.7318, lng: 106.6289 },
]

function haversineKm(a: Location, b: Location): number {
  const toRad = (deg: number) => (deg * Math.PI) / 180
  const dLat = toRad(b.lat - a.lat)
  const dLng = toRad(b.lng - a.lng)
  const sinLat = Math.sin(dLat / 2)
  const sinLng = Math.sin(dLng / 2)
  const h = sinLat * sinLat + Math.cos(toRad(a.lat)) * Math.cos(toRad(b.lat)) * sinLng * sinLng
  return 2 * 6371 * Math.asin(Math.min(1, Math.sqrt(h)))
}

export function nearestAirport(loc: Location | null | undefined): Airport | null {
  if (!loc) return null
  let best: Airport | null = null
  let bestDist = Infinity
  for (const airport of VN_AIRPORTS) {
    const d = haversineKm(loc, airport)
    if (d < bestDist) {
      bestDist = d
      best = airport
    }
  }
  return best
}

export function resolveFlightAirports(
  originLoc: Location | null | undefined,
  destLoc: Location | null | undefined,
): { dep: Airport; arr: Airport } | null {
  const dep = nearestAirport(originLoc)
  const arr = nearestAirport(destLoc)
  if (!dep || !arr || dep.code === arr.code) return null
  return { dep, arr }
}
