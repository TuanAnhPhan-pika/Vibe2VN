import { useEffect, useState } from 'react'
import { Check, LoaderCircle, X } from 'lucide-react'

type ProgressStage = {
  label: string
  atSeconds: number
}

export function PlanProgressCard({
  mode,
  hasVideo = false,
  region,
  onCancel,
}: {
  mode: 'generate' | 'replan'
  hasVideo?: boolean
  region?: string | null
  onCancel: () => void
}) {
  const [elapsed, setElapsed] = useState(0)

  useEffect(() => {
    setElapsed(0)
    const timer = window.setInterval(() => {
      setElapsed(prev => prev + 1)
    }, 1000)
    return () => window.clearInterval(timer)
  }, [mode, region, hasVideo])

  const stages: ProgressStage[] = mode === 'generate'
    ? [
        {
          label: hasVideo ? 'Phân tích video & trích xuất trải nghiệm' : 'Phân tích yêu cầu & tuyến di chuyển',
          atSeconds: 0,
        },
        {
          label: region ? `Tìm kiếm địa điểm thực tế tại ${region}` : 'Tìm kiếm địa điểm thực tế',
          atSeconds: 5,
        },
        {
          label: 'Xác minh giờ mở cửa, đánh giá & điều kiện',
          atSeconds: 16,
        },
        {
          label: 'Tính tuyến đường thực tế & tối ưu lịch trình',
          atSeconds: 28,
        },
      ]
    : [
        {
          label: 'Cập nhật điều kiện & giữ cấu trúc điểm đã chọn',
          atSeconds: 0,
        },
        {
          label: 'Kiểm tra lại giờ mở cửa & ứng viên thay thế',
          atSeconds: 4,
        },
        {
          label: 'Tính lại tuyến đường & mốc thời gian',
          atSeconds: 12,
        },
      ]

  let activeIndex = 0
  for (let i = 0; i < stages.length; i++) {
    if (elapsed >= stages[i].atSeconds) activeIndex = i
  }

  const progressPct = Math.min(92, Math.round(12 + (1 - Math.exp(-elapsed / 26)) * 82))
  const mm = String(Math.floor(elapsed / 60)).padStart(2, '0')
  const ss = String(elapsed % 60).padStart(2, '0')

  return (
    <div className="plan-progress-card" role="status" aria-live="polite">
      <div className="plan-progress-head">
        <div className="plan-progress-title">
          <LoaderCircle size={16} className="spinner" aria-hidden="true" />
          <strong>{mode === 'generate' ? 'Đang lập lịch trình…' : 'Đang tính lại lịch…'}</strong>
        </div>
        <div className="plan-progress-meta">
          <span className="plan-progress-clock">{mm}:{ss}</span>
          <button type="button" className="plan-progress-cancel" onClick={onCancel} aria-label="Hủy tạo lịch">
            <X size={13} />Hủy
          </button>
        </div>
      </div>

      <div className="plan-progress-track" aria-hidden="true">
        <div className="plan-progress-fill" style={{ width: `${progressPct}%` }} />
      </div>

      <ol className="plan-progress-steps">
        {stages.map((stage, idx) => {
          const state = idx < activeIndex ? 'is-done' : idx === activeIndex ? 'is-active' : 'is-pending'
          return (
            <li key={stage.label} className={state}>
              <span className="plan-progress-icon" aria-hidden="true">
                {state === 'is-done' ? (
                  <Check size={12} />
                ) : state === 'is-active' ? (
                  <LoaderCircle size={12} className="spinner" />
                ) : (
                  <span className="plan-progress-dot" />
                )}
              </span>
              <span>{stage.label}</span>
            </li>
          )
        })}
      </ol>
    </div>
  )
}
