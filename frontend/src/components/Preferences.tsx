import { useState } from 'react'
import type { Draft, Mode, PaceMode, SessionName, Transport, TripEnd, VibeMode } from '../types'
import { formatEndHour, intercityModeName, km, maxRoadKm, plansAtDestination, usesIntercityTransport, weightKeys, weightLabels } from '../state'
import { useTripDistance } from '../useTripDistance'
import { IntercityBooking } from './IntercityBooking'

const SESSION_LABELS: Record<SessionName, string> = { morning: 'Sáng', afternoon: 'Chiều', evening: 'Tối' }
const DIETARY_OPTIONS = [
  { id: 'no_pork', label: 'Không thịt heo / Halal' },
  { id: 'no_seafood', label: 'Dị ứng hải sản' },
  { id: 'vegetarian', label: 'Ăn chay' },
]

type Props = { value: Draft; onSave: (value: Draft) => void; disabled: boolean }
export function Preferences({ value, onSave, disabled }: Props) {
  const [draft, setDraft] = useState(value)
  const [error, setError] = useState('')
  const localPlan = plansAtDestination(draft.intercityMode)
  const bookedIntercity = usesIntercityTransport(draft.intercityMode)
  const range = useTripDistance(draft)
  const pricedTransport = draft.travelMode !== 'WALK' && draft.transport && draft.transport.method !== 'self' ? draft.transport : null
  const set = <K extends keyof Draft>(key: K, val: Draft[K]) => setDraft(prev => ({ ...prev, [key]: val }))
  const routeText = (key: 'origin' | 'region', text: string) =>
    setDraft(prev => ({ ...prev, [key]: text, maxOneWayKm: null }))
  const number = (key: 'days' | 'budgetVnd' | 'travelers', label: string, min: number, max: number) => <label>{label}<input type="number" min={min} max={max} value={draft[key] ?? ''} onChange={e => set(key, e.target.value === '' ? null : Number(e.target.value))} /></label>
  const transportNumber = (key: Exclude<keyof Transport, 'method'>, label: string, min: number, max: number, step = 1) =>
    draft.transport && <label>{label}<input type="number" min={min} max={max} step={step}
      value={draft.transport[key] ?? ''} onChange={e => {
        const amount = e.target.value === '' ? null : e.target.valueAsNumber
        setDraft(prev => ({ ...prev, transport: prev.transport ? {
          ...prev.transport, [key]: key === 'extraVnd' ? amount ?? 0 : amount,
        } : null }))
      }} /></label>
  function submit() {
    if (!Object.values(draft.weights).some(Boolean)) { setError('Chọn ít nhất một trọng số lớn hơn 0.'); return }
    if (range.minimum !== null && draft.maxOneWayKm !== null && draft.maxOneWayKm < range.minimum) {
      setError(`Giới hạn phải từ ${km(Math.ceil(range.minimum * 10) / 10)} km trở lên.`)
      return
    }
    const resolvedMaxKm = draft.maxOneWayKm ?? Math.min(maxRoadKm, Math.max(1500, range.minimum ? Math.ceil(range.minimum + 50) : 1500))
    onSave({
      ...draft,
      origin: draft.origin?.trim() || null,
      region: draft.region?.trim() || null,
      maxOneWayKm: resolvedMaxKm,
    })
  }
  return <form onSubmit={e => { e.preventDefault(); submit() }}>
    <div className="form-grid">
      <label>Điểm xuất phát<input maxLength={200} value={draft.origin ?? ''} onChange={e => routeText('origin', e.target.value)} placeholder="TP.HCM" /></label>
      <label>Điểm đến<input maxLength={200} value={draft.region ?? ''} onChange={e => routeText('region', e.target.value)} placeholder="Đà Lạt" /></label>
      <label className="wide">Phương tiện chặng đến (tùy chọn)
        <select value={draft.intercityMode ?? 'self_drive'} onChange={e => {
          const mode = e.target.value as NonNullable<Draft['intercityMode']>
          setDraft(prev => ({
            ...prev, intercityMode: mode, maxOneWayKm: null,
            startAt: plansAtDestination(prev.intercityMode) === plansAtDestination(mode) ? prev.startAt : null,
            tripEnd: plansAtDestination(mode) ? 'origin' : 'destination',
          }))
          setError('')
        }}>
          <option value="unspecified">Chưa chọn · Lập lịch tại điểm đến</option>
          {Object.entries(intercityModeName).map(([mode, label]) => <option key={mode} value={mode}>{label}</option>)}
        </select>
      </label>
      {bookedIntercity && <div className="wide"><IntercityBooking {...draft} /></div>}
      <label className={localPlan ? 'wide' : undefined}>{localPlan ? 'Ngày và giờ bắt đầu tham quan' : 'Ngày và giờ khởi hành'}
        <input type="datetime-local" value={draft.startAt?.slice(0, 16) ?? ''} onChange={e => set('startAt', e.target.value ? `${e.target.value}:00+07:00` : null)} />
        {bookedIntercity && <span className="muted">Chọn thời điểm sau khi đã tới nơi và sẵn sàng đi tham quan.</span>}
      </label>
      {!localPlan && <label>Kết thúc chuyến đi<select value={draft.tripEnd} onChange={e => set('tripEnd', e.target.value as TripEnd)}>
        <option value="destination">Ở lại điểm đến</option><option value="origin">Quay về điểm xuất phát mỗi ngày</option>
      </select></label>}
      <label>{localPlan ? 'Phương tiện tham quan tại điểm đến' : 'Phương tiện tự đi'}<select value={draft.travelMode ?? ''} onChange={e => {
        const mode = (e.target.value || null) as Mode | null
        setDraft(prev => ({ ...prev, travelMode: mode, maxOneWayKm: null, transport: null }))
      }}><option value="">Chưa chọn</option><option value="DRIVE">Ô tô</option><option value="TWO_WHEELER">Xe máy</option><option value="WALK">Đi bộ</option></select></label>
      {draft.travelMode && draft.travelMode !== 'WALK' && <label>Cách đi xe<select value={draft.transport?.method ?? ''}
        onChange={e => set('transport', e.target.value ? { method: e.target.value as Transport['method'] } : null)}>
        <option value="">Chưa chọn</option><option value="self">Xe tự túc</option><option value="booked">Đặt xe</option><option value="rental">Thuê xe tự lái</option>
      </select></label>}
      {pricedTransport && <fieldset className="wide transport-price">
        <legend>Chi phí đi xe · VND, cả nhóm</legend>
        <div className="form-grid">
          {pricedTransport.method === 'rental' ? <>
            {transportNumber('rentalVndPerDay', 'Giá thuê xe mỗi ngày', 1, 1000000000)}
            {transportNumber('fuelLitersPer100Km', 'Tiêu hao nhiên liệu (lít/100 km)', 0.1, 100, 0.1)}
            {transportNumber('fuelVndPerLiter', 'Giá nhiên liệu (VND/lít)', 1, 1000000)}
          </> : <>
            {transportNumber('fareVnd', 'Báo giá xe cho cả chuyến', 0, 1000000000)}
            {pricedTransport.fareVnd == null && transportNumber('fareVndPerKm', 'Đơn giá ước tính (VND/km) nếu chưa có báo giá', 1, 1000000)}
          </>}
          {transportNumber('extraVnd', 'Phí đường, đỗ xe hoặc phụ phí ngoài giá trên', 0, 1000000000)}
        </div>
      </fieldset>}
      {number('days', 'Số ngày', 1, 5)}{number('travelers', 'Số người', 1, 20)}
      {!localPlan && <div className="wide road-limit">
        <label>Giới hạn đường một chiều (km, tùy chọn)<input type="number" min={Math.max(0.1, range.minimum ?? 0)} max={maxRoadKm} step="any"
          placeholder="Tự động (1500 km)" value={draft.maxOneWayKm ?? ''} onChange={e => set('maxOneWayKm', e.target.value === '' ? null : e.target.valueAsNumber)} /></label>
        <p className="muted" aria-live="polite">{range.pending ? 'Đang đo tuyến đường đến đích…' : range.error || (range.minimum === null
          ? 'Chọn điểm xuất phát, điểm đến và phương tiện để đo tuyến.'
          : `Tuyến trực tiếp ${km(range.minimum)} km · khoảng ${Math.ceil(range.distance!.durationSeconds / 60)} phút${range.distance?.source === 'fixture' ? ' · MOCK' : ''}.`)}</p>
        {range.error && <button type="button" className="text-button" onClick={range.retry}>Thử đo lại</button>}
        {!!range.suggestions.length && <div className="suggestions">{range.suggestions.map(value =>
          <button type="button" aria-pressed={draft.maxOneWayKm === value} key={value} onClick={() => { set('maxOneWayKm', value); setError('') }}>{value} km</button>)}</div>}
      </div>}
      {number('budgetVnd', bookedIntercity ? 'Ngân sách tham quan cả nhóm (VND, chưa gồm vé chặng đến)' : 'Ngân sách cả nhóm (VND)', 1, 1000000000)}
      <label>Giờ kết thúc mỗi ngày<select value={draft.dayEndHour} onChange={e => set('dayEndHour', Number(e.target.value))}>{Array.from({ length: 15 }, (_, i) => i + 12).map(h => <option key={h} value={h}>{formatEndHour(h)}</option>)}</select></label>
      <label>Mức độ bám theo video<select value={draft.vibeMode} onChange={e => set('vibeMode', e.target.value as VibeMode)}>
        <option value="balanced">Cân bằng · Video + gợi ý hợp giờ</option>
        <option value="strict">Theo sát video</option>
        <option value="flexible">Linh hoạt · Khám phá rộng</option>
      </select></label>
      <label className="check-label"><input type="checkbox" checked={draft.budgetHard} onChange={e => set('budgetHard', e.target.checked)} />
        {pricedTransport ? 'Giữ tiền xe và lượt ghé có giá trong ngân sách' : 'Chỉ xếp lượt ghé có giá trong ngân sách'}
      </label>
      <label>Nhịp độ chuyến đi<select value={draft.pace ?? 'balanced'} onChange={e => set('pace', e.target.value as PaceMode)}>
        <option value="relaxed">Nhẹ nhàng (nghỉ ngơi nhiều)</option>
        <option value="balanced">Cân bằng (vừa phải)</option>
        <option value="packed">Chơi nhiều (khám phá dày)</option>
      </select></label>
      <div className="wide">
        <span style={{ display: 'block', fontSize: 13, fontWeight: 500, marginBottom: 6 }}>Số địa điểm ghé mỗi ngày (3–10, tùy chọn)</span>
        <div style={{ display: 'grid', gridTemplateColumns: `repeat(${Math.max(1, draft.days ?? 1)}, minmax(0, 1fr))`, gap: 8 }}>
          {Array.from({ length: Math.max(1, draft.days ?? 1) }, (_, idx) => {
            const val = draft.stopsPerDay?.[idx] ?? ''
            return <label key={idx} style={{ fontSize: 12 }}>Ngày {idx + 1}<input type="number" min={3} max={10} placeholder="Tự động" value={val} onChange={e => {
              const totalDays = Math.max(1, draft.days ?? 1)
              const raw = e.target.value === '' ? null : Math.max(3, Math.min(10, Number(e.target.value)))
              const next: (number | null)[] = Array.from({ length: totalDays }, (_, i) => (draft.stopsPerDay?.[i] ?? null))
              next[idx] = raw
              set('stopsPerDay', next.every(v => v === null) ? null : next)
            }} /></label>
          })}
        </div>
      </div>
      <div className="wide">
        <span style={{ display: 'block', fontSize: 13, fontWeight: 500, marginBottom: 6 }}>Thành phần đoàn (tùy chọn)</span>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: 8 }}>
          {(['adults', 'children', 'seniors'] as const).map(role => {
            const labels = { adults: 'Người lớn', children: 'Trẻ em', seniors: 'Người già' }
            const pc = draft.partyComposition ?? { adults: draft.travelers ?? 2, children: 0, seniors: 0 }
            return <label key={role} style={{ fontSize: 12 }}>{labels[role]}<input type="number" min={0} max={20} value={pc[role]} onChange={e => {
              const val = Math.max(0, Math.min(20, Number(e.target.value) || 0))
              const nextPc = { ...pc, [role]: val }
              const total = Math.max(1, Math.min(20, nextPc.adults + nextPc.children + nextPc.seniors))
              setDraft(prev => ({
                ...prev,
                partyComposition: nextPc,
                travelers: total,
                pace: nextPc.seniors > 0 ? 'relaxed' : (prev.pace ?? 'balanced'),
              }))
            }} /></label>
          })}
        </div>
      </div>
      <div className="wide" style={{ display: 'flex', flexWrap: 'wrap', gap: 14, alignItems: 'center' }}>
        <span style={{ fontSize: 13, fontWeight: 500 }}>Buổi chơi:</span>
        {(['morning', 'afternoon', 'evening'] as const).map(s => {
          const active = (draft.activeSessions ?? ['morning', 'afternoon', 'evening']).includes(s)
          return <label key={s} style={{ display: 'inline-flex', flexDirection: 'row', alignItems: 'center', gap: 6, fontSize: 13 }}>
            <input type="checkbox" style={{ width: 'auto' }} checked={active} onChange={e => {
              const cur = draft.activeSessions ?? ['morning', 'afternoon', 'evening']
              const next = e.target.checked ? [...new Set([...cur, s])] : cur.filter(x => x !== s)
              if (next.length > 0) set('activeSessions', next)
            }} />{SESSION_LABELS[s]}
          </label>
        })}
      </div>
      <div className="wide" style={{ display: 'flex', flexWrap: 'wrap', gap: 12, alignItems: 'center' }}>
        <span style={{ fontSize: 13, fontWeight: 500 }}>Kiêng kị:</span>
        {DIETARY_OPTIONS.map(opt => {
          const checked = (draft.dietaryConstraints ?? []).includes(opt.id)
          return <label key={opt.id} style={{ display: 'inline-flex', flexDirection: 'row', alignItems: 'center', gap: 6, fontSize: 13 }}>
            <input type="checkbox" style={{ width: 'auto' }} checked={checked} onChange={e => {
              const cur = draft.dietaryConstraints ?? []
              set('dietaryConstraints', e.target.checked ? [...new Set([...cur, opt.id])] : cur.filter(x => x !== opt.id))
            }} />{opt.label}
          </label>
        })}
        <input
          type="text"
          maxLength={20}
          placeholder="Khác (tối đa 20 ký tự)"
          aria-label="Kiêng kị khác"
          style={{ width: 175, minHeight: 34, padding: '6px 10px', fontSize: 13 }}
          value={(draft.dietaryConstraints ?? []).find(x => !['no_pork', 'halal', 'no_seafood', 'vegetarian'].includes(x)) ?? ''}
          onChange={e => {
            const custom = e.target.value.slice(0, 20)
            const presets = (draft.dietaryConstraints ?? []).filter(x => ['no_pork', 'halal', 'no_seafood', 'vegetarian'].includes(x))
            set('dietaryConstraints', custom.trim() ? [...presets, custom] : presets)
          }}
        />
      </div>
      <label className="wide">Mong muốn riêng<textarea maxLength={2000} rows={2} value={draft.wishes} onChange={e => set('wishes', e.target.value)} placeholder="Đặc sản địa phương, văn hóa, cà phê..." /></label>
      <label>Điểm bắt buộc (mỗi dòng một tên hoặc ID)<textarea rows={3} value={draft.mustVisit.join('\n')} onChange={e => {
        const nextList = e.target.value.split('\n').filter(Boolean)
        const currentTimings = draft.mustVisitTimings ?? {}
        const prunedTimings = Object.fromEntries(Object.entries(currentTimings).filter(([k]) => nextList.includes(k)))
        setDraft(prev => ({ ...prev, mustVisit: nextList, mustVisitTimings: prunedTimings }))
      }} /></label>
      <label>Điểm muốn tránh (mỗi dòng một tên hoặc ID)<textarea rows={3} value={draft.avoid.join('\n')} onChange={e => set('avoid', e.target.value.split('\n').filter(Boolean))} /></label>
      {draft.mustVisit.length > 0 && <div className="wide" style={{ display: 'grid', gap: 8, padding: '10px 12px', borderRadius: 10, border: '1px solid #e2e8f0', background: '#f8fafc' }}>
        <span style={{ fontSize: 13, fontWeight: 600 }}>Mốc thời gian cho điểm bắt buộc (tùy chọn)</span>
        {draft.mustVisit.map(item => {
          const t = draft.mustVisitTimings?.[item] ?? { mode: 'any' as const, exactTime: null, day: null }
          const updateTiming = (patch: Partial<typeof t>) => {
            const next = { ...t, ...patch }
            if (next.mode !== 'exact') next.exactTime = null
            else if (!next.exactTime) next.exactTime = '16:00'
            set('mustVisitTimings', { ...(draft.mustVisitTimings ?? {}), [item]: next })
          }
          return <div key={item} style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 8 }}>
            <span style={{ fontSize: 13, fontWeight: 500, minWidth: 130, flex: '1 1 140px' }}>{item}</span>
            <select
              aria-label={`Khung giờ cho ${item}`}
              value={t.mode}
              onChange={e => updateTiming({ mode: e.target.value as typeof t.mode })}
              style={{ minHeight: 34, fontSize: 13, padding: '4px 8px' }}
            >
              <option value="any">Tự động (linh hoạt)</option>
              <option value="morning">Buổi sáng (07–11h)</option>
              <option value="lunch">Buổi trưa (11–14h)</option>
              <option value="afternoon">Buổi chiều (14–17h30)</option>
              <option value="evening">Buổi tối (17h30+)</option>
              <option value="exact">Giờ cụ thể</option>
            </select>
            {t.mode === 'exact' && <input
              type="time"
              aria-label={`Giờ cụ thể cho ${item}`}
              value={t.exactTime ?? '16:00'}
              onChange={e => updateTiming({ exactTime: e.target.value || '16:00' })}
              style={{ minHeight: 34, fontSize: 13, padding: '4px 8px', width: 112 }}
            />}
            {(draft.days ?? 1) > 1 && <select
              aria-label={`Ngày cho ${item}`}
              value={t.day ?? ''}
              onChange={e => updateTiming({ day: e.target.value ? Number(e.target.value) : null })}
              style={{ minHeight: 34, fontSize: 13, padding: '4px 8px' }}
            >
              <option value="">Ngày bất kỳ</option>
              {Array.from({ length: draft.days ?? 1 }, (_, i) => (
                <option key={i + 1} value={i + 1}>Ngày {i + 1}</option>
              ))}
            </select>}
          </div>
        })}
      </div>}
    </div>
    <fieldset className="weights"><legend>Mức ưu tiên từ 0 đến 10</legend>{weightKeys.map(key => <label key={key}>
      <span>{weightLabels[key]}<output>{(draft.weights[key] / 10).toLocaleString('vi-VN')}/10</output></span>
      <input aria-label={weightLabels[key]} type="range" min="0" max="10" step="0.1" value={draft.weights[key] / 10}
        onChange={e => set('weights', { ...draft.weights, [key]: Math.round(e.target.valueAsNumber * 10) })} />
    </label>)}</fieldset>
    {error && <p className="error-text" role="alert">{error}</p>}
    <button className="primary" disabled={disabled} type="submit">Lưu điều kiện</button>
  </form>
}
