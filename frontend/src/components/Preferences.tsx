import { useState } from 'react'
import type { Draft, Mode, Weights } from '../types'

type Props = { value: Draft; onSave: (value: Draft) => void; disabled: boolean }
export function Preferences({ value, onSave, disabled }: Props) {
  const [draft, setDraft] = useState(value)
  const [error, setError] = useState('')
  const set = <K extends keyof Draft>(key: K, val: Draft[K]) => setDraft(prev => ({ ...prev, [key]: val }))
  const number = (key: 'days' | 'maxOneWayKm' | 'budgetVnd' | 'travelers', label: string, min: number, max: number, step = 1) => <label>{label}<input type="number" min={min} max={max} step={step} required value={draft[key] ?? ''} onChange={e => set(key, e.target.value === '' ? null : Number(e.target.value))} /></label>
  return <form onSubmit={e => { e.preventDefault(); if (!Object.values(draft.weights).some(Boolean)) { setError('Chọn ít nhất một trọng số lớn hơn 0.'); return } onSave(draft) }}>
    <div className="form-grid">
      <label>Điểm xuất phát<input required maxLength={200} value={draft.origin ?? ''} onChange={e => set('origin', e.target.value)} placeholder="TP.HCM" /></label>
      <label>Khu vực muốn đến<input required maxLength={200} value={draft.region ?? ''} onChange={e => set('region', e.target.value)} placeholder="Vũng Tàu" /></label>
      <label>Ngày và giờ khởi hành<input required type="datetime-local" value={draft.startAt?.slice(0, 16) ?? ''} onChange={e => set('startAt', e.target.value ? `${e.target.value}:00+07:00` : null)} /></label>
      <label>Phương tiện<select required value={draft.travelMode ?? ''} onChange={e => set('travelMode', e.target.value as Mode)}><option value="" disabled>Chọn phương tiện</option><option value="DRIVE">Ô tô</option><option value="TWO_WHEELER">Xe máy</option><option value="WALK">Đi bộ</option></select></label>
      {number('days', 'Số ngày', 1, 5)}{number('travelers', 'Số người', 1, 20)}
      {number('maxOneWayKm', 'Giới hạn một chiều (km)', 1, 1500)}{number('budgetVnd', 'Ngân sách cả nhóm (VND)', 1, 1000000000, 1000)}
      <label>Giờ kết thúc mỗi ngày<select value={draft.dayEndHour} onChange={e => set('dayEndHour', Number(e.target.value))}>{Array.from({ length: 12 }, (_, i) => i + 12).map(h => <option key={h} value={h}>{h}:00</option>)}</select></label>
      <label className="check-label"><input type="checkbox" checked={draft.budgetHard} onChange={e => set('budgetHard', e.target.checked)} /> Chỉ xếp điểm có giá trong ngân sách</label>
      <label className="wide">Mong muốn riêng<textarea maxLength={2000} rows={3} value={draft.wishes} onChange={e => set('wishes', e.target.value)} placeholder="Yên tĩnh, ưu tiên cà phê và biển…" /></label>
      <label>Điểm bắt buộc (mỗi dòng một tên hoặc ID)<textarea rows={3} value={draft.mustVisit.join('\n')} onChange={e => set('mustVisit', e.target.value.split('\n').filter(Boolean))} /></label>
      <label>Điểm muốn tránh (mỗi dòng một tên hoặc ID)<textarea rows={3} value={draft.avoid.join('\n')} onChange={e => set('avoid', e.target.value.split('\n').filter(Boolean))} /></label>
    </div>
    <fieldset className="weights"><legend>Điều gì quan trọng với bạn?</legend>{([['vibe', 'Giống trải nghiệm video'], ['price', 'Chi phí'], ['reviews', 'Đánh giá'], ['proximity', 'Thuận đường']] as [keyof Weights, string][]).map(([key, label]) => <label key={key}><span>{label}<output>{draft.weights[key]}</output></span><input aria-label={label} type="range" min="0" max="100" value={draft.weights[key]} onChange={e => set('weights', { ...draft.weights, [key]: Number(e.target.value) })} /></label>)}</fieldset>
    <p className="muted">Múi giờ Việt Nam (UTC+7). Ngân sách chưa bao gồm các khoản không có báo giá.</p>
    {error && <p className="error-text" role="alert">{error}</p>}
    <button className="primary" disabled={disabled} type="submit">Lưu điều kiện</button>
  </form>
}
