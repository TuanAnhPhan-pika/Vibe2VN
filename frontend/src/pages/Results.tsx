import { useEffect, useRef, useState } from 'react'
import {
  BedDouble,
  Bike,
  Bus,
  Car,
  ExternalLink,
  FileText,
  Footprints,
  LockKeyhole,
  LockKeyholeOpen,
  MapPin,
  Maximize2,
  Moon,
  Navigation,
  Plane,
  Play,
  Ship,
  SlidersHorizontal,
  Sparkles,
  Star,
  Sun,
  Sunset,
  Ticket,
  TrainFront,
  Trash2,
  X,
} from 'lucide-react'
import { api } from '../api/client'
import { Modal } from '../components/Modal'
import { PlaceGallery } from '../components/PlaceGallery'
import { TripMap } from '../components/TripMap'
import { resolveFlightAirports } from '../data/airports'
import { clock, date, km, money, placeAddress, weightKeys, weightLabels } from '../state'
import type { GroupOffer, Mode, MustVisitTiming, MustVisitTimingMode, Place, Plan, ReplanAction, RouteLeg, Stop, VideoActivity, Weights } from '../types'

const TIMING_LABELS: Record<MustVisitTimingMode, string> = {
  any: 'Linh hoạt',
  morning: 'Buổi sáng',
  lunch: 'Buổi trưa',
  afternoon: 'Buổi chiều',
  evening: 'Buổi tối',
  exact: 'Giờ cụ thể',
}

function formatTimingBadge(timing?: MustVisitTiming): string | null {
  if (!timing) return null
  const parts: string[] = []
  if (timing.day) parts.push(`Ngày ${timing.day}`)
  if (timing.mode === 'exact' && timing.exactTime) parts.push(timing.exactTime)
  else if (timing.mode !== 'any') parts.push(TIMING_LABELS[timing.mode])
  return parts.length ? parts.join(' · ') : null
}

function Photo({ place }: { place: Place }) {
  const [url, setUrl] = useState<string | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const photo = place.photos.find(item => !item.thumbnailUrl && item.ref.startsWith('places/'))
  if (!photo || place.dataStatus === 'fixture') return null
  const { ref } = photo
  async function loadPhoto() {
    setLoading(true)
    setError('')
    try {
      const result = await api.photo(ref)
      if (!result.url) throw new Error()
      setUrl(result.url)
    } catch {
      setError('Chưa tải được ảnh từ nguồn.')
    } finally {
      setLoading(false)
    }
  }
  return <div className="place-photo">
    {url ? <figure><img src={url} alt={place.name} referrerPolicy="no-referrer" /><figcaption>
      {photo.authors?.length ? photo.authors.map((author, i) => <span className="media-credit" key={i}>
        {author.photoUri && <img src={author.photoUri} alt="" referrerPolicy="no-referrer" />}
        {author.uri ? <a href={author.uri} target="_blank" rel="noreferrer">{author.displayName}</a> : author.displayName}
      </span>) : photo.attributions.join(', ')}
      {photo.mapsUrl ? <a href={photo.mapsUrl} target="_blank" rel="noreferrer">Ảnh gốc trên Google Maps</a> : <span translate="no">Google Maps</span>}
    </figcaption></figure> : <button className="text-button" disabled={loading} onClick={() => void loadPhoto()}>{loading ? 'Đang tải ảnh…' : 'Xem ảnh từ Google Maps'}</button>}
    {error && <p role="status">{error}</p>}
  </div>
}

function videoTime(seconds: number) {
  const total = Math.round(seconds)
  const minutes = Math.floor(total / 60)
  const remainder = String(total % 60).padStart(2, '0')
  if (minutes < 60) return `${minutes}:${remainder}`
  return `${Math.floor(minutes / 60)}:${String(minutes % 60).padStart(2, '0')}:${remainder}`
}

function reportedRange(min: number, max: number) {
  return min === 1 ? `Đến ${money(max)}` : `${money(min)} – ${money(max)}`
}

function stopPrice(place: Place): string | null {
  const { minVnd, maxVnd, unit } = place.price
  if (minVnd !== null && maxVnd !== null && (unit === 'person' || unit === 'group')) {
    return `${money(minVnd)} – ${money(maxVnd)} / ${unit === 'group' ? 'nhóm' : 'người'}`
  }
  if (place.reportedSpend?.minVnd != null && place.reportedSpend.maxVnd != null) {
    return `${reportedRange(place.reportedSpend.minVnd, place.reportedSpend.maxVnd)} / người`
  }
  return place.priceLevel && /^[$]{1,4}$/.test(place.priceLevel) ? `Mức ${place.priceLevel}` : null
}

function googleMapsSearch(place: Place) {
  const matchedUrl = place.sources.find(source => source.url && [
    'serpapi_maps_rating', 'serpapi_maps_reviews', 'serper_maps_rating', 'serper_maps_reviews',
  ].includes(source.provider))?.url
  if (matchedUrl) return matchedUrl

  const address = placeAddress(place)
  const query = address ? `${place.name}, ${address}` : `${place.location.lat},${place.location.lng}`
  return `https://www.google.com/maps/search/?${new URLSearchParams({ api: '1', query })}`
}

function StopEvidence({ place, weights, activities, budgetHard }: { place: Place; weights: Weights; activities: VideoActivity[]; budgetHard: boolean }) {
  const reviews = place.reviewHighlights.filter(review => review.text && review.author)
  const totalWeight = weightKeys.reduce((total, key) => total + weights[key], 0)
  const priceSource = place.sources.find(source => source.provider === place.price.source)
  const menuSource = place.sources.find(source => source.provider === 'place_website_price')
  const ratingSource = place.sources.find(source => [
    'serpapi_maps_rating', 'serper_maps_rating', 'brave_place_rating', 'place_website_rating',
  ].includes(source.provider))
  const reported = place.reportedSpend
  const reportedSource = place.sources.find(source => source.provider === reported?.source)
  const packageOffer = place.groupOffer
  return <details className="stop-evidence">
    <summary>Điểm phù hợp {place.score.toLocaleString('vi-VN')}/100</summary>
    <dl>{weightKeys.map(key => {
      const score = place.scoreBreakdown?.[key]
      const pricedVisit = place.price.maxVnd != null && ['person', 'group'].includes(place.price.unit)
      const pricedOffer = !budgetHard && packageOffer?.startingPriceVnd != null && ['person', 'group'].includes(packageOffer.priceUnit ?? '')
      const priceMissing = !pricedVisit && !pricedOffer && (budgetHard || reported?.maxVnd == null)
      const ratingMissing = packageOffer ? packageOffer.rating == null || packageOffer.ratingCount == null : place.rating === null || place.ratingCount === null
      const missing = score === undefined || (key === 'price' && priceMissing) || (key === 'reviews' && ratingMissing)
      const weight = (weights[key] / totalWeight).toLocaleString('vi-VN', { style: 'percent', maximumFractionDigits: 1 })
      const displayScore = score === undefined ? 0 : Math.round(score > 1 ? score : score * 100)
      return <div key={key}><dt>{weightLabels[key]} · {weight}</dt><dd>{missing ? 'Chưa có dữ liệu' : displayScore + '/100'}</dd></div>
    })}</dl>
    {!!place.activityMatches?.length && <ul>{[...place.activityMatches].sort((a, b) => b.score - a.score).slice(0, 3).map(match => <li key={match.activityIndex}>
      {activities[match.activityIndex]?.name} · {match.score}/10
    </li>)}</ul>}
    {place.hoursFetchedAt && <p>Giờ mở cửa lấy lúc {clock(place.hoursFetchedAt)} ngày {date(place.hoursFetchedAt)}.</p>}
    {place.price.fetchedAt && <p>Giá tham khảo lấy lúc {clock(place.price.fetchedAt)} ngày {date(place.price.fetchedAt)}.
      {priceSource?.url && <> <a href={priceSource.url} target="_blank" rel="noreferrer">{priceSource.attribution || 'Xem nguồn giá'}</a></>}
    </p>}
    {place.menuPrice?.minVnd != null && place.menuPrice.maxVnd != null &&
      <p>Giá món tìm thấy {money(place.menuPrice.minVnd)} – {money(place.menuPrice.maxVnd)} / món. {menuSource?.url &&
        <a href={menuSource.url} target="_blank" rel="noreferrer">Xem nguồn</a>}</p>}
    {reported?.minVnd != null && reported.maxVnd != null &&
      <p>Chi tiêu do khách báo {reportedRange(reported.minVnd, reported.maxVnd)} / người
        {' · '}{reported.matchedReviewCount}/{reported.pricedReviewCount} đánh giá có giá cùng khoảng.
        {reported.fetchedAt && <> Lấy lúc {clock(reported.fetchedAt)} ngày {date(reported.fetchedAt)}.</>}
        {reportedSource?.url && <> <a href={reportedSource.url} target="_blank" rel="noreferrer">{reportedSource.attribution}</a></>}</p>}
    {place.rating != null && ratingSource?.url && <p>Nguồn đánh giá <a href={ratingSource.url} target="_blank" rel="noreferrer">{ratingSource.attribution || 'Xem nguồn đánh giá'}</a></p>}
    {reviews.length > 0 && <ul className="place-reviews">{reviews.map((review, index) => <li key={index}>
      <div className="media-credit">
        {review.authorPhoto && <img src={review.authorPhoto} alt="" referrerPolicy="no-referrer" loading="lazy" />}
        {review.authorUrl ? <a href={review.authorUrl} target="_blank" rel="noreferrer">{review.author}</a> : <strong>{review.author}</strong>}
      </div>
      <blockquote>{review.text}</blockquote>
      {review.sourceUrl && <a href={review.sourceUrl} target="_blank" rel="noreferrer">Đánh giá gốc trên Google Maps</a>}
    </li>)}</ul>}
    {place.dataStatus !== 'fixture' && <p className="map-attribution" translate="no">{place.sources[0]?.attribution}</p>}
  </details>
}

function PackageInfo({ offer }: { offer: GroupOffer }) {
  return <p><a href={offer.url} target="_blank" rel="noreferrer">{offer.title}</a>
    {offer.startingPriceVnd != null && <> · Từ {money(offer.startingPriceVnd)}{offer.priceUnit === 'person' ? ' / người' : offer.priceUnit === 'group' ? ' / nhóm' : ''}</>}
    {offer.rating != null && <> · {offer.rating.toLocaleString('vi-VN')}/5{offer.ratingCount != null && ` (${offer.ratingCount} đánh giá)`}</>}
  </p>
}

function ReplaceStop({ place, alternatives, disabled, onAction }: { place: Place; alternatives: Place[]; disabled: boolean; onAction: (action: ReplanAction) => void }) {
  const [replacement, setReplacement] = useState('')
  if (!alternatives.length) return null
  return <details className="stop-evidence">
    <summary>Thay địa điểm</summary>
    <form className="replace-stop" onSubmit={event => {
      event.preventDefault()
      if (replacement) onAction({ action: 'replace', placeId: place.canonicalId, replacementPlaceId: replacement })
    }}>
      <label>Điểm thay thế<select value={replacement} onChange={event => setReplacement(event.target.value)} required disabled={disabled}>
        <option value="">Chọn ứng viên</option>
        {alternatives.map(candidate => <option key={candidate.canonicalId} value={candidate.canonicalId}>{candidate.name}</option>)}
      </select></label>
      <button type="submit" className="text-button" disabled={!replacement || disabled}>Thay và tính lại</button>
    </form>
  </details>
}

function ModeIcon({ mode }: { mode: Mode }) {
  if (mode === 'TWO_WHEELER') return <Bike size={14} aria-hidden="true" />
  if (mode === 'WALK') return <Footprints size={14} aria-hidden="true" />
  return <Car size={14} aria-hidden="true" />
}

type LongDistanceMode = 'flight' | 'train' | 'ferry' | 'bus'

function IntercityIcon({ mode, size = 14 }: { mode: LongDistanceMode; size?: number }) {
  const icon = mode === 'flight'
    ? <Plane size={size} aria-hidden="true" />
    : mode === 'train'
      ? <TrainFront size={size} aria-hidden="true" />
      : mode === 'ferry'
        ? <Ship size={size} aria-hidden="true" />
        : <Bus size={size} aria-hidden="true" />
  return <span className={`layla-intercity-icon mode-${mode}`}>{icon}</span>
}

function formatExperienceChip(token: string) {
  if (token.includes(':')) return token.split(':')[1].replace(/_/g, ' ')
  const parts = token.split('.')
  return (parts[1] || parts[0]).replace(/_/g, ' ')
}

function directionsUrl(fromLoc: { lat: number; lng: number } | null | undefined, toLoc: { lat: number; lng: number } | null | undefined, mode: Mode) {
  if (!fromLoc || !toLoc) return null
  const travelmode = mode === 'TWO_WHEELER' ? 'two-wheeler' : mode === 'WALK' ? 'walking' : 'driving'
  return `https://www.google.com/maps/dir/?${new URLSearchParams({
    api: '1',
    origin: `${fromLoc.lat},${fromLoc.lng}`,
    destination: `${toLoc.lat},${toLoc.lng}`,
    travelmode,
  })}`
}

function TravelLegConnector({
  leg, arriveAt, label, fromLoc, toLoc,
}: {
  leg: RouteLeg; arriveAt?: string; label: string;
  fromLoc?: { lat: number; lng: number } | null; toLoc?: { lat: number; lng: number } | null;
}) {
  const mins = leg.durationSeconds != null ? Math.max(1, Math.ceil(leg.durationSeconds / 60)) : null
  const distKm = leg.distanceMeters != null ? km(leg.distanceMeters / 1000) : null
  const dir = directionsUrl(fromLoc, toLoc, leg.mode)
  const endClock = arriveAt ? clock(arriveAt) : (leg.durationSeconds != null
    ? clock(new Date(new Date(leg.departureTime).getTime() + leg.durationSeconds * 1000).toISOString())
    : null)
  return <div className="travel-leg">
    <span className="travel-leg-icon"><ModeIcon mode={leg.mode} /></span>
    <span className="travel-leg-text">
      <strong>{label}</strong>
      {' · '}
      {clock(leg.departureTime)}{endClock ? ` → ${endClock}` : ''}
      {mins != null && ` · ${mins} phút`}
      {distKm != null && ` (${distKm} km)`}
      {mins == null && ' · chưa rõ thời gian chặng'}
    </span>
    {dir && <a className="travel-leg-link" href={dir} target="_blank" rel="noreferrer"><Navigation size={12} />Chỉ đường</a>}
  </div>
}

function periodInfo(iso: string) {
  const hourStr = new Date(iso).toLocaleTimeString('en-GB', { hour: '2-digit', hour12: false, timeZone: 'Asia/Ho_Chi_Minh' })
  const hour = Number(hourStr)
  if (hour >= 5 && hour < 11) return { key: 'morning', label: 'Buổi sáng', tone: 'morning' as const }
  if (hour >= 11 && hour < 14) return { key: 'noon', label: 'Buổi trưa', tone: 'noon' as const }
  if (hour >= 14 && hour < 17) return { key: 'afternoon', label: 'Buổi chiều', tone: 'afternoon' as const }
  if (hour >= 17 && hour < 21) return { key: 'evening', label: 'Buổi tối', tone: 'evening' as const }
  return { key: 'night', label: 'Đêm muộn', tone: 'night' as const }
}

function PeriodIcon({ tone }: { tone: 'morning' | 'noon' | 'afternoon' | 'evening' | 'night' }) {
  if (tone === 'morning' || tone === 'noon') return <Sun size={13} aria-hidden="true" />
  if (tone === 'afternoon') return <Sunset size={13} aria-hidden="true" />
  return <Moon size={13} aria-hidden="true" />
}

function AffiliateCategoryIcon({ category }: { category: 'hotel' | 'bus' | 'train' | 'ferry' | 'car_rental' | 'flight' | 'ticket' }) {
  if (category === 'hotel') return <BedDouble size={16} />
  if (category === 'bus') return <Bus size={16} />
  if (category === 'train') return <TrainFront size={16} />
  if (category === 'ferry') return <Ship size={16} />
  if (category === 'car_rental') return <Car size={16} />
  if (category === 'flight') return <Plane size={16} />
  return <Ticket size={16} />
}

function tierToneClass(tier: string): string {
  if (tier === 'Tiết kiệm') return 'tier-tiet-kiem'
  if (tier === 'Cân bằng') return 'tier-can-bang'
  if (tier === 'Thoải mái') return 'tier-thoai-mai'
  return 'tier-xa-hoa'
}

function formatPlaceTitle(value: string): string {
  return value
    .trim()
    .split(/\s+/)
    .map(word => {
      if (!word || /^[A-Z0-9.]{2,}$/.test(word)) return word
      return word.charAt(0).toUpperCase() + word.slice(1)
    })
    .join(' ')
}

const GENERIC_REASON = 'Chưa có đủ dữ liệu để so khớp trải nghiệm.'

const MORNING_ONLY_ACTIVITY_RE = /săn mây|san may|bình minh|binh minh|sáng sớm|sang som/i

function suggestedActivityText(
  stop: Plan['days'][number]['stops'][number],
  activities: VideoActivity[],
  periodKey: string,
): string {
  const arriveDate = new Date(stop.arriveAt)
  const arriveHour = Number.isNaN(arriveDate.getTime()) ? 12 : arriveDate.getHours()
  const combined = `${stop.place.name} ${stop.place.category} ${(stop.place.experienceFeatures ?? []).join(' ')}`.toLowerCase()
  const isNightlife = /\b(bar|pub|club|nightlife|lounge|cocktail|nobar|speakeasy)\b/.test(combined)
  const isCafe = !isNightlife && /coffee|cafe|tea|bakery|cà phê|ca phe/.test(combined)
  const isFood = !isNightlife && !isCafe && /restaurant|food|dining|seafood|eatery|mì quảng|mỳ quảng|bún|phở|cơm|lẩu|nướng|chay|hải sản|bánh căn|bánh xèo|bánh mì|quán ăn|nhà hàng/.test(combined)

  if (stop.matchedActivityIndex != null && activities[stop.matchedActivityIndex]) {
    const matchedName = activities[stop.matchedActivityIndex].name
    const isNightActivity = /ăn đêm|về đêm|ban đêm|buổi tối|bar|pub|chợ đêm/i.test(matchedName)
    const isFoodActivity = /ăn\s|phở|bún|ẩm thực|hải sản|lẩu|nướng|chay/i.test(matchedName)
    const isMarket = /chợ|market/i.test(combined)
    const activityFitsStop = !(isNightActivity && arriveHour < 16) && !(isFoodActivity && !isFood && !isCafe && !isMarket)
    if (activityFitsStop && !(arriveHour >= 11 && MORNING_ONLY_ACTIVITY_RE.test(matchedName))) {
      return `Gợi ý cho hoạt động “${matchedName}”`
    }
    if (isCafe && arriveHour >= 11 && MORNING_ONLY_ACTIVITY_RE.test(matchedName)) {
      return arriveHour >= 18
        ? 'Gợi ý hoạt động: Cà phê chill buổi tối & thư giãn'
        : 'Gợi ý hoạt động: Thưởng thức cà phê chiều, thư giãn & check-in'
    }
  }
  const reason = stop.place.reasons[0]?.trim()
  if (reason && reason !== GENERIC_REASON && !(arriveHour >= 11 && MORNING_ONLY_ACTIVITY_RE.test(reason))) {
    const cleaned = reason.replace(/\s*\([^)]*[._][^)]*\)/g, '').trim()
    return `Gợi ý hoạt động: ${cleaned}`
  }
  if (isNightlife) {
    return 'Gợi ý hoạt động: Chill bar đêm, đồ uống & âm nhạc'
  }
  if (isFood) {
    return /chay|vegetarian|vegan/.test(combined)
      ? 'Gợi ý hoạt động: Thưởng thức ẩm thực chay'
      : 'Gợi ý hoạt động: Thưởng thức ẩm thực địa phương'
  }
  if (isCafe) {
    if (periodKey === 'morning' && arriveHour < 10) {
      return 'Gợi ý hoạt động: Cà phê sáng, săn mây & nghỉ chân'
    }
    return arriveHour >= 18
      ? 'Gợi ý hoạt động: Cà phê chill buổi tối & thư giãn'
      : 'Gợi ý hoạt động: Thưởng thức cà phê chiều, thư giãn & check-in'
  }
  if (/food|restaurant|dining|street|market|eatery/.test(combined)) {
    return periodKey === 'evening' || periodKey === 'night'
      ? 'Gợi ý hoạt động: Ăn tối, dạo chợ đêm & thưởng thức ẩm thực địa phương'
      : 'Gợi ý hoạt động: Thưởng thức ẩm thực địa phương'
  }
  if (/nature|park|lake|waterfall|hill|mountain|beach|view/.test(combined)) {
    return 'Gợi ý hoạt động: Ngắm cảnh thiên nhiên, dạo chơi & check-in'
  }
  if (/temple|pagoda|museum|history|culture|landmark|church/.test(combined)) {
    return 'Gợi ý hoạt động: Tham quan văn hóa, lịch sử & chụp ảnh'
  }
  if (/hotel|hostel|homestay|resort|lodging|stay/.test(combined)) {
    return 'Gợi ý hoạt động: Nhận phòng, nghỉ ngơi & chuẩn bị chặng tiếp theo'
  }
  return 'Gợi ý hoạt động: Tham quan, khám phá & trải nghiệm địa điểm'
}

export function Results({
  plan,
  onAction,
  disabled,
  historical = false,
  onEditPreferences,
  onReplan,
}: {
  plan: Plan
  onAction: (action: ReplanAction) => void
  disabled: boolean
  historical?: boolean
  onEditPreferences?: () => void
  onReplan?: () => void
}) {
  const [view, setView] = useState<'itinerary' | 'evidence'>('itinerary')
  const [dayFilter, setDayFilter] = useState<number | null>(null)
  const [focusedLabel, setFocusedLabel] = useState<string | undefined>(undefined)
  const [lockTarget, setLockTarget] = useState<{ stop: Stop; dayNum: number; timing: MustVisitTiming } | null>(null)
  const [fullMap, setFullMap] = useState(false)
  const [playIntro, setPlayIntro] = useState(false)
  const [introActive, setIntroActive] = useState(false)
  const [mapOverlayVisible, setMapOverlayVisible] = useState(false)
  const [revealedCount, setRevealedCount] = useState(Infinity)
  const lastAnimatedPlan = useRef('')
  const introCancelRef = useRef<(() => void) | null>(null)

  const finishIntro = () => {
    introCancelRef.current?.()
    introCancelRef.current = null
    setIntroActive(false)
    setPlayIntro(false)
    setMapOverlayVisible(false)
    setFullMap(false)
    setRevealedCount(Infinity)
  }

  const startIntro = (dayNumber: number | null) => {
    introCancelRef.current?.()
    introCancelRef.current = null
    setView('itinerary')
    setDayFilter(dayNumber)
    setRevealedCount(0)
    setIntroActive(true)
    setFullMap(true)
    setMapOverlayVisible(true)
    setPlayIntro(true)
  }

  const waitAbortable = (ms: number) => new Promise<boolean>(resolve => {
    let done = false
    const timer = window.setTimeout(() => {
      if (done) return
      done = true
      introCancelRef.current = null
      resolve(true)
    }, ms)
    introCancelRef.current = () => {
      if (done) return
      done = true
      window.clearTimeout(timer)
      resolve(false)
    }
  })

  useEffect(() => {
    const key = `${plan.generatedAt}:${plan.itineraryVersion}`
    if (!historical && plan.days.some(d => d.stops.length > 0) && lastAnimatedPlan.current !== key) {
      lastAnimatedPlan.current = key
      if (!window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
        startIntro(plan.days.length > 1 ? null : (plan.days[0]?.day ?? 1))
      }
    }
    return () => { introCancelRef.current?.() }
  }, [plan.generatedAt, plan.itineraryVersion, historical, plan.days])

  useEffect(() => {
    if (!fullMap && !introActive) return
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') finishIntro()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [fullMap, introActive])

  const allStops = plan.days.flatMap(d => d.stops)
  const mock = plan.dataStatus === 'fixture'
  const geoapify = plan.sources.some(source => source.provider === 'geoapify_routes')
  const costs = plan.totals.costVndRange
  const transport = plan.preferences.transport
  const selfManaged = transport?.method === 'self'
  const transportCost = selfManaged ? null : plan.totals.transportCostVnd
  const finalCost = transportCost != null && costs ? costs.map(cost => cost + transportCost) : null
  const activities = plan.dna.activities ?? []
  const groups = plan.dna.groups ?? []
  const groupedActivities = new Set(groups.flatMap(group => group.activityIndices))
  const alternatives = plan.candidates.filter(place => place.openWindows.length > 0 &&
    !allStops.some(stop => stop.place.canonicalId === place.canonicalId))
  const visibleDays = dayFilter == null ? plan.days : plan.days.filter(d => d.day === dayFilter)
  const activeMapDay = dayFilter
  const activeDayStopsCount = dayFilter == null ? allStops.length : (plan.days.find(d => d.day === dayFilter)?.stops.length ?? 0)
  const originLabel = formatPlaceTitle(plan.preferences.origin)
  const regionLabel = formatPlaceTitle(plan.preferences.region)
  const endLabel = plan.preferences.tripEnd === 'destination' ? regionLabel : originLabel
  const intercityMode = plan.preferences.intercityTransport
  const longDistanceMode: LongDistanceMode | null =
    intercityMode === 'flight' || intercityMode === 'train' || intercityMode === 'ferry' || intercityMode === 'bus'
      ? intercityMode
      : null
  const flightAirports = longDistanceMode === 'flight'
    ? resolveFlightAirports(plan.originPoint?.location, plan.destinationPoint?.location)
    : null
  const hasRealVideo =
    plan.videoSource?.kind === 'upload' ||
    plan.videoSource?.kind === 'direct_url' ||
    plan.videoSource?.kind === 'youtube' ||
    plan.videoSource?.kind === 'social_oembed' ||
    plan.videoSource?.kind === 'connector'

  const handleStopReached = async (stopNumber: number) => {
    setMapOverlayVisible(false)
    if (!(await waitAbortable(320))) return
    setRevealedCount(stopNumber)
    window.requestAnimationFrame(() => {
      document.getElementById(`stop-card-seq-${stopNumber}`)?.scrollIntoView({
        behavior: 'smooth',
        block: 'center',
      })
    })
    if (!(await waitAbortable(1400))) return
    if (stopNumber < activeDayStopsCount) {
      setMapOverlayVisible(true)
      await waitAbortable(380)
    } else {
      finishIntro()
    }
  }

  return <section className="result layla-result" aria-label={`Lịch trình phiên bản ${plan.itineraryVersion}`}>
    <header className="layla-route-bar">
      <div className="layla-route-stepper">
        <span className="layla-route-endpoint">
          {longDistanceMode ? <IntercityIcon mode={longDistanceMode} size={14} /> : <MapPin size={14} />}
          {flightAirports ? `${originLabel} (${flightAirports.dep.code})` : originLabel}
        </span>
        <span className="layla-route-connector">
          {longDistanceMode ? <IntercityIcon mode={longDistanceMode} size={14} /> : <ModeIcon mode={plan.preferences.travelMode} />}
        </span>
        <div className="layla-route-destination">
          <strong>{flightAirports ? `${regionLabel} (${flightAirports.arr.code})` : regionLabel}</strong>
          <span>{date(plan.preferences.startAt)} · {plan.preferences.days} ngày · {plan.preferences.travelers} người</span>
        </div>
        <span className="layla-route-connector">
          {longDistanceMode && plan.preferences.tripEnd === 'origin'
            ? <IntercityIcon mode={longDistanceMode} size={14} />
            : <ModeIcon mode={plan.preferences.travelMode} />}
        </span>
        <span className="layla-route-endpoint"><MapPin size={14} />{endLabel}</span>
      </div>

      <div className="layla-toolbar-row">
        <div className="day-filter-pills" role="group" aria-label="Lọc theo ngày">
          {plan.days.length > 1 && <button type="button" aria-pressed={view === 'itinerary' && dayFilter === null}
            onClick={() => { setView('itinerary'); setDayFilter(null) }}>Tất cả</button>}
          {plan.days.map(d => <button key={d.day} type="button" aria-pressed={view === 'itinerary' && dayFilter === d.day}
            onClick={() => { setView('itinerary'); setDayFilter(d.day) }}>Ngày {d.day}</button>)}
        </div>
        <div className="layla-toolbar-actions">
          <span className={`status ${mock ? 'neutral' : 'positive'}`}>
            {mock ? 'MOCK' : plan.dataStatus === 'partial' ? 'PARTIAL' : 'LIVE'} · V{plan.itineraryVersion}
          </span>
          <button type="button" className="layla-pill-btn" aria-pressed={view === 'evidence'}
            onClick={() => setView(current => current === 'evidence' ? 'itinerary' : 'evidence')}>
            <FileText size={14} />{view === 'evidence' ? 'Xem lịch trình' : 'Video & Nguồn'}
          </button>
        </div>
      </div>
    </header>

    {view === 'evidence' ? <div className="layla-evidence-wrap">
      <div className="evidence">
        <div className="evidence-head">
          <h3>Nguồn dữ liệu &amp; Đối chiếu {hasRealVideo ? 'video' : 'yêu cầu'}</h3>
          <button type="button" className="layla-pill-btn" onClick={() => setView('itinerary')}>← Quay lại lịch trình</button>
        </div>
        {(plan.changes?.length ?? 0) > 0 && <>
          <h3>Thay đổi ở phiên bản V{plan.itineraryVersion}</h3>
          <ul>
            {plan.changes.map((chg, i) => (
              <li key={i}>
                {chg.name ? <><strong>{chg.name}</strong>: </> : null}
                {chg.reason || chg.type}
              </li>
            ))}
          </ul>
        </>}
        {Array.from(
          new Map(plan.sources.map(s => [`${s.attribution || s.provider}|${s.status}`, s])).values()
        ).map((s, index) => <p key={`${s.provider}-${index}`}>
          <strong>{s.attribution || s.provider}</strong> · {s.status.toUpperCase()}<br />
          <span className="muted">{date(s.fetchedAt)} {clock(s.fetchedAt)}</span>
        </p>)}
        <h3>Vì sao xếp lịch như vậy?</h3>
        {plan.explanations.map((reason, i) => <p key={i}>{reason}</p>)}
        {plan.warnings.length > 0 && <><h3>Điều cần lưu ý</h3><ul>{plan.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul></>}
        <h3>{hasRealVideo ? 'Hoạt động trong video' : 'Trải nghiệm mục tiêu từ yêu cầu'}</h3>
        {plan.videoSource && <p className="muted">{plan.videoSource.status === 'fixture' ? 'DNA minh họa (MOCK)' :
          plan.videoSource.kind === 'upload' ? 'Tệp tải lên' : plan.videoSource.provider ?? 'Link tải trực tiếp'}</p>}
        {groups.map((group, index) => {
          const scheduled = allStops.some(stop => stop.place.groupOffer?.groupIndex === index)
          const matchedCount = group.activityIndices.filter(i => allStops.some(stop => stop.matchedActivityIndex === i)).length
          const offers = (plan.groupOffers ?? []).filter(offer => offer.groupIndex === index)
          return <details className="stop-evidence" key={index} open>
            <summary>{group.title} · {scheduled ? 'Đã xếp cả nhóm' : matchedCount > 0 ? `Có ${matchedCount}/${group.activityIndices.length} hoạt động tương ứng trong lịch` : group.status === 'unclear' ? 'Chưa rõ bối cảnh chung' : 'Chưa có điểm tương ứng trong lịch'}</summary>
            <p>{group.context}</p>
            <p className="muted">{group.evidence}</p>
            <ol>{group.activityIndices.map(i => {
              const act = activities[i]
              if (!act) return null
              return <li key={i}><strong>{act.name}</strong>{hasRealVideo ? ` · ${videoTime(act.startSeconds)}–${videoTime(act.endSeconds)}` : ''}{!group.requiredIndices.includes(i) && ' (tùy chọn)'}{act.features.length > 0 && <p className="muted">{act.features.join(' · ')}</p>}</li>
            })}</ol>
            {!scheduled && offers.slice(0, 3).map(offer => <section key={offer.url}><PackageInfo offer={offer} />
              <p>{offer.note}</p><p className="muted">Đã đối chiếu {offer.matchedIndices.map(i => activities[i]?.name).join(', ')}.</p>
            </section>)}
          </details>
        })}
        {!!activities.length && <ol className="activity-timeline">{activities.map((activity, index) => {
          if (groupedActivities.has(index)) return null
          const scheduled = allStops.some(stop => stop.matchedActivityIndex === index)
          return <li key={index}><strong>{activity.name}</strong>{hasRealVideo ? ` · ${videoTime(activity.startSeconds)}–${videoTime(activity.endSeconds)}` : ''}
            <p>{activity.features.join(' · ')}</p>
            <span className="muted">{scheduled ? 'Có điểm tương ứng trong lịch' : 'Chưa có điểm tương ứng trong lịch'}</span>
          </li>
        })}</ol>}
      </div>
    </div> : <div className="layla-itinerary-scroll">
      <div className="layla-timeline-container">
        <div className="layla-map-banner" role="region" aria-label="Bản đồ lộ trình chuyến đi">
          {!(fullMap && mapOverlayVisible) && <TripMap compact plan={plan} selectedDay={activeMapDay} focusedLabel={focusedLabel} />}
          <div className="layla-map-banner-actions">
            <button type="button" className="layla-replay-map-btn" title="Phát lại hành trình" aria-label="Phát lại hành trình"
              onClick={() => startIntro(dayFilter)}>
              <Play size={13} />
            </button>
            <button type="button" className="layla-expand-map-btn" onClick={() => {
              setIntroActive(false)
              setPlayIntro(false)
              setRevealedCount(Infinity)
              setFullMap(true)
              setMapOverlayVisible(true)
            }}>
              <Maximize2 size={14} /> Xem bản đồ lớn
            </button>
          </div>
        </div>

        {!allStops.length && <p className="result-notice">Chưa xếp được lượt ghé. Xem trạng thái từng trải nghiệm trong Video &amp; Nguồn.</p>}

        <div className="layla-timeline">
          {visibleDays.map(day => {
            const dayIndex = plan.days.findIndex(d => d.day === day.day)
            const dayOffset = visibleDays.slice(0, visibleDays.findIndex(d => d.day === day.day)).reduce((sum, d) => sum + d.stops.length, 0)
            if (introActive && dayOffset >= revealedCount) return null
            const dayTravelSecs = day.stops.reduce((acc, s) => acc + (s.leg.durationSeconds ?? 0), 0)
              + ((day.endLeg ?? day.returnLeg)?.durationSeconds ?? 0)
            const dayTravelMins = Math.round(dayTravelSecs / 60)
            const dayDistKm = (day.stops.reduce((acc, s) => acc + (s.leg.distanceMeters ?? 0), 0)
              + ((day.endLeg ?? day.returnLeg)?.distanceMeters ?? 0)) / 1000
            const dayStartClock = day.stops[0] ? clock(day.stops[0].leg.departureTime) : ''
            const dayEndClock = (day.endLeg ?? day.returnLeg)
              ? clock(new Date(new Date((day.endLeg ?? day.returnLeg)!.departureTime).getTime() + ((day.endLeg ?? day.returnLeg)!.durationSeconds ?? 0) * 1000).toISOString())
              : (day.stops.at(-1) ? clock(day.stops.at(-1)!.departAt) : '')
            const startPointLoc = dayIndex === 0
              ? (longDistanceMode ? plan.destinationPoint?.location : plan.originPoint?.location)
              : (plan.preferences.tripEnd === 'destination' ? plan.destinationPoint?.location : plan.originPoint?.location)
            const endPointLoc = day.endLeg ? plan.destinationPoint?.location : plan.originPoint?.location
            const milestones = dayIndex === 0 && !introActive ? (plan.bookingMilestones ?? []) : []
            const dayStays = (plan.staySuggestions ?? []).filter(s => s.nightDay == null || s.nightDay === day.day)
            const showStayAfterDay = !introActive && dayStays.length > 0 && (
              dayIndex < plan.days.length - 1 || plan.preferences.tripEnd === 'destination'
            )
            let lastPeriod = ''
            return <section key={day.day} className="layla-day-section" aria-label={`Ngày ${day.day}`}>
              <div className="layla-day-header">
                <span className={`layla-day-pin${dayIndex === 0 && longDistanceMode ? ' is-intercity' : ''}`}>
                  {dayIndex === 0 && longDistanceMode
                    ? <IntercityIcon mode={longDistanceMode} size={15} />
                    : <MapPin size={15} />}
                </span>
                <div>
                  <h3>Ngày {day.day} <span>{date(day.date + 'T00:00:00+07:00')}</span></h3>
                  {day.stops.length > 0 && <p className="day-summary">
                    {dayStartClock} – {dayEndClock} · {day.stops.length} điểm · {dayTravelMins} phút đi lại · {km(dayDistKm)} km
                  </p>}
                </div>
              </div>

              {milestones.map((ms, mIdx) => (
                <div key={`${ms.stage}-${mIdx}`} className="layla-milestone-card">
                  <div className="layla-milestone-main">
                    <span className={`layla-booking-icon tone-${ms.category}`}>
                      <AffiliateCategoryIcon category={ms.category} />
                    </span>
                    <div className="layla-milestone-copy">
                      <strong>{ms.title}</strong>
                      <span>{ms.subtitle}</span>
                    </div>
                  </div>
                  <div className="layla-milestone-actions">
                    {ms.links.map((link, lIdx) => (
                      <a
                        key={`${link.partner}-${lIdx}`}
                        className={lIdx === 0 ? 'layla-book-btn primary' : 'layla-book-btn'}
                        href={link.url}
                        target="_blank"
                        rel="noopener noreferrer sponsored"
                      >
                        {link.label} · {link.partner} <ExternalLink size={12} />
                      </a>
                    ))}
                  </div>
                </div>
              ))}

              {day.stops.map((stop, index) => {
                const seqIndex = dayOffset + index
                if (introActive && seqIndex >= revealedCount) return null
                const isNewlyRevealed = introActive && seqIndex === revealedCount - 1
                const prevLoc = index === 0 ? startPointLoc : day.stops[index - 1].place.location
                const legLabel = index === 0
                  ? (dayIndex === 0
                    ? (longDistanceMode ? `Xuất phát tại ${plan.preferences.region}` : `Xuất phát từ ${plan.preferences.origin}`)
                    : 'Di chuyển tới điểm đầu')
                  : `Từ ${day.stops[index - 1].place.name}`
                const chips = [...new Set((stop.place.experienceFeatures ?? []).map(formatExperienceChip))].slice(0, 2)
                const period = periodInfo(stop.arriveAt)
                const showPeriod = period.key !== lastPeriod
                lastPeriod = period.key
                const activityLine = suggestedActivityText(stop, activities, period.key)
                const priceLabel = stopPrice(stop.place)
                const matchedAct = stop.matchedActivityIndex != null ? activities[stop.matchedActivityIndex] : undefined
                const isNightMatched = Boolean(
                  matchedAct && (
                    matchedAct.features.some(f => f.includes('time_context:night')) ||
                    /\b(về đêm|ban đêm|buổi tối|lên đèn|night)\b/i.test(matchedAct.name)
                  )
                )

                const gapMins = index > 0
                  ? Math.round((new Date(stop.leg.departureTime).getTime() - new Date(day.stops[index - 1].departAt).getTime()) / 60000)
                  : 0

                return <div key={stop.place.canonicalId} id={`stop-card-seq-${seqIndex + 1}`}
                  className={`stop-block${isNewlyRevealed ? ' stop-reveal-enter' : ''}`}>
                  {gapMins >= 120 && <div className="layla-rest-note">
                    <span className="layla-rest-icon"><BedDouble size={14} /></span>
                    <div>
                      <strong>Check-in / Nghỉ ngơi tại khách sạn</strong>
                      <span>{clock(day.stops[index - 1].departAt)} – {clock(stop.leg.departureTime)}</span>
                    </div>
                  </div>}
                  {showPeriod && <div className={`period-pill ${period.tone}`}><PeriodIcon tone={period.tone} /><span>{period.label}</span></div>}
                  <TravelLegConnector leg={stop.leg} arriveAt={stop.arriveAt} label={legLabel} fromLoc={prevLoc} toLoc={stop.place.location} />
                  <div className="layla-stop-row">
                    <div className="layla-stop-rail">
                      <button type="button" className="pin-button" title="Xem trên bản đồ" onClick={() => {
                        setFocusedLabel(String(seqIndex + 1))
                      }}>{seqIndex + 1}</button>
                      <div className="stop-time"><strong>{clock(stop.arriveAt)}</strong><span>{clock(stop.departAt)}</span></div>
                    </div>

                    <article className="layla-stop-card">
                      <div className="layla-stop-thumb">
                        <PlaceGallery compact place={stop.place} mapsUrl={googleMapsSearch(stop.place)} region={plan.preferences.region} visitAt={stop.arriveAt} />
                      </div>
                      <div className="layla-stop-content">
                        <div className="layla-stop-head">
                          <div className="stop-title">
                            <h4>{stop.place.groupOffer ? groups[stop.place.groupOffer.groupIndex]?.title || stop.place.name : stop.place.name}</h4>
                            {stop.locked && <LockKeyhole size={14} aria-label="Điểm bắt buộc" />}
                          </div>
                          <span className="stop-duration">
                            {stop.visitDurationMinutes} phút{(stop.place.activityWeight ?? 1) >= 2 ? ' · Điểm lớn' : ''}
                          </span>
                        </div>
                        <p className="stop-address"><MapPin size={13} />{placeAddress(stop.place) || plan.preferences.region}</p>
                        {hasRealVideo && <p className="stop-activity-hint">{activityLine}</p>}
                        {(stop.matchedActivityIndex != null || isNightMatched || chips.length > 0) && <div className="stop-badges">
                          {stop.matchedActivityIndex != null && (
                            <span className="stop-badge matched">
                              <Sparkles size={11} /> {hasRealVideo ? 'Khớp video' : 'Khớp yêu cầu'}
                            </span>
                          )}
                          {isNightMatched && <span className="experience-chip">Về đêm</span>}
                          {chips.map(chip => <span className="experience-chip" key={chip}>{chip}</span>)}
                        </div>}
                        {stop.place.groupOffer ? <>
                          <PackageInfo offer={stop.place.groupOffer} />
                        </> : (priceLabel || stop.place.rating !== null) && <div className="stop-meta">
                          {priceLabel && <span>{priceLabel}</span>}
                          {stop.place.rating !== null && <span className="stop-rating"><Star size={12} /> {stop.place.rating}/5{stop.place.ratingCount != null ? ` (${stop.place.ratingCount})` : ''}</span>}
                        </div>}

                        <details className="stop-evidence">
                          <summary>Chi tiết &amp; Tùy chọn ({stop.place.score.toLocaleString('vi-VN')}/100)</summary>
                          <StopEvidence place={stop.place} weights={plan.preferences.weights} activities={activities} budgetHard={plan.preferences.budgetHard} />
                          {!historical && !stop.locked && <ReplaceStop place={stop.place} alternatives={alternatives} disabled={disabled} onAction={onAction} />}
                          <div className="stop-actions">
                            {!historical && <>
                              {stop.locked ? <>
                                <button disabled={disabled} className="text-button" onClick={() => onAction({ action: 'unlock', placeId: stop.place.canonicalId })}>
                                  <LockKeyholeOpen size={14} />Bỏ bắt buộc
                                </button>
                                <button
                                  disabled={disabled}
                                  className="text-button"
                                  onClick={() => {
                                    const existing = plan.preferences.mustVisitTimings?.[stop.place.canonicalId]
                                      ?? plan.preferences.mustVisitTimings?.[stop.place.name]
                                    setLockTarget({
                                      stop,
                                      dayNum: day.day,
                                      timing: existing ?? { mode: 'exact', exactTime: clock(stop.arriveAt), day: plan.preferences.days > 1 ? day.day : null },
                                    })
                                  }}
                                >
                                  <LockKeyhole size={14} />
                                  {formatTimingBadge(
                                    plan.preferences.mustVisitTimings?.[stop.place.canonicalId]
                                      ?? plan.preferences.mustVisitTimings?.[stop.place.name]
                                  ) ?? 'Đổi giờ bắt buộc'}
                                </button>
                              </> : (
                                <button
                                  disabled={disabled}
                                  className="text-button"
                                  onClick={() => setLockTarget({
                                    stop,
                                    dayNum: day.day,
                                    timing: { mode: 'any', exactTime: null, day: null },
                                  })}
                                >
                                  <LockKeyhole size={14} />Bắt buộc ghé
                                </button>
                              )}
                              <button disabled={disabled || stop.locked} className="text-button" onClick={() => onAction({ action: 'remove', placeId: stop.place.canonicalId })}>
                                <Trash2 size={14} />Bỏ điểm này
                              </button>
                            </>}
                            {stop.place.mapsUrl && <a href={stop.place.mapsUrl} target="_blank" rel="noreferrer">{geoapify ? 'OpenStreetMap' : 'Google Maps'} <ExternalLink size={13} /></a>}
                          </div>
                          <Photo place={stop.place} />
                        </details>
                      </div>
                    </article>
                  </div>
                </div>
              })}

              {!introActive && (day.endLeg ?? day.returnLeg) && <TravelLegConnector
                leg={(day.endLeg ?? day.returnLeg)!}
                label={day.endLeg ? `Di chuyển đến ${plan.preferences.region}` : `Quay về ${plan.preferences.origin}`}
                fromLoc={day.stops.at(-1)?.place.location}
                toLoc={endPointLoc}
              />}

              {!introActive && day.stops.length > 0 && !showStayAfterDay && (() => {
                const [endH, endM] = dayEndClock.split(':').map(Number)
                const endTotalMins = Number.isFinite(endH) && Number.isFinite(endM) ? endH * 60 + endM : 0
                const dayEndLimitHour = plan.preferences.dayEndHour ?? 22
                const remainingMins = endH < 5 ? 0 : (dayEndLimitHour * 60) - endTotalMins
                if (remainingMins >= 120) {
                  const targetClock = `${String(dayEndLimitHour).padStart(2, '0')}:00`
                  return <div className="layla-rest-note">
                    <span className="layla-rest-icon"><BedDouble size={14} /></span>
                    <div>
                      <strong>Check-in / Nghỉ ngơi tại khách sạn</strong>
                      <span>{dayEndClock} – {targetClock}</span>
                    </div>
                  </div>
                }
                if (endH >= 18 || endH < 5) {
                  return <div className="layla-rest-note">
                    <span className="layla-rest-icon"><BedDouble size={14} /></span>
                    <div>
                      <strong>Nghỉ ngơi tại khách sạn</strong>
                      <span>Từ {dayEndClock}</span>
                    </div>
                  </div>
                }
                return null
              })()}

              {showStayAfterDay && <div className="layla-stay-section" aria-label="Gợi ý lưu trú">
                <div className="layla-stay-head">
                  <span className="layla-booking-icon tone-hotel"><BedDouble size={16} /></span>
                  <div>
                    <strong>{dayIndex === 0 ? `Nghỉ ngơi & Nhận phòng tại ${regionLabel}` : `Nghỉ ngơi tại ${regionLabel}`} · Đêm {day.day}</strong>
                    <span>Tự động lọc theo ngân sách và phản hồi đánh giá từ khách du lịch</span>
                  </div>
                </div>
                <div className="layla-stay-list">
                  {dayStays.map((stay, sIdx) => (
                    <article key={`${stay.name}-${sIdx}`} className="layla-stay-card">
                      <div className="layla-stay-thumb">
                        {stay.thumbnailUrl ? (
                          <img src={stay.thumbnailUrl} alt={stay.name} loading="lazy" referrerPolicy="no-referrer" />
                        ) : (
                          <div className="stop-thumb-tile tone-stay"><BedDouble size={22} strokeWidth={1.5} /><span>Lưu trú</span></div>
                        )}
                      </div>
                      <div className="layla-stay-body">
                        <div className="layla-stay-title-row">
                          <h4>{stay.name}</h4>
                          <span className={`luxury-tier-pill ${tierToneClass(stay.luxuryTier)}`}>
                            Mức độ sang trọng: {stay.luxuryTier}
                          </span>
                          {stay.dataStatus === 'fixture' && <span className="status neutral">MOCK</span>}
                        </div>
                        <p className="stop-address"><MapPin size={13} />{stay.address || plan.preferences.region}</p>
                        <div className="layla-stay-meta">
                          {stay.rating != null && <span className="stop-rating"><Star size={12} /> {stay.rating}/5{stay.ratingCount != null ? ` (${stay.ratingCount})` : ''}</span>}
                          {(stay.otaSignals?.length ?? 0) > 0 && <span className="experience-chip">Có mặt trên {stay.otaSignals!.join(', ')}</span>}
                          {stay.mapsUrl && <a href={stay.mapsUrl} target="_blank" rel="noreferrer" className="layla-stay-map-link">Google Maps <ExternalLink size={12} /></a>}
                        </div>
                      </div>
                      <div className="layla-stay-actions">
                        {stay.links.map((link, lIdx) => (
                          <a
                            key={`${link.partner}-${lIdx}`}
                            className={lIdx === 0 ? 'layla-book-btn primary' : 'layla-book-btn'}
                            href={link.url}
                            target="_blank"
                            rel="noopener noreferrer sponsored"
                          >
                            {link.label} · {link.partner} <ExternalLink size={12} />
                          </a>
                        ))}
                      </div>
                    </article>
                  ))}
                </div>
              </div>}
            </section>
          })}
        </div>

        {!introActive && (plan.affiliateOffers?.length ?? 0) > 0 && <section className="layla-booking-shelf" aria-label="Vé tham quan và Combo">
          <div className="layla-booking-head">
            <div>
              <h3>Vé tham quan &amp; Combo gợi ý</h3>
              <p>Vé vào cổng, cáp treo &amp; combo du lịch phù hợp với hành trình {plan.preferences.region}.</p>
            </div>
            <span className="layla-booking-disclosure">Liên kết đối tác</span>
          </div>
          <div className="layla-booking-grid">
            {plan.affiliateOffers!.map((offer, idx) => (
              <a
                key={`${offer.category}-${offer.partner}-${idx}`}
                className="layla-booking-card"
                href={offer.url}
                target="_blank"
                rel="noopener noreferrer sponsored"
              >
                <span className={`layla-booking-icon tone-${offer.category}`}>
                  <AffiliateCategoryIcon category={offer.category} />
                </span>
                <div className="layla-booking-copy">
                  <div className="layla-booking-title">
                    <strong>{offer.title}</strong>
                    <span className="layla-booking-partner">{offer.partner}</span>
                  </div>
                  <span>{offer.subtitle}</span>
                </div>
                <ExternalLink size={14} className="layla-booking-arrow" />
              </a>
            ))}
          </div>
        </section>}
      </div>
    </div>}

    <footer className="layla-bottom-bar">
      <div className="layla-bottom-summary">
        <strong>Tổng: {km(plan.totals.distanceKm)} km · {plan.totals.travelMinutes} phút di chuyển</strong>
        <span>
          {finalCost ? `Tạm tính ${money(finalCost[0])} – ${money(finalCost[1])}`
            : costs ? `Điểm có giá ${money(costs[0])} – ${money(costs[1])}`
              : 'Chưa gồm lưu trú & chi phí phát sinh'}
        </span>
      </div>
      <div className="layla-bottom-actions">
        {onEditPreferences && <button type="button" className="layla-btn-ghost" onClick={onEditPreferences}>
          <SlidersHorizontal size={14} />Chỉnh điều kiện
        </button>}
        {onReplan && <button type="button" className="layla-btn-primary" disabled={disabled} onClick={onReplan}>
          Tính lại lịch
        </button>}
      </div>
    </footer>

    {lockTarget && <Modal title="Chọn mốc thời gian điểm bắt buộc" onClose={() => setLockTarget(null)}>
      <div style={{ display: 'grid', gap: 12 }}>
        <p style={{ margin: 0, fontSize: 14 }}>
          Bạn muốn ghé <strong>{lockTarget.stop.place.name}</strong> vào khung giờ nào khi tính lại lịch?
        </p>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
          {([
            ['any', 'Tự động (linh hoạt)'],
            ['morning', 'Sáng (07–11h)'],
            ['lunch', 'Trưa (11–14h)'],
            ['afternoon', 'Chiều (14–17h30)'],
            ['evening', 'Tối (17h30+)'],
            ['exact', 'Giờ cụ thể'],
          ] as [MustVisitTimingMode, string][]).map(([mode, label]) => {
            const active = lockTarget.timing.mode === mode
            return <button
              key={mode}
              type="button"
              onClick={() => setLockTarget(prev => prev ? {
                ...prev,
                timing: {
                  ...prev.timing,
                  mode,
                  exactTime: mode === 'exact' ? (prev.timing.exactTime || clock(prev.stop.arriveAt)) : null,
                },
              } : null)}
              style={{
                padding: '7px 12px',
                borderRadius: 999,
                border: active ? '1px solid #0f766e' : '1px solid #cbd5e1',
                background: active ? '#0f766e' : '#fff',
                color: active ? '#fff' : '#0f172a',
                fontSize: 13,
                fontWeight: active ? 600 : 500,
                cursor: 'pointer',
              }}
            >
              {label}
            </button>
          })}
          <button
            type="button"
            onClick={() => setLockTarget(prev => prev ? {
              ...prev,
              timing: {
                mode: 'exact',
                exactTime: clock(prev.stop.arriveAt),
                day: plan.preferences.days > 1 ? prev.dayNum : null,
              },
            } : null)}
            style={{
              padding: '7px 12px',
              borderRadius: 999,
              border: '1px solid #cbd5e1',
              background: '#f8fafc',
              color: '#0f172a',
              fontSize: 13,
              cursor: 'pointer',
            }}
          >
            Giữ giờ hiện tại ({clock(lockTarget.stop.arriveAt)})
          </button>
        </div>
        {lockTarget.timing.mode === 'exact' && <label style={{ display: 'grid', gap: 4, fontSize: 13 }}>
          Nhập giờ muốn ghé
          <input
            type="time"
            value={lockTarget.timing.exactTime ?? clock(lockTarget.stop.arriveAt)}
            onChange={e => setLockTarget(prev => prev ? {
              ...prev,
              timing: { ...prev.timing, exactTime: e.target.value || clock(prev.stop.arriveAt) },
            } : null)}
            style={{ width: 140, padding: '6px 10px', borderRadius: 8, border: '1px solid #cbd5e1', fontSize: 14 }}
          />
        </label>}
        {plan.preferences.days > 1 && <label style={{ display: 'grid', gap: 4, fontSize: 13 }}>
          Ngày muốn ghé (tùy chọn)
          <select
            value={lockTarget.timing.day ?? ''}
            onChange={e => setLockTarget(prev => prev ? {
              ...prev,
              timing: { ...prev.timing, day: e.target.value ? Number(e.target.value) : null },
            } : null)}
            style={{ width: 180, padding: '6px 10px', borderRadius: 8, border: '1px solid #cbd5e1', fontSize: 14 }}
          >
            <option value="">Ngày bất kỳ</option>
            {Array.from({ length: plan.preferences.days }, (_, i) => (
              <option key={i + 1} value={i + 1}>Ngày {i + 1}</option>
            ))}
          </select>
        </label>}
        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8, marginTop: 4 }}>
          <button type="button" className="text-button" onClick={() => setLockTarget(null)}>Hủy</button>
          <button
            type="button"
            className="primary"
            disabled={disabled}
            onClick={() => {
              const target = lockTarget
              setLockTarget(null)
              onAction({ action: 'lock', placeId: target.stop.place.canonicalId, timing: target.timing })
            }}
          >
            Khóa &amp; Tính lại lịch
          </button>
        </div>
      </div>
    </Modal>}

    {introActive && !mapOverlayVisible && (
      <button type="button" className="layla-skip-intro-btn" onClick={finishIntro}>
        Bỏ qua hiệu ứng
      </button>
    )}

    {fullMap && <div className={`layla-fullmap-overlay${!mapOverlayVisible ? ' is-hidden' : ''}`} role="dialog" aria-modal={mapOverlayVisible} aria-label="Bản đồ lớn">
      <div className="layla-fullmap-bar">
        <div className="day-filter-pills" role="group" aria-label="Ngày trên bản đồ">
          {plan.days.length > 1 && <button type="button" aria-pressed={activeMapDay === null}
            onClick={() => { setIntroActive(false); setPlayIntro(false); setRevealedCount(Infinity); setDayFilter(null) }}>Tất cả</button>}
          {plan.days.map(d => <button key={d.day} type="button" aria-pressed={activeMapDay === d.day}
            onClick={() => { setIntroActive(false); setPlayIntro(false); setRevealedCount(Infinity); setDayFilter(d.day) }}>Ngày {d.day}</button>)}
        </div>
        <button type="button" className="layla-close-map-btn" onClick={finishIntro}>
          <X size={16} /> Đóng bản đồ
        </button>
      </div>
      <div className="layla-fullmap-canvas">
        <TripMap
          compact
          plan={plan}
          selectedDay={activeMapDay}
          focusedLabel={focusedLabel}
          animate={playIntro}
          onStopReached={playIntro ? handleStopReached : undefined}
          onAnimationComplete={finishIntro}
        />
      </div>
    </div>}
  </section>
}
