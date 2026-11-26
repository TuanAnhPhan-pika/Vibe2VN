import { BedDouble, Coffee, Landmark, MapPin, ShoppingBag, Trees, Utensils, Wine } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { api } from '../api/client'
import type { Place } from '../types'

function categoryTile(category: string, name = '') {
  const joined = `${category} ${name}`.toLowerCase()
  if (/coffee|cafe|tea|bakery|cà phê/.test(joined)) return { tone: 'cafe', label: 'Cà phê', Icon: Coffee }
  if (/bar|pub|club|nightlife|lounge|cocktail/.test(joined)) return { tone: 'bar', label: 'Bar đêm', Icon: Wine }
  if (/market|mall|shopping|chợ|trung tâm thương mại|tttm/.test(joined)) return { tone: 'culture', label: 'Chợ & Mua sắm', Icon: ShoppingBag }
  if (/food|restaurant|dining|street|eatery|nhà hàng|quán ăn|hải sản/.test(joined)) return { tone: 'food', label: 'Ẩm thực', Icon: Utensils }
  if (/hotel|hostel|homestay|resort|lodging|stay/.test(joined)) return { tone: 'stay', label: 'Lưu trú', Icon: BedDouble }
  if (/nature|park|lake|waterfall|hill|mountain|beach|view|cồn|sông|vườn/.test(joined)) return { tone: 'nature', label: 'Cảnh đẹp', Icon: Trees }
  if (/temple|pagoda|museum|history|culture|landmark|church|chùa|bảo tàng/.test(joined)) return { tone: 'culture', label: 'Tham quan', Icon: Landmark }
  return { tone: 'default', label: 'Điểm đến', Icon: MapPin }
}

export function PlaceGallery({ place, mapsUrl, region, visitAt, compact = false }: {
  place: Place
  mapsUrl: string
  region: string
  visitAt: string
  compact?: boolean
}) {
  const [active, setActive] = useState(0)
  const [hovered, setHovered] = useState(false)
  const [failed, setFailed] = useState<string[]>([])
  const [refreshed, setRefreshed] = useState<Place['photos'] | null>(null)
  const [loading, setLoading] = useState(false)
  const [message, setMessage] = useState('')
  const dragStart = useRef<{ x: number; y: number } | null>(null)
  const swipeTime = useRef(0)
  const available = refreshed ?? place.photos
  const photos = available.filter(photo => photo.ref.startsWith('google-maps:') && photo.thumbnailUrl && photo.sourceUrl && !failed.includes(photo.ref)).slice(0, 3)

  useEffect(() => {
    if (!compact || !hovered || photos.length <= 1) return
    const timer = window.setInterval(() => {
      setActive(prev => (prev + 1) % photos.length)
    }, 750)
    return () => window.clearInterval(timer)
  }, [compact, hovered, photos.length])

  if (photos.length === 0) {
    const verifiedLink = available.find(photo => photo.ref.startsWith('google-maps:'))?.sourceUrl
    if (compact) {
      const tile = categoryTile(place.category, place.name)
      const Icon = tile.Icon
      return <a className={'stop-thumb-tile tone-' + tile.tone} href={verifiedLink || mapsUrl} target="_blank" rel="noreferrer"
        aria-label={`${place.name} · Mở trên Google Maps`}>
        <Icon size={22} strokeWidth={1.5} />
        <span>{tile.label}</span>
      </a>
    }
    async function retry() {
      setLoading(true)
      setMessage('')
      try {
        const result = await api.placePhotos(place.canonicalId, region, visitAt)
        if (result.length) {
          setRefreshed(result)
          setFailed([])
          setActive(0)
        } else {
          setMessage('Chưa tìm được ảnh Google Maps khớp địa điểm.')
        }
      } catch {
        setMessage('Chưa lấy được ảnh từ nguồn. Bạn có thể thử lại.')
      } finally {
        setLoading(false)
      }
    }
    return <div className="stop-photo-unavailable">
      <p role="status">{loading ? 'Đang tìm ảnh Google Maps…' : message || 'Chưa lấy được ảnh'}</p>
      <div>
        {place.canonicalId.startsWith('geoapify:') && <button className="photo-retry" type="button" disabled={loading} onClick={retry}>Tìm lại ảnh</button>}
        <a href={verifiedLink || mapsUrl} target="_blank" rel="noreferrer">Mở Google Maps</a>
      </div>
    </div>
  }

  const index = active % photos.length
  const current = photos[index]
  const image = (photo: Place['photos'][number], alt: string) => <img src={photo.thumbnailUrl!} alt={alt}
    loading="lazy" decoding="async" draggable={false} referrerPolicy="no-referrer" onError={() => setFailed(items => [...items, photo.ref])} />

  if (compact) {
    return <a
      className="stop-thumb-photo"
      href={current.sourceUrl!}
      target="_blank"
      rel="noreferrer"
      aria-label={`Xem ảnh ${place.name} trên Google Maps`}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
    >
      {photos.map((photo, idx) => (
        <img
          key={photo.ref}
          src={photo.thumbnailUrl!}
          alt={idx === index ? place.name : ''}
          className={idx === index ? 'stop-thumb-img active' : 'stop-thumb-img'}
          loading={idx === 0 || hovered ? 'eager' : 'lazy'}
          decoding="async"
          draggable={false}
          referrerPolicy="no-referrer"
          onError={() => setFailed(items => (items.includes(photo.ref) ? items : [...items, photo.ref]))}
        />
      ))}
      {photos.length > 1 && <span className="stop-thumb-count">{index + 1}/{photos.length}</span>}
    </a>
  }

  const previous = photos.length === 3 || index === 1 ? photos[(index + photos.length - 1) % photos.length] : null
  const next = photos.length === 3 || (photos.length === 2 && index === 0) ? photos[(index + 1) % photos.length] : null
  const move = (step: number) => setActive((index + step + photos.length) % photos.length)

  return <figure className="stop-gallery" aria-label={'Ảnh ' + place.name} data-count={photos.length}>
    <div className="stop-gallery-stage"
      onKeyDown={event => {
        if (photos.length < 2 || (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight')) return
        event.preventDefault()
        move(event.key === 'ArrowLeft' ? -1 : 1)
      }}
      onPointerDown={event => {
        if (event.isPrimary && event.button === 0) dragStart.current = { x: event.clientX, y: event.clientY }
      }}
      onPointerUp={event => {
        if (!dragStart.current || !event.isPrimary || photos.length < 2) return
        const deltaX = event.clientX - dragStart.current.x
        const deltaY = event.clientY - dragStart.current.y
        dragStart.current = null
        if (Math.abs(deltaX) > 30 && Math.abs(deltaX) > Math.abs(deltaY)) {
          swipeTime.current = Date.now()
          move(deltaX < 0 ? 1 : -1)
        }
      }}
      onPointerCancel={() => { dragStart.current = null }}
      onPointerLeave={() => { dragStart.current = null }}
      onClickCapture={event => {
        if (Date.now() - swipeTime.current < 400) { event.preventDefault(); event.stopPropagation() }
      }}>
      {previous && <button className="stop-gallery-side previous" type="button" aria-label="Ảnh trước" onClick={() => move(-1)}>{image(previous, '')}</button>}
      <a className="stop-gallery-current" href={current.sourceUrl!} target="_blank" rel="noreferrer" draggable={false}
        aria-label={`Xem ảnh ${index + 1} trên Google Maps`}>
        <span key={current.ref}>{image(current, `${place.name} · ảnh ${index + 1}`)}</span>
      </a>
      {next && <button className="stop-gallery-side next" type="button" aria-label="Ảnh tiếp theo" onClick={() => move(1)}>{image(next, '')}</button>}
    </div>
    <figcaption aria-live="polite">
      {photos.length > 1 && <span>{index + 1}/{photos.length} · </span>}
      {current.attributions.length > 0 && <span>{current.attributions.join(', ')} · </span>}
      <a href={current.sourceUrl!} target="_blank" rel="noreferrer">Google Maps</a>
    </figcaption>
  </figure>
}
