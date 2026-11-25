import { useState } from 'react'
import type { Draft, Mode, Transport, TripEnd, VibeMode } from '../types'
import { formatEndHour, km, maxRoadKm, weightKeys, weightLabels } from '../state'
import { useTripDistance } from '../useTripDistance'

type Props = { value: Draft; onSave: (value: Draft) => void; disabled: boolean }
export function Preferences({ value, onSave, disabled }: Props) {
  const [draft, setDraft] = useState(value)
  const [error, setError] = useState('')
  const range = useTripDistance(draft)
  const pricedTransport = draft.travelMode !== 'WALK' && draft.transport && draft.transport.method !== 'self' ? draft.transport : null
  const set = <K extends keyof Draft>(key: K, val: Draft[K]) => setDraft(prev => ({ ...prev, [key]: val }))
  const routeText = (key: 'origin' | 'region', text: string) =>
    setDraft(prev => ({ ...prev, [key]: text, maxOneWayKm: null }))
  const number = (key: 'days' | 'budgetVnd' | 'travelers', label: string, min: number, max: number) => <label>{label}<input type="number" min={min} max={max} required value={draft[key] ?? ''} onChange={e => set(key, e.target.value === '' ? null : Number(e.target.value))} /></label>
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
    onSave(draft)
  }
  return <form onSubmit={e => { e.preventDefault(); submit() }}>
    <div className="form-grid">
      <label>Điểm xuất phát<input required maxLength={200} value={draft.origin ?? ''} onChange={e => routeText('origin', e.target.value)} placeholder="TP.HCM" /></label>
      <label>Điểm đến<input required maxLength={200} value={draft.region ?? ''} onChange={e => routeText('region', e.target.value)} placeholder="Đà Lạt" /></label>
      <label>Ngày và giờ khởi hành<input required type="datetime-local" value={draft.startAt?.slice(0, 16) ?? ''} onChange={e => set('startAt', e.target.value ? `${e.target.value}:00+07:00` : null)} /></label>
      <label>Kết thúc chuyến đi<select value={draft.tripEnd} onChange={e => set('tripEnd', e.target.value as TripEnd)}>
        <option value="destination">Ở lại điểm đến</option><option value="origin">Quay về điểm xuất phát mỗi ngày</option>
      </select></label>
      <label>Phương tiện<select required value={draft.travelMode ?? ''} onChange={e => {
        const mode = e.target.value as Mode
        setDraft(prev => ({ ...prev, travelMode: mode, maxOneWayKm: null, transport: null }))
      }}><option value="" disabled>Chọn phương tiện</option><option value="DRIVE">Ô tô</option><option value="TWO_WHEELER">Xe máy</option><option value="WALK">Đi bộ</option></select></label>
      {draft.travelMode && draft.travelMode !== 'WALK' && <label>Cách đi xe<select required value={draft.transport?.method ?? ''}
        onChange={e => set('transport', { method: e.target.value as Transport['method'] })}>
        <option value="" disabled>Chọn cách đi</option><option value="self">Xe tự túc</option><option value="booked">Đặt xe</option><option value="rental">Thuê xe tự lái</option>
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
      <div className="wide road-limit">
        <label>Giới hạn đường một chiều (km)<input type="number" required min={Math.max(0.1, range.minimum ?? 0)} max={maxRoadKm} step="any"
          disabled={range.minimum === null} value={draft.maxOneWayKm ?? ''} onChange={e => set('maxOneWayKm', e.target.value === '' ? null : e.target.valueAsNumber)} /></label>
        <p className="muted" aria-live="polite">{range.pending ? 'Đang đo tuyến đường đến đích…' : range.error || (range.minimum === null
          ? 'Chọn điểm xuất phát, điểm đến và phương tiện để đo tuyến.'
          : `Tuyến trực tiếp ${km(range.minimum)} km · khoảng ${Math.ceil(range.distance!.durationSeconds / 60)} phút${range.distance?.source === 'fixture' ? ' · MOCK' : ''}.`)}</p>
        {range.error && <button type="button" className="text-button" onClick={range.retry}>Thử đo lại</button>}
        {!!range.suggestions.length && <div className="suggestions">{range.suggestions.map(value =>
          <button type="button" aria-pressed={draft.maxOneWayKm === value} key={value} onClick={() => { set('maxOneWayKm', value); setError('') }}>{value} km</button>)}</div>}
      </div>
      {number('budgetVnd', 'Ngân sách cả nhóm (VND)', 1, 1000000000)}
      <label>Giờ kết thúc mỗi ngày<select value={draft.dayEndHour} onChange={e => set('dayEndHour', Number(e.target.value))}>{Array.from({ length: 15 }, (_, i) => i + 12).map(h => <option key={h} value={h}>{formatEndHour(h)}</option>)}</select></label>
      <label>Mức độ bám theo video<select value={draft.vibeMode} onChange={e => set('vibeMode', e.target.value as VibeMode)}>
        <option value="balanced">Cân bằng · Video + gợi ý hợp giờ</option>
        <option value="strict">Theo sát video</option>
        <option value="flexible">Linh hoạt · Khám phá rộng</option>
      </select></label>
      <label className="check-label"><input type="checkbox" checked={draft.budgetHard} onChange={e => set('budgetHard', e.target.checked)} />
        {pricedTransport ? 'Giữ tiền xe và lượt ghé có giá trong ngân sách' : 'Chỉ xếp lượt ghé có giá trong ngân sách'}
      </label>
      <label className="wide">Mong muốn riêng<textarea maxLength={2000} rows={3} value={draft.wishes} onChange={e => set('wishes', e.target.value)} placeholder="Yên tĩnh, ưu tiên cà phê và biển…" /></label>
      <label>Điểm bắt buộc (mỗi dòng một tên hoặc ID)<textarea rows={3} value={draft.mustVisit.join('\n')} onChange={e => set('mustVisit', e.target.value.split('\n').filter(Boolean))} /></label>
      <label>Điểm muốn tránh (mỗi dòng một tên hoặc ID)<textarea rows={3} value={draft.avoid.join('\n')} onChange={e => set('avoid', e.target.value.split('\n').filter(Boolean))} /></label>
    </div>
    <fieldset className="weights"><legend>Mức ưu tiên từ 0 đến 10</legend>{weightKeys.map(key => <label key={key}>
      <span>{weightLabels[key]}<output>{(draft.weights[key] / 10).toLocaleString('vi-VN')}/10</output></span>
      <input aria-label={weightLabels[key]} type="range" min="0" max="10" step="0.1" value={draft.weights[key] / 10}
        onChange={e => set('weights', { ...draft.weights, [key]: Math.round(e.target.valueAsNumber * 10) })} />
    </label>)}</fieldset>
    <p className="muted">Điểm tổng dùng tỷ lệ giữa các mức ưu tiên. Chọn 0 để bỏ qua một tiêu chí.</p>
    <p className="muted">Múi giờ Việt Nam (UTC+7). Ngân sách chưa bao gồm các khoản không có báo giá.</p>
    {error && <p className="error-text" role="alert">{error}</p>}
    <button className="primary" disabled={disabled} type="submit">Lưu điều kiện</button>
  </form>
}
