import { useState } from 'react'
import { Compass, FileVideo, X } from 'lucide-react'
import type { Draft, IntercityTransport, Mode, MustVisitTiming, PaceMode, Transport, TripEnd } from '../types'
import { formatEndHour } from '../state'

const DIETARY_LABELS: Record<string, string> = {
  no_seafood: 'Không hải sản',
  no_pork: 'Không thịt heo',
  halal: 'Halal',
  vegetarian: 'Ăn chay',
  skip_breakfast: 'Bỏ ăn sáng',
  skip_lunch: 'Bỏ ăn trưa',
  skip_dinner: 'Bỏ ăn tối',
  skip_all_meals: 'Không xếp quán ăn',
}

const TIMING_SHORT: Record<MustVisitTiming['mode'], string> = {
  any: 'Linh hoạt',
  morning: 'Sáng',
  lunch: 'Trưa',
  afternoon: 'Chiều',
  evening: 'Tối',
  exact: 'Giờ',
}

function formatMustTiming(t?: MustVisitTiming): string {
  if (!t) return ''
  const parts: string[] = []
  if (t.mode === 'exact' && t.exactTime) parts.push(t.exactTime)
  else if (t.mode !== 'any') parts.push(TIMING_SHORT[t.mode])
  if (t.day) parts.push(`N${t.day}`)
  return parts.length ? ` · ${parts.join(' ')}` : ''
}

type Props = {
  draft: Draft
  onChange: (updater: (prev: Draft) => Draft) => void
  canSubmit: boolean
  busy: boolean
  isReplan: boolean
  videoLabel?: string | null
  onSubmit: () => void
}

function normalizePlace(value: string | null | undefined): string {
  return (value ?? '').trim().toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/đ/g, 'd')
}

export function TripConfirmSlip({ draft, onChange, canSubmit, busy, isReplan, videoLabel, onSubmit }: Props) {
  const [avoidInput, setAvoidInput] = useState('')
  const [mustInput, setMustInput] = useState('')
  const normOrigin = normalizePlace(draft.origin)
  const normRegion = normalizePlace(draft.region)
  const isIntercity = Boolean(normOrigin && normRegion && normOrigin !== normRegion)

  function commitTags(
    raw: string,
    existing: string[],
    maxLen: number,
    apply: (nextList: string[]) => void,
  ) {
    const tokens = raw.split(/[,;\n]/).map(s => s.trim()).filter(Boolean)
    if (!tokens.length) return
    const next = [...existing]
    for (const tok of tokens) {
      if (next.length >= maxLen) break
      if (!next.some(item => item.toLowerCase() === tok.toLowerCase())) {
        next.push(tok)
      }
    }
    if (next.length !== existing.length) apply(next)
  }

  return (
    <section className="trip-confirm-slip" aria-label="Phiếu thông tin chuyến đi">
      <div className="trip-slip-head">
        <strong>Phiếu thông tin chuyến đi</strong>
        <span className="trip-slip-badge">{isReplan ? 'Đã cập nhật' : 'Sẵn sàng'}</span>
      </div>

      <div className="trip-slip-grid">
        <label className="trip-slip-field">
          <span>Xuất phát</span>
          <input
            type="text"
            maxLength={200}
            disabled={busy}
            value={draft.origin ?? ''}
            placeholder="TP.HCM"
            onChange={e => onChange(prev => ({ ...prev, origin: e.target.value || null, maxOneWayKm: null }))}
          />
        </label>

        <label className="trip-slip-field">
          <span>Điểm đến</span>
          <input
            type="text"
            maxLength={200}
            disabled={busy}
            value={draft.region ?? ''}
            placeholder="Đà Lạt"
            onChange={e => onChange(prev => ({ ...prev, region: e.target.value || null, maxOneWayKm: null }))}
          />
        </label>

        <label className="trip-slip-field trip-slip-wide">
          <span>Khởi hành</span>
          <input
            type="datetime-local"
            disabled={busy}
            value={draft.startAt?.slice(0, 16) ?? ''}
            onChange={e => onChange(prev => ({ ...prev, startAt: e.target.value ? `${e.target.value}:00+07:00` : null }))}
          />
        </label>

        <label className="trip-slip-field">
          <span>Giới hạn giờ chơi trong ngày</span>
          <select
            disabled={busy}
            value={draft.dayEndHour}
            onChange={e => onChange(prev => ({ ...prev, dayEndHour: Number(e.target.value) }))}
          >
            {Array.from({ length: 15 }, (_, i) => i + 12).map(h => (
              <option key={h} value={h}>{formatEndHour(h)}</option>
            ))}
          </select>
        </label>

        <label className="trip-slip-field">
          <span>Kết thúc ngày</span>
          <select
            disabled={busy}
            value={draft.tripEnd}
            onChange={e => onChange(prev => ({ ...prev, tripEnd: e.target.value as TripEnd }))}
          >
            <option value="destination">Ở lại điểm đến</option>
            <option value="origin">Về điểm xuất phát</option>
          </select>
        </label>

        <label className="trip-slip-field">
          <span>Số ngày</span>
          <input
            type="number"
            min={1}
            max={7}
            disabled={busy}
            value={draft.days ?? ''}
            onChange={e => {
              const raw = e.target.value === '' ? null : Math.max(1, Math.min(7, Math.round(Number(e.target.value))))
              onChange(prev => ({ ...prev, days: Number.isFinite(raw) ? raw : null }))
            }}
          />
        </label>

        <label className="trip-slip-field">
          <span>Số người</span>
          <input
            type="number"
            min={1}
            max={20}
            disabled={busy}
            value={draft.travelers ?? ''}
            onChange={e => {
              const raw = e.target.value === '' ? null : Math.max(1, Math.min(20, Math.round(Number(e.target.value))))
              onChange(prev => ({ ...prev, travelers: Number.isFinite(raw) ? raw : null }))
            }}
          />
        </label>

        {isIntercity && <label className="trip-slip-field">
          <span>Phương tiện đường dài</span>
          <select
            disabled={busy}
            value={draft.intercityTransport ?? ''}
            onChange={e => onChange(prev => ({
              ...prev,
              intercityTransport: (e.target.value || null) as IntercityTransport | null,
            }))}
          >
            <option value="">Tự động / bỏ qua</option>
            <option value="flight">Máy bay</option>
            <option value="train">Tàu hỏa</option>
            <option value="bus">Xe khách</option>
            <option value="ferry">Tàu cao tốc / phà</option>
            <option value="self_drive">Tự lái / đi phượt</option>
            <option value="skip">Bỏ qua</option>
          </select>
        </label>}

        <label className="trip-slip-field">
          <span>{isIntercity ? 'Phương tiện tại nơi' : 'Phương tiện'}</span>
          <select
            disabled={busy}
            value={draft.travelMode ?? 'DRIVE'}
            onChange={e => {
              const mode = e.target.value as Mode
              onChange(prev => ({
                ...prev,
                travelMode: mode,
                maxOneWayKm: null,
                transport: mode === 'WALK' ? null : (prev.transport ?? { method: 'self' }),
              }))
            }}
          >
            <option value="DRIVE">Ô tô</option>
            <option value="TWO_WHEELER">Xe máy</option>
            <option value="WALK">Đi bộ</option>
          </select>
        </label>

        {draft.travelMode !== 'WALK' && <label className="trip-slip-field">
          <span>Hình thức đi xe</span>
          <select
            disabled={busy}
            value={draft.transport?.method ?? 'self'}
            onChange={e => onChange(prev => ({
              ...prev,
              transport: { ...(prev.transport ?? {}), method: e.target.value as Transport['method'] },
            }))}
          >
            <option value="self">Tự túc (xe riêng)</option>
            <option value="rental">Thuê xe tự lái</option>
            <option value="booked">Đặt xe / taxi</option>
          </select>
        </label>}

        <label className="trip-slip-field">
          <span>Nhịp độ</span>
          <select
            disabled={busy}
            value={draft.pace ?? 'balanced'}
            onChange={e => onChange(prev => ({ ...prev, pace: e.target.value as PaceMode }))}
          >
            <option value="relaxed">Nhẹ nhàng</option>
            <option value="balanced">Cân bằng</option>
            <option value="packed">Chơi nhiều</option>
          </select>
        </label>

        <label className="trip-slip-field trip-slip-wide">
          <span>Ngân sách (VND)</span>
          <input
            type="number"
            min={1}
            step={100000}
            disabled={busy}
            value={draft.budgetVnd ?? ''}
            onChange={e => {
              const raw = e.target.value === '' ? null : Math.max(1, Math.round(Number(e.target.value)))
              onChange(prev => ({ ...prev, budgetVnd: Number.isFinite(raw) ? raw : null }))
            }}
          />
        </label>
      </div>

      <label className="trip-slip-field trip-slip-wishes">
        <span>Mong muốn</span>
        <input
          type="text"
          maxLength={2000}
          disabled={busy}
          value={draft.wishes}
          placeholder="Thêm mong muốn (vd: biển, cà phê...)"
          onChange={e => onChange(prev => ({ ...prev, wishes: e.target.value }))}
        />
      </label>

      <div className="trip-slip-tag-field">
        <span>Tránh</span>
        <div className="trip-slip-tag-box">
          {draft.avoid.map(item => (
            <span key={`avoid-${item}`} className="trip-slip-chip avoid">
              {item}
              <button
                type="button"
                disabled={busy}
                aria-label={`Bỏ tránh ${item}`}
                onClick={() => onChange(prev => ({
                  ...prev,
                  avoid: prev.avoid.filter(x => x !== item),
                }))}
              >
                <X size={11} />
              </button>
            </span>
          ))}
          <input
            type="text"
            className="trip-slip-tag-input"
            disabled={busy || draft.avoid.length >= 20}
            value={avoidInput}
            placeholder={draft.avoid.length >= 20 ? 'Đã tối đa 20 mục' : '+ Thêm mục tránh'}
            onChange={e => {
              const val = e.target.value
              if (val.includes(',') || val.includes(';')) {
                commitTags(val, draft.avoid, 20, next => onChange(prev => ({ ...prev, avoid: next })))
                setAvoidInput('')
              } else {
                setAvoidInput(val)
              }
            }}
            onKeyDown={e => {
              if (e.key === 'Enter' && !e.nativeEvent.isComposing) {
                e.preventDefault()
                commitTags(avoidInput, draft.avoid, 20, next => onChange(prev => ({ ...prev, avoid: next })))
                setAvoidInput('')
              } else if (e.key === 'Backspace' && !avoidInput && draft.avoid.length > 0) {
                onChange(prev => ({ ...prev, avoid: prev.avoid.slice(0, -1) }))
              }
            }}
            onBlur={() => {
              if (avoidInput.trim()) {
                commitTags(avoidInput, draft.avoid, 20, next => onChange(prev => ({ ...prev, avoid: next })))
                setAvoidInput('')
              }
            }}
          />
        </div>
      </div>

      <div className="trip-slip-tag-field">
        <span>Bắt buộc</span>
        <div className="trip-slip-tag-box">
          {draft.mustVisit.map(item => (
            <span key={`must-${item}`} className="trip-slip-chip must">
              {item}{formatMustTiming(draft.mustVisitTimings?.[item])}
              <button
                type="button"
                disabled={busy}
                aria-label={`Bỏ điểm bắt buộc ${item}`}
                onClick={() => onChange(prev => {
                  const nextTimings = { ...(prev.mustVisitTimings ?? {}) }
                  delete nextTimings[item]
                  return {
                    ...prev,
                    mustVisit: prev.mustVisit.filter(x => x !== item),
                    mustVisitTimings: nextTimings,
                  }
                })}
              >
                <X size={11} />
              </button>
            </span>
          ))}
          <input
            type="text"
            className="trip-slip-tag-input"
            disabled={busy || draft.mustVisit.length >= 8}
            value={mustInput}
            placeholder={draft.mustVisit.length >= 8 ? 'Đã tối đa 8 điểm' : '+ Thêm điểm bắt buộc'}
            onChange={e => {
              const val = e.target.value
              if (val.includes(',') || val.includes(';')) {
                commitTags(val, draft.mustVisit, 8, next => onChange(prev => ({ ...prev, mustVisit: next })))
                setMustInput('')
              } else {
                setMustInput(val)
              }
            }}
            onKeyDown={e => {
              if (e.key === 'Enter' && !e.nativeEvent.isComposing) {
                e.preventDefault()
                commitTags(mustInput, draft.mustVisit, 8, next => onChange(prev => ({ ...prev, mustVisit: next })))
                setMustInput('')
              } else if (e.key === 'Backspace' && !mustInput && draft.mustVisit.length > 0) {
                const last = draft.mustVisit[draft.mustVisit.length - 1]
                onChange(prev => {
                  const nextTimings = { ...(prev.mustVisitTimings ?? {}) }
                  delete nextTimings[last]
                  return { ...prev, mustVisit: prev.mustVisit.slice(0, -1), mustVisitTimings: nextTimings }
                })
              }
            }}
            onBlur={() => {
              if (mustInput.trim()) {
                commitTags(mustInput, draft.mustVisit, 8, next => onChange(prev => ({ ...prev, mustVisit: next })))
                setMustInput('')
              }
            }}
          />
        </div>
      </div>

      {(draft.dietaryConstraints?.length ?? 0) > 0 && (
        <div className="trip-slip-chips">
          {(draft.dietaryConstraints ?? []).map(tag => (
            <span key={`diet-${tag}`} className="trip-slip-chip diet">
              {DIETARY_LABELS[tag] ?? tag}
              <button
                type="button"
                disabled={busy}
                aria-label={`Bỏ nhãn ${DIETARY_LABELS[tag] ?? tag}`}
                onClick={() => onChange(prev => ({
                  ...prev,
                  dietaryConstraints: (prev.dietaryConstraints ?? []).filter(x => x !== tag),
                }))}
              >
                <X size={11} />
              </button>
            </span>
          ))}
        </div>
      )}

      {videoLabel && (
        <div className="trip-slip-video">
          <FileVideo size={13} />
          <span>Video cảm hứng: {videoLabel}</span>
        </div>
      )}

      <div className="trip-slip-footer">
        <p>
          Bấm thẳng vào từng mục để sửa nếu cần. Nếu thông tin đã đúng hết, hãy bấm{' '}
          <strong>{isReplan ? 'Tính lại lịch' : 'Tạo lịch'}</strong> bên dưới.
        </p>
        <button type="button" className="trip-slip-submit" disabled={!canSubmit || busy} onClick={onSubmit}>
          <Compass size={14} />
          {isReplan ? 'Tính lại lịch' : 'Tạo lịch'}
        </button>
      </div>
    </section>
  )
}
