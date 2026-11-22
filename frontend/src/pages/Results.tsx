import { useState } from 'react'
import { ExternalLink, LockKeyhole, LockKeyholeOpen, Trash2, MapPin, RefreshCw, ChevronDown, Info } from 'lucide-react'
import type { Place, Plan, ReplanAction } from '../types'
import { api } from '../api/client'
import { clock, date, modeName, money } from '../state'

function Photo({ place }: { place: Place }) {
  const [url, setUrl] = useState<string | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  if (!place.photos.length || place.dataStatus === 'fixture') return null
  const photo = place.photos[0]
  return <div className="place-photo">{url ? <figure><img src={url} alt={place.name} referrerPolicy="no-referrer" /><figcaption>{photo.attributions.join(', ')} · Google Maps</figcaption></figure> : <button className="text-button" disabled={loading} onClick={async () => { setLoading(true); try { const result = await api.photo(photo.ref); if (!result.url) throw new Error(); setUrl(result.url) } catch { setError('Chưa tải được ảnh từ nguồn.'); } finally { setLoading(false) } }}>{loading ? 'Đang tải ảnh…' : 'Xem ảnh từ Google Maps'}</button>}{error && <p role="status">{error}</p>}</div>
}

export function Results({ plan, onAction, disabled, historical = false }: { plan: Plan; onAction: (action: ReplanAction) => void; disabled: boolean; historical?: boolean }) {
  const [tab, setTab] = useState<'timeline' | 'map' | 'evidence'>('timeline')
  const allStops = plan.days.flatMap(d => d.stops)
  const [selected, setSelected] = useState(allStops[0]?.place.canonicalId)
  const selectedPlace = allStops.find(s => s.place.canonicalId === selected)?.place ?? allStops[0]?.place
  const mock = plan.dataStatus === 'fixture'
  const costs = plan.totals.costVndRange
  return <section className="result" aria-label={`Lịch trình phiên bản ${plan.itineraryVersion}`}>
    <div className="result-title"><div><h2>{plan.preferences.region} · {plan.days.length} ngày</h2><p>{date(plan.preferences.startAt)} · {plan.preferences.travelers} người · {modeName[plan.preferences.travelMode]}</p></div><span className={`status ${mock ? 'neutral' : 'positive'}`}>{mock ? 'MOCK' : plan.dataStatus === 'partial' ? 'PARTIAL' : 'LIVE'} · V{plan.itineraryVersion}</span></div>
    <p className="result-notice"><Info size={16} />{mock ? 'Lịch trình minh họa. Mọi địa điểm, giờ, tuyến và DNA đều giả lập.' : plan.feasibility === 'PROVISIONAL' ? 'Có giờ mở cửa tham khảo. Cần xác nhận lại gần ngày đi.' : 'Đã kiểm tra tuyến đường và khung giờ cho từng lượt ghé.'}</p>
    <div className="trip-stats"><div><span>Di chuyển, gồm lượt về</span><strong>{plan.totals.travelMinutes}<small> phút</small></strong></div><div><span>Tổng quãng đường</span><strong>{plan.totals.distanceKm}<small> km</small></strong></div><div><span>Chi phí các điểm có giá</span><strong className="cost-number">{costs ? `${money(costs[0])} – ${money(costs[1])}` : 'Chưa có giá'}</strong></div></div>
    <p className="muted cost-note">{plan.totals.unknownPriceCount} điểm chưa có giá. Chưa gồm xăng xe, lưu trú và các khoản chưa biết; chưa thể xác nhận tổng ngân sách.</p>
    <div className="tabs" role="tablist" aria-label="Nội dung lịch trình">{([['timeline', 'Lịch trình'], ['map', 'Bản đồ'], ['evidence', 'Nguồn & kiểm tra']] as const).map(([key, label]) => <button key={key} role="tab" id={`tab-${plan.itineraryVersion}-${key}`} aria-controls={`panel-${plan.itineraryVersion}`} aria-selected={tab === key} onClick={() => setTab(key)}>{label}</button>)}</div>
    <div id={`panel-${plan.itineraryVersion}`} role="tabpanel" aria-labelledby={`tab-${plan.itineraryVersion}-${tab}`}>
    {tab === 'timeline' && <div className="timeline">{plan.days.map(day => <div key={day.day} className="day"><h3>Ngày {day.day} <span>{date(day.date + 'T00:00:00+07:00')}</span></h3>{day.stops.map((stop, index) => <article className="stop" key={stop.place.canonicalId}>
      <div className="stop-time"><strong>{clock(stop.arriveAt)}</strong><span>{clock(stop.departAt)}</span></div>
      <div className="stop-spine"><span>{index + 1}</span></div>
      <div className="stop-body"><div className="stop-title"><h4>{stop.place.name}</h4>{stop.locked && <LockKeyhole size={15} aria-label="Điểm bắt buộc" />}</div><p>{Math.ceil((stop.leg.durationSeconds ?? 0) / 60)} phút di chuyển · {stop.visitDurationMinutes} phút trải nghiệm</p><p className="place-reason">{stop.place.reasons[0]}</p><div className="stop-meta"><span>{stop.place.price.minVnd === null ? 'Chưa có giá' : `${money(stop.place.price.minVnd)} – ${money(stop.place.price.maxVnd!)} / người`}</span><span>{mock ? 'Giờ giả lập' : stop.openForFullVisit ? 'Đủ khung giờ ghé' : 'Giờ chưa xác minh'}</span></div>
      {stop.place.rating !== null && <p className="muted">Đánh giá Google: {stop.place.rating}/5 · {stop.place.ratingCount ?? 'chưa rõ'} lượt</p>}
      <div className="stop-actions">{!historical && <><button disabled={disabled} className="text-button" onClick={() => onAction({ action: stop.locked ? 'unlock' : 'lock', placeId: stop.place.canonicalId })}>{stop.locked ? <LockKeyholeOpen size={14} /> : <LockKeyhole size={14} />}{stop.locked ? 'Bỏ bắt buộc' : 'Bắt buộc ghé'}</button><button disabled={disabled || stop.locked} className="text-button" onClick={() => onAction({ action: 'remove', placeId: stop.place.canonicalId })}><Trash2 size={14} />Bỏ điểm này</button></>}{stop.place.mapsUrl && <a href={stop.place.mapsUrl} target="_blank" rel="noreferrer">Google Maps <ExternalLink size={13} /></a>}</div><Photo place={stop.place} /></div>
    </article>)}{day.returnLeg && <p className="return-leg"><MapPin size={15} />{clock(day.returnLeg.departureTime)} · về {plan.preferences.origin}, khoảng {Math.ceil((day.returnLeg.durationSeconds ?? 0) / 60)} phút</p>}</div>)}</div>}
    {tab === 'map' && <div className="map-panel">{mock ? <div className="schematic"><h3>Sơ đồ thứ tự ghé</h3><p>Minh họa thứ tự, không biểu diễn tuyến đường thực.</p><ol><li>{plan.preferences.origin}</li>{allStops.map(s => <li key={s.place.canonicalId}>{s.place.name}</li>)}<li>Về {plan.preferences.origin}</li></ol><span className="muted">Bản đồ Google sẽ xuất hiện khi dùng dữ liệu live.</span></div> : <><label>Địa điểm trên bản đồ<select value={selected} onChange={e => setSelected(e.target.value)}>{allStops.map(s => <option key={s.place.canonicalId} value={s.place.canonicalId}>{s.place.name}</option>)}</select></label>{selectedPlace && <iframe title={`Bản đồ ${selectedPlace.name}`} loading="lazy" referrerPolicy="no-referrer-when-downgrade" src={`https://maps.google.com/maps?q=${selectedPlace.location.lat},${selectedPlace.location.lng}&z=13&output=embed`} /> }<p className="muted">Bản đồ vị trí; thời gian và quãng đường từng chặng lấy từ Google Routes.</p></>}</div>}
    {tab === 'evidence' && <div className="evidence"><h3>Nguồn dữ liệu</h3>{plan.sources.map((s, index) => <p key={`${s.provider}-${index}`}><strong>{s.attribution || s.provider}</strong> · {s.status.toUpperCase()}<br/><span className="muted">{date(s.fetchedAt)} {clock(s.fetchedAt)}</span></p>)}<h3>Vì sao xếp lịch như vậy?</h3>{plan.explanations.map((reason, i) => <p key={i}>{reason}</p>)}<h3>Điều cần lưu ý</h3><ul>{plan.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul><h3>Experience DNA</h3><p>{[...plan.dna.scenes, ...plan.dna.mood].join(' · ')}</p>{plan.dna.unknowns.map((u, i) => <p className="muted" key={i}>{u}</p>)}{plan.changes.length > 0 && <><h3>Thay đổi so với phiên bản trước</h3><ul>{plan.changes.map((c, i) => <li key={i}>{c.name && <strong>{c.name}: </strong>}{c.from && c.to && `${clock(c.from)} → ${clock(c.to)}. `}{c.reason}</li>)}</ul></>}</div>}
    </div>
    <div className="result-footer"><span>{historical ? 'Đang xem phiên bản trước' : `Đã tạo lúc ${clock(plan.generatedAt)}`}</span>{!historical && <button className="text-button" disabled={disabled} onClick={() => onAction({ action: 'refresh' })}><RefreshCw size={15} />Tính lại lịch</button>}<ChevronDown size={14} aria-hidden="true" /></div>
  </section>
}
