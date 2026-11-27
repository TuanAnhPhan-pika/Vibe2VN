import { useEffect, useRef, useState } from 'react'
import { RefreshCw } from 'lucide-react'
import { api } from '../api/client'
import type { Providers } from '../types'

type Props = {
  onReady: (providers: Providers | null) => void
}

const STEPS = [
  'Đang kết nối máy chủ VIBE2VN…',
  'Đang kiểm tra bản đồ & hệ thống AI…',
  'Sẵn sàng lên lịch trình!',
]

export function StartupSplash({ onReady }: Props) {
  const [step, setStep] = useState(0)
  const [progress, setProgress] = useState(18)
  const [slowBoot, setSlowBoot] = useState(false)
  const [failed, setFailed] = useState(false)
  const [closing, setClosing] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const doneRef = useRef(false)

  useEffect(() => {
    doneRef.current = false
    setFailed(false)
    setSlowBoot(false)
    setStep(0)
    setProgress(22)

    const ac = new AbortController()
    const slowTimer = window.setTimeout(() => setSlowBoot(true), 4000)
    const fallbackTimer = window.setTimeout(() => {
      if (!doneRef.current) setSlowBoot(true)
    }, 10000)

    async function boot() {
      const deadline = Date.now() + 36000
      let healthy = false
      while (!ac.signal.aborted && Date.now() < deadline) {
        try {
          await api.health(ac.signal)
          healthy = true
          break
        } catch (err) {
          if (err instanceof DOMException && err.name === 'AbortError') return
          setProgress(p => Math.min(58, p + 8))
          await new Promise(r => window.setTimeout(r, 2500))
        }
      }
      if (ac.signal.aborted) return
      if (!healthy) {
        setFailed(true)
        return
      }
      setStep(1)
      setProgress(78)
      let providers: Providers | null = null
      try {
        providers = await api.status()
      } catch {
        providers = null
      }
      if (ac.signal.aborted) return
      doneRef.current = true
      setStep(2)
      setProgress(100)
      window.setTimeout(() => {
        setClosing(true)
        window.setTimeout(() => onReady(providers), 280)
      }, 240)
    }

    void boot()
    return () => {
      ac.abort()
      window.clearTimeout(slowTimer)
      window.clearTimeout(fallbackTimer)
    }
  }, [attempt, onReady])

  return (
    <div className={`startup-splash${closing ? ' closing' : ''}`} role="status" aria-live="polite" aria-label="Đang khởi động VIBE2VN">
      <div className="startup-splash-bg" aria-hidden="true" />
      <div className="startup-splash-card">
        <div className="startup-logo-loader" aria-hidden="true">
          <img className="startup-logo-base" src="/logo-mark.svg" alt="" />
          <img
            className="startup-logo-fill"
            src="/logo-mark.svg"
            alt="Vibe2VN"
            style={{ clipPath: `inset(${100 - progress}% 0 0 0)` }}
          />
        </div>
        <div className="startup-splash-brand">
          <span className="brand-wordmark">
            <span className="brand-navy">Vibe</span>
            <span className="brand-teal">2</span>
            <span className="brand-navy">VN</span>
          </span>
        </div>
        <p className="startup-splash-tagline">
          Biến cảm hứng video du lịch thành lịch trình thực tế tại Việt Nam
        </p>

        {!failed ? (
          <>
            <div className="startup-step-row">
              <span>{STEPS[step]}</span>
              <strong>{progress}%</strong>
            </div>
            {slowBoot && (
              <p className="startup-slow-note">
                Máy chủ đang khởi động lại, thường mất 15–30 giây. Vui lòng đợi trong giây lát…
              </p>
            )}
          </>
        ) : (
          <div className="startup-error">
            <p>Máy chủ phản hồi chậm hơn bình thường. Bạn có thể thử kết nối lại hoặc vào giao diện trước.</p>
            <div className="startup-error-actions">
              <button type="button" className="startup-btn-primary" onClick={() => setAttempt(a => a + 1)}>
                <RefreshCw size={14} />Thử kết nối lại
              </button>
              <button type="button" className="startup-btn-ghost" onClick={() => onReady(null)}>
                Vào giao diện trước
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
