import { useEffect, useState } from 'react'
import { CheckCircle2, RefreshCw, Settings2, Sliders, XCircle } from 'lucide-react'
import type { Providers } from '../types'

interface AdminConfigState {
  demo_provider: boolean
  map_provider: 'goong' | 'geoapify' | 'google'
  require_opening_hours: boolean
  goong_use_serp_enrich: boolean
  vision_provider: 'gemini' | 'openai'
  file_vision_provider: 'groq' | 'gemini' | 'openai'
  top_n: number
  keys: {
    goong: number
    geoapify: boolean
    google_maps: boolean
    serpapi: number
    gemini: number
    groq: boolean
    openai: boolean
  }
}

export default function AdminConfig() {
  const [config, setConfig] = useState<AdminConfigState | null>(null)
  const [providers, setProviders] = useState<Providers | null>(null)
  const [saving, setSaving] = useState<string | null>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  async function loadAll() {
    setError('')
    try {
      const [cfgRes, provRes] = await Promise.all([
        fetch('/api/admin/config'),
        fetch('/api/providers/status'),
      ])
      if (!cfgRes.ok) throw new Error(`HTTP ${cfgRes.status}`)
      setConfig(await cfgRes.json())
      if (provRes.ok) setProviders(await provRes.json())
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Không kết nối được backend ở cổng 8000.')
    }
  }

  useEffect(() => { void loadAll() }, [])

  async function patchConfig(label: string, patch: Partial<AdminConfigState>) {
    setSaving(label)
    setError('')
    setNotice('')
    try {
      const res = await fetch('/api/admin/config', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(patch),
      })
      const data = await res.json()
      if (!res.ok) throw new Error(data?.error?.message || `HTTP ${res.status}`)
      setConfig(data)
      const provRes = await fetch('/api/providers/status')
      if (provRes.ok) setProviders(await provRes.json())
      setNotice(`Đã cập nhật ${label} và ghi vào backend/.env`)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Không lưu được cấu hình.')
    } finally {
      setSaving(null)
    }
  }

  return (
    <div style={{ minHeight: '100vh', background: '#f8fafc', color: '#0f172a', padding: '24px 16px', fontFamily: 'IBM Plex Sans, sans-serif' }}>
      <div style={{ maxWidth: 820, margin: '0 auto', display: 'grid', gap: 16 }}>
        <header style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 12, background: '#fff', border: '1px solid #e2e8f0', borderRadius: 16, padding: '18px 20px' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
            <Settings2 size={24} color="#0f766e" />
            <div>
              <h1 style={{ margin: 0, fontSize: 20, fontWeight: 600 }}>VIBE2VN · Admin .env Switcher</h1>
              <p style={{ margin: '2px 0 0', fontSize: 13, color: '#475569' }}>Bật tắt cấu hình trực tiếp trên backend/.env (không lộ API key)</p>
            </div>
          </div>
          <div style={{ display: 'flex', gap: 8 }}>
            <a href="http://127.0.0.1:5173/" target="_blank" rel="noreferrer" style={{ padding: '8px 14px', borderRadius: 10, border: '1px solid #cbd5e1', background: '#fff', color: '#0f172a', textDecoration: 'none', fontSize: 13, fontWeight: 500 }}>
              Mở Chatbot (5173)
            </a>
            <button type="button" onClick={() => void loadAll()} style={{ display: 'inline-flex', alignItems: 'center', gap: 6, padding: '8px 14px', borderRadius: 10, border: '1px solid #cbd5e1', background: '#fff', cursor: 'pointer', fontSize: 13, fontWeight: 500 }}>
              <RefreshCw size={14} /> Làm mới
            </button>
          </div>
        </header>

        {error && (
          <div style={{ background: '#fef2f2', border: '1px solid #fecaca', color: '#991b1b', borderRadius: 12, padding: '12px 16px', fontSize: 14 }}>
            {error}
          </div>
        )}
        {notice && (
          <div style={{ background: '#ecfdf5', border: '1px solid #a7f3d0', color: '#065f46', borderRadius: 12, padding: '12px 16px', fontSize: 14 }}>
            {notice}
          </div>
        )}

        {config && (
          <>
            <section style={{ background: '#fff', border: '1px solid #e2e8f0', borderRadius: 16, padding: 20, display: 'grid', gap: 18 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontWeight: 600, fontSize: 15 }}>
                <Sliders size={18} color="#0f766e" /> Điều khiển chế độ &amp; nhà cung cấp
              </div>

              <ToggleRow
                title="MAP_PROVIDER (Bản đồ, tìm địa điểm &amp; định tuyến)"
                desc="Chọn nguồn dữ liệu chính: Goong.io (thuần VN, hỗ trợ xe máy), Geoapify (OSM), hoặc Google Maps."
              >
                {(['goong', 'geoapify', 'google'] as const).map(mode => (
                  <ChoiceButton
                    key={mode}
                    active={config.map_provider === mode}
                    disabled={saving !== null}
                    label={mode === 'goong' ? 'Goong.io' : mode === 'geoapify' ? 'Geoapify (OSM)' : 'Google Maps'}
                    onClick={() => void patchConfig('MAP_PROVIDER', { map_provider: mode })}
                  />
                ))}
              </ToggleRow>

              <ToggleRow
                title="DEMO_PROVIDER (Chế độ dữ liệu giả lập MOCK)"
                desc="Tắt (FALSE) để gọi API thật; bật (TRUE) để test nhanh bằng dữ liệu mẫu."
              >
                <ChoiceButton active={!config.demo_provider} disabled={saving !== null} label="FALSE · Live API" onClick={() => void patchConfig('DEMO_PROVIDER', { demo_provider: false })} />
                <ChoiceButton active={config.demo_provider} disabled={saving !== null} label="TRUE · MOCK" onClick={() => void patchConfig('DEMO_PROVIDER', { demo_provider: true })} />
              </ToggleRow>

              <ToggleRow
                title="REQUIRE_OPENING_HOURS (Bắt buộc giờ mở cửa xác minh)"
                desc="FALSE: cho phép dùng khung giờ mặc định 07:00–22:00 khi nguồn thiếu giờ; TRUE: chỉ giữ quán có giờ mở cửa."
              >
                <ChoiceButton active={!config.require_opening_hours} disabled={saving !== null} label="FALSE · Mở rộng quán" onClick={() => void patchConfig('REQUIRE_OPENING_HOURS', { require_opening_hours: false })} />
                <ChoiceButton active={config.require_opening_hours} disabled={saving !== null} label="TRUE · Chặt giờ mở cửa" onClick={() => void patchConfig('REQUIRE_OPENING_HOURS', { require_opening_hours: true })} />
              </ToggleRow>

              <ToggleRow
                title="GOONG_USE_SERP_ENRICH (Bổ sung sao/giá SerpApi khi dùng Goong)"
                desc="FALSE: chạy thuần 100% Goong.io (không gọi SerpApi); TRUE: gọi thêm SerpApi để lấy rating &amp; giá/người."
              >
                <ChoiceButton active={!config.goong_use_serp_enrich} disabled={saving !== null} label="FALSE · Thuần Goong" onClick={() => void patchConfig('GOONG_USE_SERP_ENRICH', { goong_use_serp_enrich: false })} />
                <ChoiceButton active={config.goong_use_serp_enrich} disabled={saving !== null} label="TRUE · Goong + SerpApi" onClick={() => void patchConfig('GOONG_USE_SERP_ENRICH', { goong_use_serp_enrich: true })} />
              </ToggleRow>

              <ToggleRow
                title="VISION_PROVIDER (Phân tích link YouTube)"
                desc="Nhà cung cấp chính cho link YouTube công khai."
              >
                {(['gemini', 'openai'] as const).map(v => (
                  <ChoiceButton key={v} active={config.vision_provider === v} disabled={saving !== null} label={v.toUpperCase()} onClick={() => void patchConfig('VISION_PROVIDER', { vision_provider: v })} />
                ))}
              </ToggleRow>

              <ToggleRow
                title="FILE_VISION_PROVIDER (Phân tích tệp MP4 / URL trực tiếp)"
                desc="Model đọc khung hình khi tải tệp video trực tiếp."
              >
                {(['groq', 'gemini', 'openai'] as const).map(v => (
                  <ChoiceButton key={v} active={config.file_vision_provider === v} disabled={saving !== null} label={v.toUpperCase()} onClick={() => void patchConfig('FILE_VISION_PROVIDER', { file_vision_provider: v })} />
                ))}
              </ToggleRow>

              <ToggleRow
                title="TOP_N (Số địa điểm ứng viên đưa vào xếp lịch)"
                desc="Số lượng địa điểm tốt nhất giữ lại cho bộ xếp lịch mỗi lượt."
              >
                {[12, 15, 18, 20].map(n => (
                  <ChoiceButton key={n} active={config.top_n === n} disabled={saving !== null} label={`${n} điểm`} onClick={() => void patchConfig('TOP_N', { top_n: n })} />
                ))}
              </ToggleRow>
            </section>

            <section style={{ background: '#fff', border: '1px solid #e2e8f0', borderRadius: 16, padding: 20, display: 'grid', gap: 12 }}>
              <div style={{ fontWeight: 600, fontSize: 15 }}>Trạng thái API Keys trong backend/.env</div>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10 }}>
                <KeyBadge label={`GOONG (${config.keys.goong} key)`} ok={config.keys.goong > 0} />
                <KeyBadge label="GEOAPIFY_API_KEY" ok={config.keys.geoapify} />
                <KeyBadge label="GOOGLE_MAPS_API_KEY" ok={config.keys.google_maps} />
                <KeyBadge label={`SERPAPI (${config.keys.serpapi} key)`} ok={config.keys.serpapi > 0} />
                <KeyBadge label={`GEMINI (${config.keys.gemini} key)`} ok={config.keys.gemini > 0} />
                <KeyBadge label="GROQ_API_KEY" ok={config.keys.groq} />
                <KeyBadge label="OPENAI_API_KEY" ok={config.keys.openai} />
              </div>
            </section>

            {providers && (
              <section style={{ background: '#fff', border: '1px solid #e2e8f0', borderRadius: 16, padding: 20, display: 'grid', gap: 10 }}>
                <div style={{ fontWeight: 600, fontSize: 15 }}>Trạng thái /api/providers/status</div>
                <div style={{ display: 'grid', gap: 8 }}>
                  {providers.providers.map(item => (
                    <div key={item.provider} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12, padding: '8px 12px', borderRadius: 10, background: '#f8fafc', fontSize: 13 }}>
                      <div>
                        <strong>{item.provider}</strong>
                        <span style={{ color: '#475569', marginLeft: 8 }}>{item.message}</span>
                      </div>
                      <span style={{ padding: '3px 8px', borderRadius: 999, fontSize: 12, fontWeight: 600, background: item.status === 'unavailable' || item.status === 'missing_key' ? '#fee2e2' : '#dcfce7', color: item.status === 'unavailable' || item.status === 'missing_key' ? '#991b1b' : '#166534' }}>
                        {item.status}
                      </span>
                    </div>
                  ))}
                </div>
              </section>
            )}
          </>
        )}
      </div>
    </div>
  )
}

function ToggleRow({ title, desc, children }: { title: string; desc: string; children: React.ReactNode }) {
  return (
    <div style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'space-between', alignItems: 'center', gap: 12, paddingBottom: 14, borderBottom: '1px solid #f1f5f9' }}>
      <div style={{ flex: '1 1 320px' }}>
        <div style={{ fontWeight: 600, fontSize: 14 }}>{title}</div>
        <div style={{ fontSize: 12.5, color: '#64748b', marginTop: 2 }}>{desc}</div>
      </div>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>{children}</div>
    </div>
  )
}

function ChoiceButton({ active, disabled, label, onClick }: { active: boolean; disabled: boolean; label: string; onClick: () => void }) {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={onClick}
      style={{
        padding: '8px 14px',
        borderRadius: 10,
        border: active ? '1.5px solid #0f766e' : '1px solid #cbd5e1',
        background: active ? '#0f766e' : '#fff',
        color: active ? '#fff' : '#334155',
        fontWeight: active ? 600 : 500,
        fontSize: 13,
        cursor: disabled ? 'wait' : 'pointer',
      }}
    >
      {label}
    </button>
  )
}

function KeyBadge({ label, ok }: { label: string; ok: boolean }) {
  return (
    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, padding: '6px 10px', borderRadius: 999, fontSize: 12.5, fontWeight: 500, background: ok ? '#ecfdf5' : '#f1f5f9', color: ok ? '#065f46' : '#64748b', border: '1px solid ' + (ok ? '#a7f3d0' : '#e2e8f0') }}>
      {ok ? <CheckCircle2 size={14} /> : <XCircle size={14} />}
      {label}
    </span>
  )
}
